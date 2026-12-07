"""Client helpers for OpenAI-compatible inference servers."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

DEFAULT_URL = "http://127.0.0.1:8000/v1"
REQUEST_TIMEOUT = 15
MAX_RESPONSE_BYTES = 5 * 1024 * 1024


class ServerError(RuntimeError):
    """Raised when an inference server cannot be reached or returns bad data."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward bearer credentials to an unexpected redirect target."""

    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _open_url(request: urllib.request.Request, timeout: int):
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(request, timeout=timeout)


def normalize_url(url: str) -> str:
    """Normalize a server base URL, preserving reverse-proxy path prefixes.

    Accepts ``host:port``, ``http(s)://host:port`` and full API base URLs such
    as ``https://gateway.example/openai/v1``. Credentials, query strings and
    fragments are rejected because they are ambiguous and may leak secrets.
    """
    value = (url or "").strip()
    if not value:
        raise ServerError("Empty server URL.")
    if "://" not in value:
        value = "http://" + value
    try:
        parsed = urlsplit(value)
        # Accessing .port validates malformed/out-of-range ports.
        _ = parsed.port
    except ValueError as exc:
        raise ServerError(f"Invalid server URL: {exc}") from exc
    if parsed.scheme.lower() not in ("http", "https"):
        raise ServerError("Only http:// and https:// URLs are supported.")
    if not parsed.hostname:
        raise ServerError("Server URL must include a hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ServerError("Do not put credentials in the URL; use --api-key-env.")
    if parsed.query or parsed.fragment:
        raise ServerError("Server URL must not contain a query string or fragment.")

    path = parsed.path.rstrip("/")
    if not path:
        path = "/v1"
    elif not path.endswith("/v1"):
        path += "/v1"
    return urlunsplit((parsed.scheme.lower(), parsed.netloc, path, "", ""))


def _read_json(response, url: str):
    raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ServerError(
            f"Response from {url} exceeds the {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB limit."
        )
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ServerError(f"{url} did not return valid UTF-8 JSON: {exc}") from exc


def _auth_headers(api_key: str = "") -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def fetch_models(url: str, api_key: str = "", timeout: int = REQUEST_TIMEOUT) -> list[dict]:
    """GET ``<url>/models`` and return validated OpenAI model objects."""
    endpoint = url.rstrip("/") + "/models"
    request = urllib.request.Request(endpoint, headers=_auth_headers(api_key))
    try:
        with _open_url(request, timeout=timeout) as response:
            data = _read_json(response, endpoint)
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(512).decode("utf-8", "replace").strip()
        except OSError:
            body = ""
        detail = f"\n  {body}" if body else ""
        raise ServerError(f"Server returned HTTP {exc.code} for {endpoint}.{detail}") from exc
    except urllib.error.URLError as exc:
        raise ServerError(
            f"Cannot reach {endpoint} ({exc.reason}).\n"
            "  Check the server, URL, firewall and network connection."
        ) from exc
    except TimeoutError as exc:
        raise ServerError(f"Timed out connecting to {endpoint}.") from exc
    except OSError as exc:
        raise ServerError(f"Network error while contacting {endpoint}: {exc}") from exc

    if isinstance(data, list):
        models = data
    elif isinstance(data, dict):
        models = data.get("data", data.get("models"))
    else:
        models = None
    if not isinstance(models, list):
        raise ServerError(
            f"Unexpected response from {endpoint}: expected a model array or an object containing 'data'."
        )

    validated = []
    seen_ids = set()
    for index, model in enumerate(models):
        if not isinstance(model, dict):
            raise ServerError(f"Invalid model entry at index {index}: expected an object.")
        model_id = model.get("id")
        if not isinstance(model_id, str) or not model_id.strip():
            raise ServerError(f"Invalid model entry at index {index}: missing a non-empty string 'id'.")
        if model_id not in seen_ids:
            validated.append(model)
            seen_ids.add(model_id)
    return validated


def _completion_request(url: str, api_key: str, model_id: str,
                        token_field: str, timeout: int):
    payload = {
        "model": model_id,
        "messages": [{"role": "user", "content": "ping"}],
        token_field: 1,
    }
    request = urllib.request.Request(
        url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={**_auth_headers(api_key), "Content-Type": "application/json"},
        method="POST",
    )
    with _open_url(request, timeout=timeout) as response:
        return _read_json(response, request.full_url)


def test_model(url: str, api_key: str, model_id: str,
               timeout: int = 120, token_field: str | None = None) -> tuple[bool, str]:
    """Send a minimal completion; auto-retry the alternate token field on 400/422.

    ``token_field=None`` tries ``max_tokens`` first, then retries with
    ``max_completion_tokens`` only when the server explicitly rejects the
    first field. This avoids making two inference requests on healthy servers.
    """
    fields = [token_field] if token_field else ["max_tokens", "max_completion_tokens"]
    for index, field in enumerate(fields):
        try:
            data = _completion_request(url, api_key, model_id, field, timeout)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(512).decode("utf-8", "replace").strip()
            except OSError:
                body = ""
            invalid_parameter = (
                exc.code in (400, 422)
                and field in body
                and any(word in body.lower() for word in
                        ("unknown", "unsupported", "unrecognized", "not allowed", "not supported", "unexpected", "invalid"))
            )
            if token_field is None and index == 0 and invalid_parameter:
                continue
            detail = body[:200] or exc.reason or "request rejected"
            return False, f"HTTP {exc.code}: {detail}"
        except (TimeoutError, ServerError, OSError) as exc:
            return False, str(exc)
        except Exception as exc:  # Defensive boundary for malformed responses.
            return False, f"Unexpected response: {exc}"
        if not isinstance(data, dict):
            return False, "Server returned a non-object completion response."
        if data.get("error"):
            return False, str(data["error"])[:200]
        return True, "responded OK"
    return False, "Server rejected both supported token-limit fields."


def model_status(model: dict) -> str:
    """Best-effort loaded/unloaded status; unknown is safer than guessing."""
    status = model.get("status")
    if isinstance(status, dict):
        status = status.get("value")
    if isinstance(status, str):
        status = status.lower()
    if status in ("loaded", "ready", "running"):
        return "loaded"
    if status in ("unloaded", "stopped"):
        return "unloaded"
    if model.get("loaded") is True:
        return "loaded"
    if model.get("loaded") is False:
        return "unloaded"
    return "unknown"


def detect_context(model: dict) -> int | None:
    """Read a positive context value from common server metadata fields."""
    for key in ("context_length", "max_context_length", "max_model_len",
                "n_ctx", "context_window"):
        value = model.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, str) and value.isdigit() and int(value) > 0:
            return int(value)
    return None


def extra_bits(model: dict) -> list[str]:
    """Return concise metadata labels for the CLI listing."""
    bits = []
    for key in ("quant", "quantization", "family", "display_name"):
        value = model.get(key)
        if isinstance(value, str) and value:
            bits.append(f"{key}={value}")
    context = detect_context(model)
    if context:
        bits.append(f"context={context}")
    return bits

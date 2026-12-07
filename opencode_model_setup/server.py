"""Discover models from an OpenAI-compatible server."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8000/v1"
REQUEST_TIMEOUT = 15


class ServerError(RuntimeError):
    """Raised when the server cannot be reached or returns bad data."""


def normalize_url(url: str) -> str:
    """Accept host:port, http://host:port, or full .../v1 URLs."""
    url = (url or "").strip().rstrip("/")
    if not url:
        raise ServerError("Empty URL.")
    if not re.match(r"^https?://", url):
        url = "http://" + url
    if not url.endswith("/v1"):
        url += "/v1"
    return url


def fetch_models(url: str, api_key: str = "") -> list[dict]:
    """GET <url>/models and return the list of model objects."""
    req = urllib.request.Request(url + "/models")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise ServerError(
            f"Server returned HTTP {e.code} for {url}/models.\n  {body}"
        ) from e
    except urllib.error.URLError as e:
        raise ServerError(
            f"Cannot reach {url}/models ({e.reason}).\n"
            "  Is the server running and the URL correct?"
        ) from e
    except json.JSONDecodeError as e:
        raise ServerError(f"{url}/models did not return valid JSON: {e}") from e

    models = data.get("data", data if isinstance(data, list) else [])
    if not models:
        raise ServerError("Server returned an empty model list.")
    return models


def test_model(url: str, api_key: str, model_id: str,
               timeout: int = 120) -> tuple[bool, str]:
    """Send a tiny completion to verify a model actually works.

    Returns (ok, detail). A model that is 'unloaded' may be loaded
    on demand by the server, so this doubles as a warm-up.
    """
    payload = json.dumps({
        "model": model_id,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
    }).encode("utf-8")
    req = urllib.request.Request(
        url + "/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            pass
        return False, f"HTTP {e.code}: {body}"
    except Exception as e:  # URLError, timeout, JSON errors...
        return False, str(e)
    if data.get("error"):
        return False, str(data["error"])[:200]
    return True, "responded OK"


# --------------------------------------------------------------- info helpers

def model_status(model: dict) -> str:
    """Best-effort loaded/unloaded/unknown status."""
    status = model.get("status")
    if isinstance(status, dict):
        status = status.get("value")
    if status in ("loaded", "unloaded"):
        return status
    if model.get("loaded") is True:
        return "loaded"
    if model.get("loaded") is False:
        return "unloaded"
    return "unknown"


def detect_context(model: dict) -> int | None:
    """Pull a context window from whatever field the server reports."""
    for key in ("context_length", "max_context_length",
                "max_model_len", "n_ctx", "context_window"):
        val = model.get(key)
        if isinstance(val, int) and val > 0:
            return val
    return None


def extra_bits(model: dict) -> list[str]:
    """Human-readable extras reported by the server (quant, status, ...)."""
    bits = []
    for key in ("quant", "quantization", "family", "display_name"):
        val = model.get(key)
        if isinstance(val, str) and val:
            bits.append(f"{key}={val}")
    ctx = detect_context(model)
    if ctx:
        bits.append(f"context={ctx}")
    return bits

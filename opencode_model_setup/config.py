"""Load, validate, merge and atomically write OpenCode JSON/JSONC config."""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
from datetime import datetime, timezone

DEFAULT_CONFIG = os.path.expanduser("~/.config/opencode/opencode.jsonc")
SCHEMA = "https://opencode.ai/config.json"
OPENAI_COMPAT_PACKAGE = "@opencode/ai/providers/openai-compatible"


class ConfigError(RuntimeError):
    """Raised for invalid or unsafe OpenCode configuration operations."""


def strip_jsonc(text: str) -> str:
    """Remove JSONC comments/trailing commas without altering string values."""
    out = []
    index = 0
    length = len(text)
    in_string = False
    while index < length:
        char = text[index]
        if in_string:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            index += 2
            while index < length and text[index] not in "\r\n":
                index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            end = text.find("*/", index + 2)
            if end < 0:
                raise ConfigError("Unterminated block comment in JSONC config.")
            index = end + 2
            continue
        if char == ",":
            lookahead = index + 1
            while lookahead < length:
                if text[lookahead] in " \t\r\n":
                    lookahead += 1
                    continue
                if text.startswith("//", lookahead):
                    newline = text.find("\n", lookahead + 2)
                    lookahead = length if newline < 0 else newline + 1
                    continue
                if text.startswith("/*", lookahead):
                    comment_end = text.find("*/", lookahead + 2)
                    if comment_end < 0:
                        raise ConfigError("Unterminated block comment in JSONC config.")
                    lookahead = comment_end + 2
                    continue
                break
            if lookahead < length and text[lookahead] in "}]":
                index += 1
                continue
        out.append(char)
        index += 1
    return "".join(out)


def load_config(path: str) -> dict:
    """Load the config; create a minimal in-memory skeleton when it is absent."""
    try:
        with open(path, "r", encoding="utf-8-sig") as file:
            raw = file.read()
        cleaned = strip_jsonc(raw).strip()
        if not cleaned:
            return {"$schema": SCHEMA}
        parsed = json.loads(cleaned)
    except FileNotFoundError:
        return {"$schema": SCHEMA}
    except ConfigError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConfigError(
            f"Cannot read {path} as valid JSON/JSONC: {exc}\n"
            "  Fix the file first, or pass --config to use another file."
        ) from exc
    if not isinstance(parsed, dict):
        raise ConfigError(f"{path} must contain a JSON object at the top level.")
    return parsed


def has_comments(path: str) -> bool:
    """Return whether the file contains JSONC-only syntax that JSON loses."""
    if not os.path.exists(path):
        return False
    try:
        with open(path, "r", encoding="utf-8-sig") as file:
            raw = file.read()
        return strip_jsonc(raw) != raw
    except (OSError, UnicodeError, ConfigError):
        return False


def save_config(path: str, cfg: dict, backup: bool = True) -> str | None:
    """Write config atomically, retaining permissions and a timestamped backup.

    The temporary file is created in the destination directory so ``os.replace``
    remains atomic on the same filesystem. Existing symlinks are followed rather
    than silently replaced by a regular file.
    """
    try:
        serialized = json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
        destination = os.path.realpath(path) if os.path.islink(path) else os.path.abspath(path)
        parent = os.path.dirname(destination) or "."
        os.makedirs(parent, exist_ok=True)
        existed = os.path.exists(destination)
        old_mode = stat.S_IMODE(os.stat(destination).st_mode) if existed else 0o600

        backup_path = None
        if backup and existed:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            backup_path = f"{destination}.bak.{stamp}"
            shutil.copy2(destination, backup_path)

        fd, temporary = tempfile.mkstemp(prefix="." + os.path.basename(destination) + ".",
                                         suffix=".tmp", dir=parent)
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(fd, old_mode)
            else:
                os.chmod(temporary, old_mode)
            file_handle = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
            fd = -1  # Ownership has moved to file_handle.
            with file_handle as file:
                file.write(serialized)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, destination)
            temporary = ""
            try:
                directory_fd = os.open(parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                # Some filesystems/platforms do not support directory fsync.
                pass
        finally:
            if fd >= 0:
                os.close(fd)
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        return backup_path
    except (OSError, TypeError, ValueError) as exc:
        raise ConfigError(f"Could not safely write {path}: {exc}") from exc


def upsert_provider(cfg: dict, provider_id: str, *, name: str,
                    base_url: str) -> dict:
    """Create or update a provider without replacing unrelated user settings."""
    if not isinstance(cfg, dict):
        raise ConfigError("OpenCode config root must be an object.")
    providers = cfg.setdefault("providers", {})
    if not isinstance(providers, dict):
        raise ConfigError("The 'providers' setting must be an object.")
    provider = providers.get(provider_id)
    if provider is None:
        provider = {
            "name": name,
            "package": OPENAI_COMPAT_PACKAGE,
            "settings": {"baseURL": base_url},
        }
        providers[provider_id] = provider
    elif not isinstance(provider, dict):
        raise ConfigError(f"Provider '{provider_id}' must be an object.")
    else:
        provider.setdefault("name", name)
        provider.setdefault("package", OPENAI_COMPAT_PACKAGE)
        settings = provider.setdefault("settings", {})
        if not isinstance(settings, dict):
            raise ConfigError(f"Provider '{provider_id}'.settings must be an object.")
        settings["baseURL"] = base_url
    if not isinstance(provider.get("settings"), dict):
        raise ConfigError(f"Provider '{provider_id}'.settings must be an object.")
    return provider


def upsert_model(provider: dict, model_key: str, entry: dict) -> bool:
    """Upsert a model while retaining custom keys on an existing model entry."""
    models = provider.setdefault("models", {})
    if not isinstance(models, dict):
        raise ConfigError("Provider 'models' must be an object.")
    existed = model_key in models
    if existed:
        previous = models[model_key]
        if not isinstance(previous, dict):
            raise ConfigError(f"Model '{model_key}' must be an object.")
        merged = dict(previous)
        for key, value in entry.items():
            if key in ("capabilities", "limit", "compatibility") and isinstance(value, dict):
                old_value = merged.get(key, {})
                if isinstance(old_value, dict):
                    merged[key] = {**old_value, **value}
                else:
                    merged[key] = value
            else:
                merged[key] = value
        models[model_key] = merged
    else:
        models[model_key] = entry
    return existed

"""Read, merge, and write the OpenCode config (JSON/JSONC safe)."""

from __future__ import annotations

import json
import os
import shutil

DEFAULT_CONFIG = os.path.expanduser("~/.config/opencode/opencode.jsonc")
SCHEMA = "https://opencode.ai/config.json"
OPENAI_COMPAT_PACKAGE = "@opencode/ai/providers/openai-compatible"


class ConfigError(RuntimeError):
    pass


def strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments plus trailing commas, keeping strings intact."""
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if c == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1  # drop trailing comma
                continue
        out.append(c)
        i += 1
    return "".join(out)


def load_config(path: str) -> dict:
    """Load config; a missing file yields a fresh skeleton."""
    if not os.path.exists(path):
        return {"$schema": SCHEMA}
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    cleaned = strip_jsonc(raw).strip()
    if not cleaned:
        return {"$schema": SCHEMA}
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ConfigError(
            f"{path} is not valid JSON/JSONC: {e}\n"
            "  Fix the file first, or pass --config to use another file."
        ) from e


def has_comments(path: str) -> bool:
    if not os.path.exists(path):
        return False
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    return strip_jsonc(raw) != raw


def save_config(path: str, cfg: dict, backup: bool = True) -> str | None:
    """Write config as JSON; optionally back up the original first."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    backup_path = None
    if backup and os.path.exists(path):
        backup_path = path + ".bak"
        shutil.copy2(path, backup_path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(cfg, indent=2) + "\n")
    return backup_path


def upsert_provider(cfg: dict, provider_id: str, *, name: str,
                    base_url: str) -> dict:
    """Return the provider block, creating/patching it as needed."""
    providers = cfg.setdefault("providers", {})
    prov = providers.get(provider_id)
    if prov is None:
        prov = {
            "name": name,
            "package": OPENAI_COMPAT_PACKAGE,
            "settings": {"baseURL": base_url},
        }
        providers[provider_id] = prov
    else:
        prov.setdefault("name", name)
        prov.setdefault("package", OPENAI_COMPAT_PACKAGE)
        settings = prov.setdefault("settings", {})
        settings["baseURL"] = base_url
    return prov


def upsert_model(prov: dict, model_key: str, entry: dict) -> bool:
    """Add/replace a model entry. Returns True if it replaced an existing one."""
    models = prov.setdefault("models", {})
    existed = model_key in models
    models[model_key] = entry
    return existed

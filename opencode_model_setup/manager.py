"""Interactive manager for existing OpenCode providers and models.

The manager edits the user's real OpenCode config directly. It does not add
private ownership metadata or custom fields.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
from copy import deepcopy

from .config import DEFAULT_CONFIG, ConfigError, load_config, save_config


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        try:
            value = input(f"{prompt}{suffix}: ").strip()
        except (EOFError, KeyboardInterrupt):
            raise
        if value:
            return value
        if default:
            return default


def _yes(prompt: str, default: bool = False) -> bool:
    suffix = "Y/n" if default else "y/N"
    while True:
        value = input(f"{prompt} [{suffix}]: ").strip().lower()
        if not value:
            return default
        if value in ("y", "yes"):
            return True
        if value in ("n", "no"):
            return False
        print("Please answer y or n.")


def _providers(config: dict) -> dict:
    value = config.get("providers", {})
    if not isinstance(value, dict):
        raise ConfigError("The 'providers' field is not an object.")
    return value


def _models(provider: dict) -> dict:
    value = provider.get("models", {})
    if not isinstance(value, dict):
        raise ConfigError("Provider 'models' field is not an object.")
    return value


def _save(path: str, config: dict, backup: bool) -> None:
    backup_path = save_config(path, config, backup=backup)
    if backup_path:
        print(f"Backup: {backup_path}")
    print(f"Saved: {path}")


def _show(config: dict) -> None:
    providers = _providers(config)
    if not providers:
        print("No custom providers are configured.")
        return
    default = config.get("model")
    print(f"Default model: {default or '(not set)'}")
    for provider_id, provider in providers.items():
        if not isinstance(provider, dict):
            print(f"  {provider_id}: [invalid provider entry]")
            continue
        settings = provider.get("settings", {})
        settings = settings if isinstance(settings, dict) else {}
        endpoint = settings.get("baseURL", "(no baseURL)")
        credential = settings.get("apiKey")
        if isinstance(credential, str):
            credential = "configured" if credential.startswith("{env:") else "inline key set"
        else:
            credential = "not set"
        print(f"\n{provider_id} — {provider.get('name', provider_id)}")
        print(f"  Endpoint: {endpoint}")
        print(f"  Credential: {credential}")
        models = _models(provider)
        if not models:
            print("  Models: (none)")
        for model_key, model in models.items():
            if isinstance(model, dict):
                model_name = model.get("name", model_key)
                model_id = model.get("modelID", model_key)
                print(f"  • {model_key} — {model_name} [API ID: {model_id}]")
            else:
                print(f"  • {model_key} [invalid model entry]")


def _choose(items: list[str], prompt: str) -> str | None:
    if not items:
        print("Nothing to select.")
        return None
    for index, item in enumerate(items, 1):
        print(f"  {index}. {item}")
    while True:
        raw = input(f"{prompt} (number, or q): ").strip().lower()
        if raw in ("q", "quit", "exit"):
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return items[int(raw) - 1]
        print("Invalid selection.")


def _provider_settings(provider: dict) -> dict:
    settings = provider.setdefault("settings", {})
    if not isinstance(settings, dict):
        raise ConfigError("Provider 'settings' field is not an object.")
    return settings


def edit_provider(config: dict) -> bool:
    providers = _providers(config)
    provider_id = _choose(list(providers), "Select provider")
    if provider_id is None:
        return False
    provider = providers[provider_id]
    if not isinstance(provider, dict):
        raise ConfigError(f"Provider '{provider_id}' is not an object.")
    settings = _provider_settings(provider)
    print(f"\nEditing {provider_id}. Leave a field empty to keep its current value.")
    name = input(f"Display name [{provider.get('name', provider_id)}]: ").strip()
    if name:
        provider["name"] = name
    endpoint = input(f"Base URL [{settings.get('baseURL', '')}]: ").strip()
    if endpoint:
        settings["baseURL"] = endpoint
    current_key = settings.get("apiKey")
    if isinstance(current_key, str) and current_key:
        print("Credential: configured (value hidden)")
    action = input("Credential action [keep/replace/remove] (keep): ").strip().lower() or "keep"
    if action == "remove":
        settings.pop("apiKey", None)
    elif action == "replace":
        mode = input("Store [env] reference or [inline] key? (env): ").strip().lower() or "env"
        if mode == "env":
            env_name = _ask("Environment variable name")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
                print("Invalid environment variable name.")
                return False
            settings["apiKey"] = "{env:" + env_name + "}"
        elif mode == "inline":
            secret = getpass.getpass("New API key (hidden): ").strip()
            if secret:
                settings["apiKey"] = secret
        else:
            print("Unknown credential mode.")
            return False
    elif action != "keep":
        print("Unknown credential action.")
        return False
    return True


def edit_model(config: dict) -> bool:
    providers = _providers(config)
    provider_id = _choose(list(providers), "Select provider")
    if provider_id is None:
        return False
    provider = providers[provider_id]
    if not isinstance(provider, dict):
        raise ConfigError(f"Provider '{provider_id}' is not an object.")
    models = _models(provider)
    model_key = _choose(list(models), "Select model")
    if model_key is None:
        return False
    model = models[model_key]
    if not isinstance(model, dict):
        raise ConfigError(f"Model '{model_key}' is not an object.")
    print(f"\nEditing {provider_id}/{model_key}. Empty input keeps the current value.")
    new_name = input(f"Display name [{model.get('name', model_key)}]: ").strip()
    if new_name:
        model["name"] = new_name
    new_id = input(f"API modelID [{model.get('modelID', model_key)}]: ").strip()
    if new_id:
        model["modelID"] = new_id
    if _yes("Edit limits and capabilities?", False):
        limit = model.setdefault("limit", {})
        caps = model.setdefault("capabilities", {})
        if not isinstance(limit, dict) or not isinstance(caps, dict):
            raise ConfigError("Model limit/capabilities fields must be objects.")
        for field in ("context", "output"):
            current = limit.get(field, "")
            value = input(f"{field} tokens [{current}]: ").strip()
            if value:
                if not value.isdigit() or int(value) <= 0:
                    print(f"Invalid {field}; no model changes saved.")
                    return False
                limit[field] = int(value)
        tools = input(f"Tool calling [{caps.get('tools', 'unset')}] (true/false, empty keeps): ").strip().lower()
        if tools in ("true", "false"):
            caps["tools"] = tools == "true"
        elif tools:
            print("Use true or false.")
            return False
    if _yes("Rename the OpenCode model key?", False):
        new_key = _ask("New model key")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", new_key):
            print("Invalid model key.")
            return False
        if new_key in models and new_key != model_key:
            print("That model key already exists.")
            return False
        rebuilt = {}
        for key, value in models.items():
            rebuilt[new_key if key == model_key else key] = value
        provider["models"] = rebuilt
        if config.get("model") == f"{provider_id}/{model_key}":
            config["model"] = f"{provider_id}/{new_key}"
    return True


def set_default(config: dict) -> bool:
    choices = [
        f"{provider_id}/{model_id}"
        for provider_id, provider in _providers(config).items()
        if isinstance(provider, dict)
        for model_id in _models(provider)
    ]
    current = config.get("model", "")
    print(f"Current default: {current or '(not set)'}")
    choices.append("(clear default)")
    selected = _choose(choices, "Select default model")
    if selected is None:
        return False
    config.pop("model", None) if selected == "(clear default)" else config.__setitem__("model", selected)
    return True


def remove_entry(config: dict) -> bool:
    providers = _providers(config)
    action = input("Remove [provider] or [model]? ").strip().lower()
    if action == "provider":
        provider_id = _choose(list(providers), "Select provider to remove")
        if provider_id is None:
            return False
        if not _yes(f"Remove provider '{provider_id}' and all its models?", False):
            return False
        del providers[provider_id]
        if isinstance(config.get("model"), str) and config["model"].startswith(provider_id + "/"):
            config.pop("model", None)
        return True
    if action == "model":
        provider_id = _choose(list(providers), "Select provider")
        if provider_id is None:
            return False
        provider = providers[provider_id]
        if not isinstance(provider, dict):
            raise ConfigError(f"Provider '{provider_id}' is not an object.")
        models = _models(provider)
        model_id = _choose(list(models), "Select model to remove")
        if model_id is None:
            return False
        if not _yes(f"Remove model '{provider_id}/{model_id}'?", False):
            return False
        del models[model_id]
        if config.get("model") == f"{provider_id}/{model_id}":
            config.pop("model", None)
        return True
    print("Choose provider or model.")
    return False


def add_models(config_path: str) -> int:
    from .cli import main as setup_main

    provider_id = _ask("Provider ID", "local")
    endpoint = _ask("OpenAI-compatible API base URL")
    return setup_main(["--config", config_path, "--provider", provider_id, "--url", endpoint])


def run_manager(config_path: str, backup: bool = True) -> int:
    path = os.path.abspath(os.path.expanduser(config_path))
    try:
        config = load_config(path)
    except ConfigError as exc:
        print(f"ERROR: {exc}")
        return 1
    print("OpenCode provider/model manager")
    print(f"Config: {path}")
    actions = {
        "1": ("list", lambda: (_show(config), False)[1]),
        "2": ("edit provider", lambda: edit_provider(config)),
        "3": ("edit model", lambda: edit_model(config)),
        "4": ("set default model", lambda: set_default(config)),
        "5": ("remove provider/model", lambda: remove_entry(config)),
        "6": ("discover/add models from server", None),
        "q": ("quit", None),
    }
    while True:
        print("\n1. List providers and models\n2. Edit provider\n3. Edit model"
              "\n4. Set default model\n5. Remove provider/model"
              "\n6. Discover/add models from server\nq. Quit")
        try:
            choice = input("Select action: ").strip().lower()
            if choice == "q":
                return 0
            if choice not in actions:
                print("Invalid selection.")
                continue
            if choice == "6":
                result = add_models(path)
                if result:
                    print(f"Model setup exited with status {result}.")
                config = load_config(path)
                continue
            before = deepcopy(config)
            changed = actions[choice][1]()
            if changed:
                if _yes("Save these changes?", True):
                    _save(path, config, backup)
                else:
                    config = before
                    print("Changes discarded.")
            elif config != before:
                config = before
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            return 130
        except ConfigError as exc:
            print(f"ERROR: {exc}")
            config = load_config(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="opencode-model-setup",
        description="Manage OpenCode providers and models in the existing config.",
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG, help=f"Config path (default: {DEFAULT_CONFIG})")
    parser.add_argument("--no-backup", action="store_true", help="Do not create a backup before saving")
    args = parser.parse_args(argv)
    return run_manager(args.config, backup=not args.no_backup)


if __name__ == "__main__":
    raise SystemExit(main())

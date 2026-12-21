"""Command-line interface for configuring OpenCode with remote/local models."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import sys

from . import __version__
from .config import (
    DEFAULT_CONFIG,
    ConfigError,
    has_comments,
    load_config,
    save_config,
    upsert_model,
    upsert_provider,
)
from .server import (
    DEFAULT_URL,
    REQUEST_TIMEOUT,
    ServerError,
    detect_context,
    extra_bits,
    fetch_models,
    model_status,
    normalize_url,
    test_model,
)

_TTY = sys.stdout.isatty()


def _color(code: str, value: str) -> str:
    return f"\033[{code}m{value}\033[0m" if _TTY else value


def green(value: str) -> str:
    return _color("32", value)


def yellow(value: str) -> str:
    return _color("33", value)


def cyan(value: str) -> str:
    return _color("36", value)


def dim(value: str) -> str:
    return _color("2", value)


def bold(value: str) -> str:
    return _color("1", value)


def red(value: str) -> str:
    return _color("31", value)


class PromptAborted(Exception):
    """Raised when stdin closes while the CLI is waiting for user input."""


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{dim(default)}]" if default else ""
    while True:
        try:
            answer = input(f"{prompt}{suffix}: ").strip()
        except (EOFError, KeyboardInterrupt) as exc:
            raise PromptAborted from exc
        if answer:
            return answer
        if default:
            return default


def ask_yn(prompt: str, default: bool = True) -> bool:
    default_text = green("Y/n") if default else yellow("y/N")
    while True:
        try:
            answer = input(f"{prompt} [{default_text}]: ").strip().lower()
        except (EOFError, KeyboardInterrupt) as exc:
            raise PromptAborted from exc
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  Please answer y or n.")


def ask_int(prompt: str, default: int) -> int:
    while True:
        raw = ask(prompt, str(default))
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
        print("  Please enter a positive integer.")


def slugify(model_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", model_id.lower()).strip("-") or "model"


def _unique_model_key(model_id: str, used: set[str]) -> str:
    base = slugify(model_id)
    if base not in used:
        used.add(base)
        return base
    suffix = hashlib.sha256(model_id.encode("utf-8")).hexdigest()[:6]
    candidate = f"{base}-{suffix}"
    counter = 2
    while candidate in used:
        candidate = f"{base}-{suffix}-{counter}"
        counter += 1
    used.add(candidate)
    return candidate


STATUS_STYLE = {
    "loaded": (green, "LOADED"),
    "unloaded": (yellow, "UNLOADED"),
    "unknown": (dim, "UNKNOWN"),
}


def print_model_table(models: list[dict]) -> None:
    loaded = [model for model in models if model_status(model) == "loaded"]
    rest = [model for model in models if model_status(model) != "loaded"]

    def section(title: str, items: list[dict]) -> None:
        if not items:
            return
        print(bold(title))
        for model in items:
            model_id = model.get("id", "?")
            style, label = STATUS_STYLE[model_status(model)]
            extras = ", ".join(extra_bits(model))
            suffix = dim(f"  ({extras})") if extras else ""
            print(f"  {cyan('•')} {model_id}  {style(label)}{suffix}")
        print()

    section("Loaded models (ready now):", loaded)
    section("Unloaded / unknown models:", rest)


def _parse_selection(spec: str, models: list[dict], order: list[int]) -> list[dict]:
    by_id = {model["id"]: model for model in models}
    selected = []
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if part in by_id:
            selected.append(by_id[part])
            continue
        if re.fullmatch(r"\d+-\d+", part):
            start, end = (int(value) for value in part.split("-", 1))
            if start > end:
                raise ValueError(f"range '{part}' is reversed")
            indexes = range(start, end + 1)
        elif part.isdigit():
            indexes = [int(part)]
        else:
            raise ValueError(f"cannot parse '{part}'")
        for index in indexes:
            if not 1 <= index <= len(order):
                raise ValueError(f"number {index} is out of range (1-{len(order)})")
            selected.append(models[order[index - 1]])
    deduplicated = []
    seen = set()
    for model in selected:
        model_id = model["id"]
        if model_id not in seen:
            deduplicated.append(model)
            seen.add(model_id)
    return deduplicated


def select_interactive(models: list[dict], order: list[int]) -> list[dict]:
    print("Enter model numbers (e.g. '1', '1,3', '2-4'), 'all', or 'q'.")
    while True:
        try:
            answer = input(f"{bold('Select')}: ").strip()
        except (EOFError, KeyboardInterrupt) as exc:
            raise PromptAborted from exc
        command = answer.lower()
        if command in ("q", "quit", "exit"):
            return []
        if command in ("all", "*"):
            return [models[index] for index in order]
        try:
            chosen = _parse_selection(answer, models, order)
        except ValueError as exc:
            print(f"  Invalid selection: {exc}.")
            continue
        if chosen:
            return chosen
        print("  No valid selections.")


def resolve_select_arg(spec: str, models: list[dict], order: list[int]) -> list[dict]:
    if spec.strip().lower() in ("all", "*"):
        return [models[index] for index in order]
    try:
        selected = _parse_selection(spec, models, order)
    except ValueError as exc:
        raise SystemExit(f"--select: {exc}") from exc
    if not selected:
        raise SystemExit("--select: no models matched.")
    return selected


def configure_model(model: dict, auto: bool, args: argparse.Namespace,
                    used_keys: set[str], preferred_key: str | None = None) -> tuple[str, dict]:
    model_id = model["id"]
    if preferred_key:
        default_key = preferred_key
        used_keys.add(default_key)
    else:
        default_key = _unique_model_key(model_id, used_keys)
    print(bold(f"\n--- Model: {model_id} ---"))

    if auto:
        model_key = default_key
        name = model_id
        context = args.context or detect_context(model) or 32768
        output = args.output or min(8192, context)
        tools = bool(args.tools) if args.tools is not None else False
        reasoning_field = args.reasoning_field
        max_tokens_field = None if args.max_tokens_field == "auto" else args.max_tokens_field
    else:
        used_keys.discard(default_key)
        model_key = ask("OpenCode model key", default_key)
        while not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model_key) or model_key in used_keys:
            if model_key in used_keys:
                print("  That model key is already in use; choose a different key.")
            else:
                print("  Use letters, numbers, '.', '_' or '-' (starting with a letter or number).")
            model_key = ask("OpenCode model key")
        used_keys.add(model_key)
        name = ask("Display name", model_id)
        context = args.context or ask_int("Context window (tokens)", detect_context(model) or 32768)
        output = args.output or ask_int("Max output tokens", min(8192, context))
        if args.tools is None:
            tools = ask_yn("Does this model support tool calling?", False)
        else:
            tools = args.tools
        reasoning_field = args.reasoning_field
        if reasoning_field is None and ask_yn(
                "Does the stream contain reasoning in a custom field (e.g. reasoning_content)?", False):
            reasoning_field = ask("Reasoning field name", "reasoning_content")
        if args.max_tokens_field == "auto":
            selected_field = ask(
                "Token-limit field (auto / max_tokens / max_completion_tokens)", "auto"
            ).lower()
            while selected_field not in ("auto", "max_tokens", "max_completion_tokens"):
                print("  Choose auto, max_tokens, or max_completion_tokens.")
                selected_field = ask("Token-limit field", "auto").lower()
            max_tokens_field = None if selected_field == "auto" else selected_field
        else:
            max_tokens_field = args.max_tokens_field

    if output > context:
        raise ValueError(
            f"Max output tokens ({output}) cannot exceed the context window ({context})."
        )

    entry = {
        "modelID": model_id,
        "name": name,
        "capabilities": {"tools": tools, "input": ["text"], "output": ["text"]},
        "limit": {"context": context, "output": output},
    }
    compatibility = {}
    if reasoning_field:
        compatibility["reasoningField"] = reasoning_field
    if max_tokens_field:
        compatibility["maxTokensField"] = max_tokens_field
    if compatibility:
        entry["compatibility"] = compatibility
    return model_key, entry


def _positive_int(value: str) -> int:
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if result <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return result


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="opencode-model-setup-add",
        description="Discover OpenAI-compatible models and configure an OpenCode provider.",
        epilog="Example: opencode-model-setup-add --url http://gpu-box:8000/v1 --select all --yes",
    )
    parser.add_argument("--url", help=f"Server base URL (default: {DEFAULT_URL})")
    key_group = parser.add_mutually_exclusive_group()
    key_group.add_argument("--api-key", help="Bearer token (visible in shell history/process list; prefer --api-key-env)")
    key_group.add_argument("--api-key-env", metavar="NAME", help="Read bearer token from this environment variable and store an OpenCode env reference")
    parser.add_argument("--config", default=DEFAULT_CONFIG, help=f"OpenCode config path (default: {DEFAULT_CONFIG})")
    parser.add_argument("--provider", help="Provider key to write under 'providers'")
    parser.add_argument("--provider-name", help="Provider display name")
    parser.add_argument("--select", help="Models: indexes ('1,3'), ranges ('2-4'), model IDs, or 'all'")
    parser.add_argument("--list", action="store_true", help="List available models without changing config")
    parser.add_argument("--test", action="store_true", help="Send a minimal completion to selected models before configuring")
    parser.add_argument("--yes", "-y", action="store_true", help="Use safe defaults without interactive prompts (requires --select)")
    parser.add_argument("--context", type=_positive_int, help="Override detected context window (tokens)")
    parser.add_argument("--output", type=_positive_int, help="Override output-token limit (tokens)")
    tool_group = parser.add_mutually_exclusive_group()
    tool_group.add_argument("--tools", dest="tools", action="store_true", help="Mark selected models as supporting tool calls")
    tool_group.add_argument("--no-tools", dest="tools", action="store_false", help="Mark selected models as not supporting tool calls")
    parser.set_defaults(tools=None)
    parser.add_argument("--reasoning-field", help="Custom streamed reasoning field (e.g. reasoning_content)")
    parser.add_argument("--max-tokens-field", choices=("auto", "max_tokens", "max_completion_tokens"), default="auto",
                        help="Token-limit request field to record in OpenCode config (default: auto-detect)")
    parser.add_argument("--timeout", type=_positive_int, default=REQUEST_TIMEOUT, help="Model discovery request timeout in seconds")
    parser.add_argument("--test-timeout", type=_positive_int, default=120, help="Per-model completion test timeout in seconds")
    parser.add_argument("--no-backup", action="store_true", help="Do not create a timestamped backup")
    parser.add_argument("--dry-run", action="store_true", help="Print the proposed config; do not write files")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    if args.yes and not args.select:
        parser.error("--yes requires --select (for example: --select all)")
    if args.yes and args.api_key:
        parser.error("--yes cannot persist a raw --api-key; use --api-key-env NAME instead")
    return args


def _read_api_key(args: argparse.Namespace, existing_provider: dict | None = None) -> tuple[str, str | None, bool]:
    """Return (secret, env-var-name, reused); reuse configured credentials by default."""
    if args.api_key_env:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.api_key_env):
            raise ServerError("--api-key-env must be a valid environment-variable name.")
        secret = os.environ.get(args.api_key_env, "")
        if not secret:
            raise ServerError(f"Environment variable {args.api_key_env} is not set or is empty.")
        return secret, args.api_key_env, False
    if args.api_key:
        return args.api_key, None, False
    settings = existing_provider.get("settings", {}) if isinstance(existing_provider, dict) else {}
    configured = settings.get("apiKey") if isinstance(settings, dict) else None
    if isinstance(configured, str) and configured.startswith("{env:") and configured.endswith("}"):
        env_name = configured[5:-1]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
            raise ServerError("Existing provider has an invalid API-key environment reference.")
        secret = os.environ.get(env_name, "")
        if not secret:
            raise ServerError(
                f"Existing credential uses {env_name}, but that variable is unset or empty. "
                "Export it before running model discovery, or pass --api-key-env."
            )
        return secret, env_name, True
    if isinstance(configured, str) and configured:
        return configured, None, True
    if args.yes:
        return "", None, False
    try:
        secret = getpass.getpass("API key (hidden input; leave empty if none): ").strip()
    except (EOFError, KeyboardInterrupt) as exc:
        raise PromptAborted from exc
    return secret, None, False


def _provider_id(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value))


def _redact_inline_api_keys(config: dict) -> dict:
    """Return a JSON-safe copy with inline API keys redacted in every provider."""
    redacted = json.loads(json.dumps(config))
    providers = redacted.get("providers", {})
    if not isinstance(providers, dict):
        return redacted
    for provider in providers.values():
        if not isinstance(provider, dict):
            continue
        settings = provider.get("settings", {})
        if not isinstance(settings, dict):
            continue
        api_key = settings.get("apiKey")
        if isinstance(api_key, str) and not api_key.startswith("{env:"):
            settings["apiKey"] = "<redacted>"
    return redacted


def _main(args: argparse.Namespace) -> int:
    print(bold("=== OpenCode model setup ===") + "\n")
    config_path = os.path.expanduser(args.config)
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        print(f"\n{red('ERROR')}: {exc}")
        return 1
    providers = config.get("providers", {})
    existing_provider = providers.get(args.provider) if args.provider and isinstance(providers, dict) else None
    raw_url = args.url or (DEFAULT_URL if args.yes else ask("Server URL", DEFAULT_URL))
    try:
        url = normalize_url(raw_url)
        api_key, api_key_env, credential_reused = _read_api_key(args, existing_provider)
        print(f"\nEndpoint: {cyan(url + '/models')}")
        models = fetch_models(url, api_key, timeout=args.timeout)
    except PromptAborted:
        raise
    except ServerError as exc:
        print(f"\n{red('ERROR')}: {exc}")
        return 1

    print(f"\nFound {bold(str(len(models)))} model(s).\n")
    print_model_table(models)
    if args.list:
        return 0
    if not models:
        print(red("No models are currently advertised by this endpoint."))
        return 1

    order = ([index for index, model in enumerate(models) if model_status(model) == "loaded"]
             + [index for index, model in enumerate(models) if model_status(model) != "loaded"])
    try:
        chosen = resolve_select_arg(args.select, models, order) if args.select else select_interactive(models, order)
    except SystemExit as exc:
        print(red(str(exc)))
        return 2
    if not chosen:
        print("Cancelled — nothing was changed.")
        return 0
    print(f"\nSelected {len(chosen)} model(s): " + ", ".join(model["id"] for model in chosen))

    if args.provider:
        provider_id = args.provider
    elif args.yes:
        provider_id = "local"
    else:
        provider_id = ask("Provider id (config key)", "local")
    if not _provider_id(provider_id):
        print(red("Provider id must start with a letter or number and contain only letters, numbers, '.', '_' or '-'."))
        return 2
    existing_provider = providers.get(provider_id) if isinstance(providers, dict) else None
    default_provider_name = provider_id.replace("-", " ").replace("_", " ").title()
    provider_name = args.provider_name or (default_provider_name if args.yes else ask("Provider display name", default_provider_name))

    entries = {}
    existing_models = (
        existing_provider.get("models", {})
        if isinstance(existing_provider, dict)
        and isinstance(existing_provider.get("models", {}), dict)
        else {}
    )
    existing_key_by_id = {}
    for key, existing in existing_models.items():
        if isinstance(existing, dict):
            model_id = existing.get("modelID")
            if isinstance(model_id, str):
                existing_key_by_id.setdefault(model_id, key)
    # Reserve every existing key. Reuse a key only for the exact model ID it
    # already represents; never let a colliding slug overwrite another model.
    used_keys = set(existing_models)
    for model in chosen:
        preferred_key = existing_key_by_id.get(model["id"])
        if preferred_key:
            used_keys.discard(preferred_key)
        try:
            key, entry = configure_model(
                model, auto=args.yes, args=args, used_keys=used_keys,
                preferred_key=preferred_key,
            )
        except ValueError as exc:
            print(red(str(exc)))
            return 2
        entries[key] = entry

    if args.test:
        print(bold("\n--- Testing selected models ---"))
        for model in chosen:
            model_id = model["id"]
            print(f"  {model_id} ... ", end="", flush=True)
            test_field = None if args.max_tokens_field == "auto" else args.max_tokens_field
            success, detail = test_model(url, api_key, model_id,
                                         timeout=args.test_timeout, token_field=test_field)
            print(green("OK") if success else red(f"FAILED ({detail})"))
            if not success:
                keep = False if args.yes else ask_yn("  Keep this model in the config anyway?", False)
                if not keep:
                    failed_key = next((key for key, entry in entries.items()
                                       if entry["modelID"] == model_id), None)
                    if failed_key:
                        del entries[failed_key]
        if not entries:
            print(yellow("\nNo verified models remain — nothing was written."))
            return 1

    try:
        provider = upsert_provider(config, provider_id, name=provider_name, base_url=url)
        if args.provider_name:
            provider["name"] = args.provider_name
        if api_key_env and not credential_reused:
            provider["settings"]["apiKey"] = "{env:" + api_key_env + "}"
        elif api_key and not args.yes and not credential_reused:
            use_env = ask_yn("Store API key as an environment-variable reference?", True)
            if use_env:
                env_name = ask("Environment variable name",
                               f"{provider_id.upper().replace('-', '_').replace('.', '_')}_API_KEY")
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
                    print(red("Invalid environment variable name."))
                    return 2
                provider["settings"]["apiKey"] = "{env:" + env_name + "}"
                api_key_env = env_name
            else:
                print(yellow("WARNING: this stores the API key as plaintext in the OpenCode config."))
                provider["settings"]["apiKey"] = api_key
        replaced = [key for key, entry in entries.items()
                    if upsert_model(provider, key, entry)]
        for key in replaced:
            print(yellow(f"NOTE: existing model '{key}' will be updated."))
    except ConfigError as exc:
        print(f"\n{red('ERROR')}: {exc}")
        return 1

    if args.dry_run:
        display_config = _redact_inline_api_keys(config)
        print(bold(f"\n=== DRY RUN — proposed config for {config_path} ===\n"))
        print(json.dumps(display_config, indent=2, ensure_ascii=False))
        return 0

    if has_comments(config_path):
        print(yellow("\nNOTE: saving will normalize JSONC to JSON; comments and trailing commas are not preserved."))
    if not args.yes and not ask_yn(f"\nWrite to {config_path}?", True):
        print("Cancelled — nothing was written.")
        return 0
    try:
        backup_path = save_config(config_path, config, backup=not args.no_backup)
    except ConfigError as exc:
        print(f"\n{red('ERROR')}: {exc}")
        return 1
    if backup_path:
        print(dim(f"Backup: {backup_path}"))
    print(green(f"Wrote {config_path}"))
    print(bold("\nConfigured models:"))
    for key in entries:
        print(f"  {cyan(provider_id + '/' + key)}")
    print(dim("\nIn OpenCode: run /models to select a configured model."))
    if api_key_env:
        print(dim(f"OpenCode reads the API key from environment variable {api_key_env}; export it before launching OpenCode."))
    return 0


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        return _main(args)
    except (PromptAborted, KeyboardInterrupt):
        print("\nCancelled — no changes were written.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

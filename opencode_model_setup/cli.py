"""Interactive CLI: discover local models and write OpenCode config."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys

from . import __version__
from .config import (DEFAULT_CONFIG, ConfigError, has_comments, load_config,
                     save_config, upsert_model, upsert_provider)
from .server import (DEFAULT_URL, ServerError, detect_context, extra_bits,
                     fetch_models, model_status, normalize_url, test_model)

# ANSI colors only when attached to a terminal
_TTY = sys.stdout.isatty()


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _TTY else text


def green(t): return _c("32", t)
def yellow(t): return _c("33", t)
def cyan(t): return _c("36", t)
def dim(t): return _c("2", t)
def bold(t): return _c("1", t)


# ------------------------------------------------------------- prompt helpers

def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{dim(default)}]" if default else ""
    while True:
        try:
            ans = input(f"{prompt}{suffix}: ").strip()
        except EOFError:
            ans = ""
        if ans:
            return ans
        if default:
            return default


def ask_yn(prompt: str, default: bool = True) -> bool:
    d = green("Y/n") if default else yellow("y/N")
    while True:
        try:
            ans = input(f"{prompt} [{d}]: ").strip().lower()
        except EOFError:
            ans = ""
        if not ans:
            return default
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no"):
            return False
        print("  Please answer y or n.")


def ask_int(prompt: str, default: int) -> int:
    while True:
        raw = ask(prompt, str(default))
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
        print("  Please enter a positive integer.")


def slugify(model_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", model_id.lower()).strip("-") or "model"


# ------------------------------------------------------------------ listing

STATUS_STYLE = {
    "loaded": (green, "LOADED"),
    "unloaded": (yellow, "unloaded"),
    "unknown": (dim, "unknown"),
}


def print_model_table(models: list[dict]) -> None:
    """Print models grouped: loaded first, then unloaded/unknown."""
    loaded = [m for m in models if model_status(m) == "loaded"]
    rest = [m for m in models if model_status(m) != "loaded"]

    def section(title: str, items: list[dict]) -> None:
        if not items:
            return
        print(bold(title))
        for m in items:
            mid = m.get("id", "?")
            status = model_status(m)
            style, label = STATUS_STYLE[status]
            extras = ", ".join(extra_bits(m))
            print(f"  {cyan('•')} {mid}  {style(label.upper())}"
                  + (dim(f"  ({extras})") if extras else ""))
        print()

    section("Loaded models (ready now):", loaded)
    section("Unloaded models (server loads them on demand):", rest)


def select_interactive(models: list[dict], order: list[int]) -> list[dict]:
    """Let the user pick models. `order` maps display position -> index."""
    print("Enter numbers to configure, e.g. '1' or '1,3' or '2-4',")
    print("'all', or 'q' to quit.")
    while True:
        ans = input(f"{bold('Select')}: ").strip().lower()
        if ans in ("q", "quit", "exit"):
            return []
        if ans in ("all", "*"):
            return [models[i] for i in order]
        picked: list[int] = []
        try:
            for part in ans.split(","):
                part = part.strip()
                if not part:
                    continue
                if "-" in part:
                    a, b = part.split("-", 1)
                    picked.extend(range(int(a), int(b) + 1))
                else:
                    picked.append(int(part))
        except ValueError:
            print("  Invalid input. Try again, e.g. '1,3' or 'all'.")
            continue
        chosen = [models[order[i - 1]] for i in picked if 1 <= i <= len(order)]
        if chosen:
            return chosen
        print("  No valid selections.")


def resolve_select_arg(spec: str, models: list[dict],
                       order: list[int]) -> list[dict]:
    """Resolve --select: indices ('1,3'), ranges ('2-4'), 'all', or model ids."""
    if spec.strip().lower() in ("all", "*"):
        return [models[i] for i in order]
    by_id = {m.get("id", ""): m for m in models}
    chosen: list[dict] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part in by_id:
            chosen.append(by_id[part])
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                idxs = range(int(a), int(b) + 1)
            else:
                idxs = [int(part)]
        except ValueError:
            raise SystemExit(f"--select: cannot parse '{part}' "
                             "(use numbers, ranges, model ids, or 'all')")
        for i in idxs:
            if not 1 <= i <= len(order):
                raise SystemExit(f"--select: number {i} out of range")
            chosen.append(models[order[i - 1]])
    if not chosen:
        raise SystemExit("--select: nothing matched.")
    # de-dup, keep order
    seen, out = set(), []
    for m in chosen:
        key = id(m)
        if key not in seen:
            seen.add(key)
            out.append(m)
    return out


# ---------------------------------------------------------- per-model setup

def configure_model(model: dict, auto: bool) -> tuple[str, dict]:
    """Build one OpenCode model entry, asking the user (or using defaults)."""
    mid = model.get("id", slugify(str(model)))
    print(bold(f"\n--- Model: {mid} ---"))

    if auto:
        model_key = slugify(mid)
        name = mid
        context = detect_context(model) or 32768
        output = 8192
        tools = True
        reasoning_field = None
        max_tokens_field = None
    else:
        model_key = ask("OpenCode model id (provider/<id>)", slugify(mid))
        name = ask("Display name", mid)
        context = ask_int("Context window (tokens)",
                          detect_context(model) or 32768)
        output = ask_int("Max output tokens", 8192)
        tools = ask_yn("Support tool calling?", True)
        reasoning_field = None
        max_tokens_field = None
        if ask_yn("Model streams reasoning in a custom field "
                  "(e.g. reasoning_content)?", False):
            reasoning_field = ask("Reasoning field name", "reasoning_content")
        if ask_yn("Endpoint needs 'max_tokens' "
                  "(instead of max_completion_tokens)?", False):
            max_tokens_field = "max_tokens"

    entry: dict = {
        "modelID": mid,
        "name": name,
        "capabilities": {"tools": tools, "input": ["text"], "output": ["text"]},
        "limit": {"context": context, "output": output},
    }
    compat: dict = {}
    if reasoning_field:
        compat["reasoningField"] = reasoning_field
    if max_tokens_field:
        compat["maxTokensField"] = max_tokens_field
    if compat:
        entry["compatibility"] = compat
    return model_key, entry


# --------------------------------------------------------------------- main

def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="opencode-model-setup",
        description="Discover models on a local OpenAI-compatible server "
                    "and write them into the OpenCode config.",
    )
    ap.add_argument("--url", help=f"Server URL (default: {DEFAULT_URL})")
    ap.add_argument("--api-key", help="API key / bearer token "
                    "(prompted securely if omitted)")
    ap.add_argument("--config", default=DEFAULT_CONFIG,
                    help=f"OpenCode config file (default: {DEFAULT_CONFIG})")
    ap.add_argument("--provider", help="Provider id key in the config")
    ap.add_argument("--provider-name", help="Provider display name")
    ap.add_argument("--select",
                    help="Models to configure: numbers ('1,3'), ranges ('2-4'), "
                         "model ids, or 'all' (skips the picker)")
    ap.add_argument("--list", action="store_true",
                    help="Only list the server's models, then exit")
    ap.add_argument("--test", action="store_true",
                    help="Send a tiny request to each selected model to "
                         "verify it works (also warms up unloaded models)")
    ap.add_argument("--yes", "-y", action="store_true",
                    help="Accept all defaults without asking "
                         "(requires --select)")
    ap.add_argument("--no-backup", action="store_true",
                    help="Do not create a .bak copy of the config")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print the resulting config instead of writing it")
    ap.add_argument("--version", action="version",
                    version=f"%(prog)s {__version__}")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    print(bold("=== OpenCode model setup ===") + "\n")

    # 1. Server URL ------------------------------------------------------
    url = args.url or ask("Server URL", DEFAULT_URL)
    try:
        url = normalize_url(url)
    except ServerError as e:
        print(f"{_c('31', 'ERROR')}: {e}")
        return 1
    print(f"\nEndpoint: {cyan(url + '/models')}")

    # 2. API key ---------------------------------------------------------
    api_key = args.api_key
    if api_key is None:
        try:
            api_key = getpass.getpass(
                "API key (hidden input, leave empty if none): ").strip()
        except Exception:
            api_key = input("API key (leave empty if none): ").strip()

    # 3. Discover models -------------------------------------------------
    try:
        models = fetch_models(url, api_key)
    except ServerError as e:
        print(f"\n{_c('31', 'ERROR')}: {e}")
        return 1
    print(f"\nFound {bold(str(len(models)))} model(s).\n")
    print_model_table(models)

    if args.list:
        return 0

    # Display order: loaded models first
    order = ([i for i, m in enumerate(models)
              if model_status(m) == "loaded"]
             + [i for i, m in enumerate(models)
                if model_status(m) != "loaded"])

    # 4. Selection -------------------------------------------------------
    if args.select:
        chosen = resolve_select_arg(args.select, models, order)
    elif args.yes:
        print(f"{_c('31', 'ERROR')}: --yes needs --select "
              "(e.g. --select all)")
        return 1
    else:
        chosen = select_interactive(models, order)
        if not chosen:
            print("Cancelled.")
            return 1
    print(f"\nSelected {len(chosen)} model(s): "
          + ", ".join(m.get("id", "?") for m in chosen))

    # 5. Provider --------------------------------------------------------
    print(bold("\n--- Provider ---"))
    provider_id = args.provider or ask("Provider id (config key)", "local")
    provider_name = args.provider_name or ask(
        "Provider display name", provider_id.replace("-", " ").capitalize())

    # 6. Per-model entries ----------------------------------------------
    entries: dict[str, dict] = {}
    for m in chosen:
        key, entry = configure_model(m, auto=args.yes)
        entries[key] = entry

    # 7. Optional verification ------------------------------------------
    if args.test:
        print(bold("\n--- Testing models ---"))
        for m in chosen:
            mid = m.get("id", "?")
            print(f"  {mid} ... ", end="", flush=True)
            ok, detail = test_model(url, api_key, mid)
            print(green("OK") if ok else red_or(detail))
            if not ok and not ask_yn(
                    f"  Model failed ({detail}). Configure it anyway?",
                    False):
                failed_key = next((k for k, v in entries.items()
                                   if v["modelID"] == mid), None)
                if failed_key:
                    del entries[failed_key]

    if not entries:
        print(yellow("\nNo models left to configure — nothing to write."))
        return 0

    # 8. Merge into config ------------------------------------------------
    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(f"{_c('31', 'ERROR')}: {e}")
        return 1
    prov = upsert_provider(cfg, provider_id, name=provider_name,
                           base_url=url)

    if api_key and not args.yes:
        if ask_yn("Store API key as an env var reference ({env:...}) "
                  "instead of inline?", True):
            var = ask("Env var name",
                      f"{provider_id.upper().replace('-', '_')}_API_KEY")
            prov["settings"]["apiKey"] = "{env:" + var + "}"
        else:
            prov["settings"]["apiKey"] = api_key
    elif api_key:
        prov["settings"].setdefault(
            "apiKey", "{env:" + provider_id.upper().replace("-", "_")
            + "_API_KEY}")

    replaced = []
    for key, entry in entries.items():
        if upsert_model(prov, key, entry):
            replaced.append(key)
    for key in replaced:
        print(yellow(f"\nNOTE: '{key}' already existed — updated in place."))

    # 9. Write -------------------------------------------------------------
    out = json.dumps(cfg, indent=2) + "\n"
    if args.dry_run:
        print(bold(f"\n=== DRY RUN — would write {args.config} ===\n"))
        print(out)
        return 0

    if has_comments(args.config):
        print(yellow("\nWARNING: writing JSON will remove comments from "
                     "the config file."))
    if not args.yes and not ask_yn(f"\nWrite to {args.config}?", True):
        print("Cancelled — nothing was written.")
        return 0

    backup = save_config(args.config, cfg, backup=not args.no_backup)
    if backup:
        print(dim(f"Backup: {backup}"))
    print(green(f"Wrote {args.config}"))

    print(bold("\nConfigured models:"))
    for key in entries:
        print(f"  {cyan(provider_id + '/' + key)}")
    print(dim("\nIn OpenCode: /models to pick one, or set a default with"))
    print(dim(f'  "model": "{provider_id}/<id>"  in your config.'))
    if "{env:" in json.dumps(prov.get("settings", {})):
        print(dim("\nRemember: export the API key env var in your shell "
                  "before starting OpenCode."))
    return 0


def red_or(text: str) -> str:
    return _c("31", f"FAILED ({text})")


if __name__ == "__main__":
    raise SystemExit(main())

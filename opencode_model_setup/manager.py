"""Interactive manager for existing OpenCode providers and models.

The manager edits the user's real OpenCode config directly. It does not add
private ownership metadata or custom fields.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re

from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Static

from .config import DEFAULT_CONFIG, ConfigError, load_config, save_config, upsert_model
from .server import ServerError, detect_context, fetch_models, model_status, normalize_url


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


class EditDialog(ModalScreen[dict | None]):
    """Small reusable form dialog for editing provider/model fields."""

    CSS = """
    EditDialog { align: center middle; }
    #dialog { width: 76; max-height: 90%; border: round $accent; background: $surface; padding: 1 2; }
    #dialog-title { text-style: bold; margin-bottom: 1; }
    .field-label { margin-top: 1; color: $text-muted; }
    #dialog-buttons { height: 3; margin-top: 1; align-horizontal: right; }
    #dialog-buttons Button { margin-left: 1; }
    """

    def __init__(self, title: str, fields: list[tuple[str, str, str, bool]]) -> None:
        super().__init__()
        self.dialog_title = title
        self.fields = fields

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(self.dialog_title, id="dialog-title")
            for field_id, label, value, secret in self.fields:
                yield Label(label, classes="field-label")
                yield Input(value=value, password=secret, id=field_id)
            with Horizontal(id="dialog-buttons"):
                yield Button("Cancel", variant="default", id="cancel")
                yield Button("Save", variant="primary", id="save")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
        elif event.button.id == "save":
            self.dismiss({
                field_id: self.query_one(f"#{field_id}", Input).value
                for field_id, _, _, _ in self.fields
            })


class ConfirmDialog(ModalScreen[bool]):
    """Explicit confirmation before destructive changes."""

    CSS = """
    ConfirmDialog { align: center middle; }
    #confirm-box { width: 60; border: round $warning; background: $surface; padding: 1 2; }
    #confirm-buttons { height: 3; margin-top: 1; align-horizontal: right; }
    #confirm-buttons Button { margin-left: 1; }
    """

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-box"):
            yield Static(self.message)
            with Horizontal(id="confirm-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Confirm", variant="error", id="confirm")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")


class ProviderModelManager(App):
    """Full-screen terminal interface for OpenCode provider/model management."""

    TITLE = "OpenCode Provider & Model Manager"
    SUB_TITLE = "Manage providers, models and defaults"
    CSS = """
    Screen { layout: vertical; }
    #summary { height: 2; padding: 0 2; background: $panel; content-align: left middle; }
    #workspace { height: 1fr; }
    #provider-pane { width: 1fr; min-width: 26; border: round $primary; margin: 0 1 1 1; }
    #model-pane { width: 2fr; min-width: 36; border: round $primary; margin: 0 1 1 0; }
    .pane-title { height: 1; text-style: bold; padding-left: 1; background: $boost; }
    DataTable { height: 1fr; }
    #details { height: 4; min-height: 4; padding: 0 1; border-top: solid $primary; }
    #actions { height: 3; min-height: 3; padding: 0 1; align-horizontal: left; }
    #actions Button { margin: 0 1 0 0; min-width: 12; }
    #status { height: 1; padding: 0 2; color: $text-muted; }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("e", "edit_provider", "Edit provider"),
        ("m", "edit_model", "Edit model"),
        ("d", "set_default", "Set default"),
        ("ctrl+d", "clear_default", "Clear default"),
        ("x", "remove_selected", "Remove model"),
        ("shift+x", "remove_provider", "Remove provider"),
        ("a", "discover", "Discover/add models"),
        ("f", "refresh_catalog", "Refresh catalog"),
        ("i", "install_catalog_model", "Install model"),
        ("r", "reload", "Reload config"),
    ]

    def __init__(self, config_path: str, backup: bool = True) -> None:
        super().__init__()
        self.config_path = config_path
        self.backup = backup
        self.config: dict = {}
        self.provider_id: str | None = None
        self.model_key: str | None = None
        self.catalog_models: list[dict] = []
        self.catalog_model_id: str | None = None
        self._catalog_refresh_generation = 0
        self._catalog_refreshing = False

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("", id="summary")
        with Horizontal(id="workspace"):
            with Vertical(id="provider-pane"):
                yield Static("PROVIDERS", classes="pane-title")
                yield DataTable(id="providers", cursor_type="row", zebra_stripes=True)
            with Vertical(id="model-pane"):
                yield Static("MODELS", classes="pane-title")
                yield DataTable(id="models", cursor_type="row", zebra_stripes=True)
                yield Static("Select a provider and model to inspect details.", id="details")
        with Horizontal(id="actions"):
            yield Button("Edit provider", id="edit-provider")
            yield Button("Edit model", id="edit-model")
            yield Button("Set default", id="default", variant="success")
            yield Button("Clear default", id="clear-default", variant="warning")
            yield Button("Refresh", id="refresh-catalog")
            yield Button("Install model", id="install-catalog", variant="primary")
            yield Button("Discover", id="discover")
            yield Button("Remove model", id="remove", variant="error")
            yield Button("Remove provider", id="remove-provider", variant="error")
        yield Static("Ready", id="status")
        yield Footer()

    def on_mount(self) -> None:
        providers = self.query_one("#providers", DataTable)
        providers.add_columns("Provider", "Endpoint")
        models = self.query_one("#models", DataTable)
        models.add_columns("Model", "Context", "Status")
        self.reload_config()

    def notify_status(self, message: str, severity: str = "information") -> None:
        self.query_one("#status", Static).update(message)
        self.notify(message, severity=severity, timeout=4)

    def reload_config(self) -> None:
        self._catalog_refresh_generation += 1
        self._catalog_refreshing = False
        self.query_one("#refresh-catalog", Button).disabled = False
        try:
            candidate = load_config(self.config_path)
            _providers(candidate)  # Validate before replacing the last good in-memory config.
            self.config = candidate
            self.refresh_tables()
            self.notify_status(f"Loaded {self.config_path}")
        except ConfigError as exc:
            self.notify_status(
                f"Reload failed; keeping the last successfully loaded configuration. {exc}",
                "error",
            )

    def refresh_tables(self) -> None:
        provider_table = self.query_one("#providers", DataTable)
        model_table = self.query_one("#models", DataTable)
        provider_table.clear()
        model_table.clear()
        providers = _providers(self.config)
        for provider_id, provider in providers.items():
            if not isinstance(provider, dict):
                provider_table.add_row(f"{provider_id} [invalid]", "—", key=provider_id)
                continue
            settings = provider.get("settings", {})
            settings = settings if isinstance(settings, dict) else {}
            provider_name = str(provider.get("name", provider_id))
            provider_table.add_row(
                f"{provider_name} ({provider_id})",
                str(settings.get("baseURL", "")),
                key=provider_id,
            )
        if self.provider_id not in providers:
            self.provider_id = next(iter(providers), None)
        if self.provider_id:
            provider_table.move_cursor(row=list(providers).index(self.provider_id))
            self.populate_models()
        else:
            self.model_key = None
            self.catalog_model_id = None
            self.catalog_models = []
            model_table.clear()
            self.update_details()
        default = self.config.get("model", "(not set)")
        self.query_one("#summary", Static).update(
            f"Providers  {len(providers)}    ·    Default  {default}"
        )
        self.update_action_bar()

    def populate_models(self) -> None:
        table = self.query_one("#models", DataTable)
        table.clear()
        self.model_key = None
        self.catalog_model_id = None
        if not self.provider_id:
            self.update_details()
            self.update_action_bar()
            return
        provider = _providers(self.config).get(self.provider_id, {})
        if not isinstance(provider, dict):
            self.update_details()
            self.update_action_bar()
            return
        try:
            models = _models(provider)
        except ConfigError as exc:
            table.add_row("[invalid models configuration]", "—", "Invalid", key="invalid:models")
            self.query_one("#details", Static).update(str(exc))
            self.update_action_bar()
            return
        installed_by_id = {}
        for key, model in models.items():
            if not isinstance(model, dict):
                table.add_row(key, "—", "Invalid", key="installed:" + key)
                continue
            model_id = str(model.get("modelID", key))
            installed_by_id[model_id] = key
            limit = model.get("limit", {})
            context = limit.get("context", "") if isinstance(limit, dict) else ""
            table.add_row(str(model.get("name", key)), str(context or "—"),
                          "Installed", key="installed:" + key)
            if self.model_key is None and self.catalog_model_id is None:
                self.model_key = key
        for item in self.catalog_models:
            model_id = item["id"]
            if model_id in installed_by_id:
                continue
            context = detect_context(item) or ""
            display_name = str(item.get("name") or item.get("display_name") or model_id)
            table.add_row(display_name, str(context or "—"), "Pending", key="pending:" + model_id)
            if self.model_key is None and self.catalog_model_id is None:
                self.catalog_model_id = model_id
        if table.row_count:
            table.move_cursor(row=0)
        self.update_details()
        self.update_action_bar()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == "providers":
            selected_provider = str(event.row_key.value)
            if selected_provider != self.provider_id:
                self._catalog_refresh_generation += 1
                self._catalog_refreshing = False
                self.query_one("#refresh-catalog", Button).disabled = False
                self.catalog_models = []
                self.catalog_model_id = None
            self.provider_id = selected_provider
            self.populate_models()
        elif event.data_table.id == "models":
            row_key = str(event.row_key.value)
            if row_key.startswith("installed:"):
                self.model_key = row_key.removeprefix("installed:")
                self.catalog_model_id = None
            elif row_key.startswith("pending:"):
                self.model_key = None
                self.catalog_model_id = row_key.removeprefix("pending:")
            self.update_details()
            self.update_action_bar()

    def update_action_bar(self) -> None:
        """Show only actions that make sense for the current selection."""
        selected_provider = bool(self.provider_id)
        installed = bool(self.model_key)
        pending = bool(self.catalog_model_id)
        provider_context = selected_provider and not installed and not pending
        is_default = installed and self.config.get("model") == f"{self.provider_id}/{self.model_key}"
        visibility = {
            "edit-provider": provider_context,
            "edit-model": installed,
            "default": installed and not is_default,
            "clear-default": is_default,
            "refresh-catalog": selected_provider,
            "install-catalog": pending,
            "discover": True,
            "remove": installed,
            "remove-provider": provider_context,
        }
        for button_id, visible in visibility.items():
            self.query_one(f"#{button_id}", Button).display = visible

    def update_details(self) -> None:
        details = self.query_one("#details", Static)
        if not self.provider_id:
            details.update("No provider selected.")
            return
        provider = _providers(self.config).get(self.provider_id, {})
        if not isinstance(provider, dict):
            details.update("Invalid provider entry.")
            return
        try:
            models = _models(provider)
        except ConfigError as exc:
            details.update(str(exc))
            return
        if not self.model_key:
            if self.catalog_model_id:
                item = next((entry for entry in self.catalog_models
                             if entry["id"] == self.catalog_model_id), {})
                details.update(
                    f"{self.provider_id}  /  {self.catalog_model_id}  ·  PENDING\n"
                    f"Context: {detect_context(item) or 'unknown'}  ·  "
                    f"Server: {model_status(item)}"
                )
            else:
                details.update(
                    f"{self.provider_id}  ·  No configured models. "
                    "Refresh the catalog to discover available models."
                )
            return
        model = models.get(self.model_key, {})
        if not isinstance(model, dict):
            details.update("Invalid model entry.")
            return
        limit = model.get("limit", {})
        limit = limit if isinstance(limit, dict) else {}
        default = self.config.get("model") == f"{self.provider_id}/{self.model_key}"
        details.update(
            f"{self.provider_id}  /  {self.model_key}"
            f"  {'· DEFAULT' if default else ''}\n"
            f"API ID: {model.get('modelID', self.model_key)}  ·  "
            f"Context: {limit.get('context', '—')}  ·  Output: {limit.get('output', '—')}"
        )
        self.update_action_bar()

    def save_changes(self) -> None:
        # A config mutation invalidates any catalog response fetched against the
        # previous provider URL or model set.
        self._catalog_refresh_generation += 1
        self._catalog_refreshing = False
        self.query_one("#refresh-catalog", Button).disabled = False
        try:
            backup_path = save_config(self.config_path, self.config, backup=self.backup)
            self.refresh_tables()
            message = f"Saved configuration: {self.config_path}"
            if backup_path:
                message += f" (backup: {os.path.basename(backup_path)})"
            self.notify_status(message)
        except ConfigError as exc:
            self.notify_status(str(exc), "error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "edit-provider": self.action_edit_provider,
            "edit-model": self.action_edit_model,
            "default": self.action_set_default,
            "clear-default": self.action_clear_default,
            "discover": self.action_discover,
            "refresh-catalog": self.action_refresh_catalog,
            "install-catalog": self.action_install_catalog_model,
            "remove": self.action_remove,
            "remove-provider": self.action_remove_provider,
            "reload": self.reload_config,
        }
        action = actions.get(event.button.id)
        if action:
            action()

    def action_edit_provider(self) -> None:
        if not self.provider_id:
            self.notify_status("Select a provider first.", "warning")
            return
        provider = _providers(self.config)[self.provider_id]
        if not isinstance(provider, dict):
            self.notify_status("Invalid provider entry.", "error")
            return
        try:
            settings = _provider_settings(provider)
        except ConfigError as exc:
            self.notify_status(str(exc), "error")
            return
        self.push_screen(EditDialog(
            f"Edit provider: {self.provider_id}",
            [
                ("name", "Display name", str(provider.get("name", self.provider_id)), False),
                ("url", "Base URL", str(settings.get("baseURL", "")), False),
                ("credential", "New API key (leave blank to keep)", "", True),
                ("env", "Environment variable name (optional; takes precedence)", "", False),
                ("remove_key", "Type REMOVE to delete the stored credential", "", False),
            ],
        ), self.finish_provider_edit)

    def finish_provider_edit(self, values: dict | None) -> None:
        if values is None or not self.provider_id:
            return
        provider = _providers(self.config)[self.provider_id]
        try:
            settings = _provider_settings(provider)
        except ConfigError as exc:
            self.notify_status(str(exc), "error")
            return
        env_name = values["env"].strip()
        if env_name and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
            self.notify_status("Invalid environment variable name.", "error")
            return
        normalized_url = None
        if values["url"].strip():
            try:
                normalized_url = normalize_url(values["url"].strip())
            except ServerError as exc:
                self.notify_status(f"Invalid base URL: {exc}", "error")
                return
        provider["name"] = values["name"].strip() or self.provider_id
        if normalized_url:
            settings["baseURL"] = normalized_url
        secret = values["credential"]
        if values["remove_key"].strip() == "REMOVE":
            settings.pop("apiKey", None)
        if env_name:
            settings["apiKey"] = "{env:" + env_name + "}"
        elif secret:
            settings["apiKey"] = secret
        self.save_changes()

    def action_edit_model(self) -> None:
        if not self.provider_id or not self.model_key:
            self.notify_status("Select a model first.", "warning")
            return
        try:
            model = _models(_providers(self.config)[self.provider_id])[self.model_key]
        except ConfigError as exc:
            self.notify_status(str(exc), "error")
            return
        if not isinstance(model, dict):
            self.notify_status("Invalid model entry.", "error")
            return
        limit = model.get("limit", {})
        limit = limit if isinstance(limit, dict) else {}
        caps = model.get("capabilities", {})
        caps = caps if isinstance(caps, dict) else {}
        self.push_screen(EditDialog(
            f"Edit model: {self.provider_id}/{self.model_key}",
            [
                ("key", "Model key", self.model_key, False),
                ("name", "Display name", str(model.get("name", self.model_key)), False),
                ("model_id", "API model ID", str(model.get("modelID", self.model_key)), False),
                ("context", "Context tokens", str(limit.get("context", "")), False),
                ("output", "Output tokens", str(limit.get("output", "")), False),
                ("tools", "Tool calling: true / false / blank to keep",
                 str(caps.get("tools", "" )).lower(), False),
            ],
        ), self.finish_model_edit)

    def finish_model_edit(self, values: dict | None) -> None:
        if values is None or not self.provider_id or not self.model_key:
            return
        provider = _providers(self.config)[self.provider_id]
        models = _models(provider)
        old_key = self.model_key
        new_key = values["key"].strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", new_key):
            self.notify_status("Invalid model key.", "error")
            return
        if new_key != old_key and new_key in models:
            self.notify_status("That model key already exists.", "error")
            return
        model = models[old_key]
        limit = model.get("limit", {})
        caps = model.get("capabilities", {})
        if not isinstance(limit, dict) or not isinstance(caps, dict):
            self.notify_status("Model limit/capabilities must be objects.", "error")
            return
        parsed_limits = {}
        for field in ("context", "output"):
            raw = values[field].strip()
            if raw:
                if not raw.isdigit() or int(raw) <= 0:
                    self.notify_status(f"{field} must be a positive integer.", "error")
                    return
                parsed_limits[field] = int(raw)
        tools = values["tools"].strip().lower()
        if tools not in ("", "true", "false"):
            self.notify_status("Tool calling must be true, false, or blank.", "error")
            return

        effective_context = parsed_limits.get("context", limit.get("context"))
        effective_output = parsed_limits.get("output", limit.get("output"))
        try:
            if (effective_context is not None and effective_output is not None
                    and int(effective_output) > int(effective_context)):
                self.notify_status("Output token limit cannot exceed the context window.", "error")
                return
        except (TypeError, ValueError):
            # Preserve unrelated edits when an existing legacy limit is malformed.
            pass

        model["name"] = values["name"].strip() or old_key
        model["modelID"] = values["model_id"].strip() or old_key
        if parsed_limits:
            model.setdefault("limit", {}).update(parsed_limits)
        if tools:
            model.setdefault("capabilities", {})["tools"] = tools == "true"
        if new_key != old_key:
            rebuilt = {
                new_key if key == old_key else key: value
                for key, value in models.items()
            }
            provider["models"] = rebuilt
            if self.config.get("model") == f"{self.provider_id}/{old_key}":
                self.config["model"] = f"{self.provider_id}/{new_key}"
            self.model_key = new_key
        self.save_changes()

    def action_set_default(self) -> None:
        if not self.provider_id or not self.model_key:
            self.notify_status("Select a model first.", "warning")
            return
        self.config["model"] = f"{self.provider_id}/{self.model_key}"
        self.save_changes()

    def action_clear_default(self) -> None:
        if "model" not in self.config:
            self.notify_status("No default model is currently configured.", "warning")
            return
        self.config.pop("model", None)
        self.save_changes()

    def action_remove(self) -> None:
        if not self.provider_id or not self.model_key:
            self.notify_status("Select a model first; use Shift+x to remove a provider.", "warning")
            return
        message = f"Remove model '{self.provider_id}/{self.model_key}'?"
        self.push_screen(ConfirmDialog(message), self.finish_remove)

    def finish_remove(self, confirmed: bool) -> None:
        if not confirmed or not self.provider_id:
            return
        providers = _providers(self.config)
        if self.model_key:
            provider = providers[self.provider_id]
            models = _models(provider)
            model_ref = f"{self.provider_id}/{self.model_key}"
            del models[self.model_key]
        else:
            model_ref = None
            del providers[self.provider_id]
        if model_ref and self.config.get("model") == model_ref:
            self.config.pop("model", None)
        if not model_ref and isinstance(self.config.get("model"), str):
            if self.config["model"].startswith(self.provider_id + "/"):
                self.config.pop("model", None)
        self.model_key = None
        self.provider_id = next(iter(providers), None)
        self.save_changes()

    def action_remove_provider(self) -> None:
        if not self.provider_id:
            self.notify_status("Select a provider first.", "warning")
            return
        self.push_screen(
            ConfirmDialog(f"Remove provider '{self.provider_id}' and all its models?"),
            self.finish_remove_provider,
        )

    def finish_remove_provider(self, confirmed: bool) -> None:
        if not confirmed or not self.provider_id:
            return
        provider_id = self.provider_id
        del _providers(self.config)[provider_id]
        if isinstance(self.config.get("model"), str) and self.config["model"].startswith(provider_id + "/"):
            self.config.pop("model", None)
        self.provider_id = next(iter(_providers(self.config)), None)
        self.model_key = None
        self.save_changes()

    def action_refresh_catalog(self) -> None:
        if not self.provider_id:
            self.notify_status("Select a provider first.", "warning")
            return
        if self._catalog_refreshing:
            self.notify_status("A catalog refresh is already running.", "warning")
            return
        provider_id = self.provider_id
        provider = _providers(self.config).get(provider_id, {})
        if not isinstance(provider, dict):
            self.notify_status("Invalid provider entry.", "error")
            return
        settings = provider.get("settings", {})
        if not isinstance(settings, dict) or not settings.get("baseURL"):
            self.notify_status("Selected provider has no valid baseURL configured.", "error")
            return
        try:
            url = normalize_url(str(settings["baseURL"]))
            credential = settings.get("apiKey", "")
            if isinstance(credential, str) and credential.startswith("{env:") and credential.endswith("}"):
                env_name = credential[5:-1]
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
                    raise ServerError("Provider has an invalid API-key environment reference.")
                credential = os.environ.get(env_name, "")
                if not credential:
                    raise ServerError(f"Environment variable {env_name} is unset or empty.")
            if not isinstance(credential, str):
                credential = ""
        except ServerError as exc:
            self.notify_status(f"Catalog refresh failed: {exc}", "error")
            return
        self._catalog_refresh_generation += 1
        generation = self._catalog_refresh_generation
        self._catalog_refreshing = True
        self.query_one("#refresh-catalog", Button).disabled = True
        self.notify_status(f"Refreshing catalog for {provider_id}…")
        self._fetch_catalog_worker(provider_id, url, credential, generation)

    @work(thread=True, exclusive=True, group="catalog-refresh")
    def _fetch_catalog_worker(
        self, provider_id: str, url: str, credential: str, generation: int
    ) -> None:
        try:
            models = fetch_models(url, credential)
            error = None
        except Exception as exc:
            models = None
            error = str(exc)
        try:
            self.call_from_thread(
                self._finish_catalog_refresh, provider_id, generation, models, error
            )
        except RuntimeError:
            return

    def _finish_catalog_refresh(
        self, provider_id: str, generation: int,
        models: list[dict] | None, error: str | None,
    ) -> None:
        if generation != self._catalog_refresh_generation:
            return
        self._catalog_refreshing = False
        self.query_one("#refresh-catalog", Button).disabled = False
        if provider_id != self.provider_id:
            return
        if error is not None or models is None:
            self.notify_status(f"Catalog refresh failed: {error or 'unknown error'}", "error")
            return
        provider = _providers(self.config).get(provider_id, {})
        if not isinstance(provider, dict):
            self.notify_status("Provider changed while refreshing; discard the result.", "warning")
            return
        try:
            configured = _models(provider)
        except ConfigError as exc:
            self.notify_status(str(exc), "error")
            return
        self.catalog_models = models
        self.catalog_model_id = None
        self.model_key = None
        self.populate_models()
        installed_ids = {
            str(model.get("modelID", key))
            for key, model in configured.items() if isinstance(model, dict)
        }
        pending = sum(item["id"] not in installed_ids for item in models)
        self.notify_status(
            f"Catalog refreshed: {len(models)} available, {pending} pending."
        )

    def action_install_catalog_model(self) -> None:
        if not self.provider_id or not self.catalog_model_id:
            self.notify_status("Select a pending catalog model first.", "warning")
            return
        provider = _providers(self.config).get(self.provider_id, {})
        if not isinstance(provider, dict):
            self.notify_status("Invalid provider entry.", "error")
            return
        item = next((entry for entry in self.catalog_models
                     if entry["id"] == self.catalog_model_id), None)
        if item is None:
            self.notify_status("Catalog entry is no longer available; refresh the catalog.", "error")
            return
        model_id = item["id"]
        model_key = re.sub(r"[^A-Za-z0-9._-]+", "-", model_id).strip(".-_") or "model"
        if not model_key[0].isalnum():
            model_key = "model-" + model_key
        try:
            models = _models(provider)
        except ConfigError as exc:
            self.notify_status(str(exc), "error")
            return
        base_key = model_key
        suffix = 2
        while model_key in models:
            existing = models[model_key]
            existing_id = existing.get("modelID", model_key) if isinstance(existing, dict) else None
            if existing_id == model_id:
                self.notify_status("This model is already installed.", "warning")
                return
            model_key = f"{base_key}-{suffix}"
            suffix += 1
        context = detect_context(item) or 32768
        entry = {
            "modelID": model_id,
            "name": str(item.get("name") or item.get("display_name") or model_id),
            "capabilities": {"tools": False, "input": ["text"], "output": ["text"]},
            "limit": {"context": context, "output": min(8192, context)},
        }
        try:
            upsert_model(provider, model_key, entry)
        except ConfigError as exc:
            self.notify_status(str(exc), "error")
            return
        self.model_key = model_key
        self.catalog_model_id = None
        self.save_changes()

    def action_discover(self) -> None:
        self.notify_status("Opening model discovery CLI; return here when it finishes.")
        from .cli import main as setup_main
        with self.suspend():
            provider_id = input("Provider ID [local]: ").strip() or "local"
            endpoint = input("OpenAI-compatible API base URL: ").strip()
            if endpoint:
                setup_main([
                    "--config", self.config_path,
                    "--provider", provider_id,
                    "--url", endpoint,
                ])
        self.reload_config()

    def action_reload(self) -> None:
        self.reload_config()

    def action_remove_selected(self) -> None:
        self.action_remove()


def run_manager(config_path: str, backup: bool = True) -> int:
    path = os.path.abspath(os.path.expanduser(config_path))
    try:
        load_config(path)
    except ConfigError as exc:
        print(f"ERROR: {exc}")
        return 1
    try:
        ProviderModelManager(path, backup=backup).run()
    except Exception as exc:
        # Keep terminal setup errors visible instead of swallowing them.
        print(f"Could not start the TUI: {exc}")
        return 1
    return 0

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

<div align="center">

# opencode-model-setup

**Manage OpenCode providers and models, and connect compatible LLM servers.**

Manage existing providers and models directly, then discover and add models from compatible servers.

[![CI](https://github.com/IFindMe/opencode-model-setup/actions/workflows/ci.yml/badge.svg)](https://github.com/IFindMe/opencode-model-setup/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![TUI](https://img.shields.io/badge/interface-terminal%20TUI-6A5ACD)](#interactive-tui)

[Quick start](#quick-start) · [Install](#install) · [Features](#what-it-does) · [CLI reference](#cli-reference) · [Troubleshooting](#troubleshooting)

</div>

<p align="center">
  <img src="assets/workflow.svg" alt="Workflow: discover models from a local inference server, select and configure them, then use them in OpenCode" width="100%">
</p>

---

## The problem

OpenCode supports custom OpenAI-compatible providers, but connecting a local inference
server means discovering its exact model IDs, creating provider configuration, and
getting context limits and compatibility settings right.

**opencode-model-setup manages that configuration over its full lifecycle.** Inspect, edit,
rename, set defaults, and remove providers or models offline. Discover models only when needed.

## Quick start

Requires Python 3.10+. Provider/model management works offline; server discovery requires
an OpenAI-compatible `/v1/models` endpoint. The optional `--test` check also uses
`/v1/chat/completions`.

### Install

The installer creates an isolated virtual environment under
`~/.local/share/opencode-model-setup` and adds command links to `~/.local/bin`.
It does not require `pipx`, `sudo`, or changes to system Python.

Review the installer before running it:

```bash
curl -fsSLo /tmp/opencode-model-setup-install.sh https://raw.githubusercontent.com/IFindMe/opencode-model-setup/main/install.sh
less /tmp/opencode-model-setup-install.sh
bash /tmp/opencode-model-setup-install.sh
```

To install the current feature branch before it is merged:

```bash
bash /tmp/opencode-model-setup-install.sh --branch feature/provider-model-manager
```

To update, download the latest installer again and run it. To uninstall:

```bash
bash /tmp/opencode-model-setup-install.sh --uninstall
```

If `~/.local/bin` is not already in your `PATH`, add it to your shell profile:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

### Run from a source checkout

```bash
git clone https://github.com/IFindMe/opencode-model-setup.git
cd opencode-model-setup
bash install.sh
```

The manager opens a full-screen, keyboard-driven terminal UI and reads your existing configuration. Its default
path is `~/.config/opencode/opencode.jsonc`. Use the provider and model tables to navigate,
inspect, edit, set defaults, remove entries, or launch model discovery.

### Non-interactive setup

```bash
opencode-model-setup-add \
  --url http://gpu-box:8000/v1 \
  --provider local-gpu \
  --select all \
  --yes
```

Non-interactive mode uses conservative defaults: tool calling is disabled unless you
pass `--tools`, context length is taken from server metadata when available (otherwise
32,768), output limit defaults to the lower of 8,192 and the selected context window, and
OpenCode's compatibility auto-detection is left enabled. Use `--dry-run` to preview the result before writing.

For authenticated servers, use an environment variable rather than putting the key in
command history. Existing provider credentials are reused during model discovery, so they
are not requested again:

```bash
export LOCAL_LLM_API_KEY='your-token'
opencode-model-setup-add \
  --url https://gpu-box:8000/v1 \
  --api-key-env LOCAL_LLM_API_KEY \
  --provider local-gpu \
  --select all \
  --yes
```

The generated OpenCode config stores `{env:LOCAL_LLM_API_KEY}`, not the token itself.
Export the variable in the environment used to launch OpenCode as well.

## Interactive TUI

Run `opencode-model-setup` to open the full-screen Textual interface. It operates directly on the existing
`providers` and `models` objects; it does not write private tags or ownership fields.

| Key | Action |
|---|---|
| `↑` / `↓` | Navigate provider and model tables |
| `e` | Edit selected provider |
| `m` | Edit selected model |
| `d` | Set selected model as the default |
| `Ctrl+d` | Clear the default model |
| `x` | Remove the selected model (with confirmation) |
| `Shift+x` | Remove the selected provider and all its models (with confirmation) |
| `a` | Discover/add models from a compatible server |
| `f` | Refresh the selected provider's live model catalog |
| `i` | Install the selected pending catalog model |
| `r` | Reload the config from disk |
| `q` | Quit |

The menu supports:

- List providers, endpoints, credential status, models, and the current default model.
- Edit provider display name, base URL, and credentials (keep, replace with a hidden key, store an environment-variable reference, or remove).
- Edit model display name, API model ID, context/output limits, and tool capability.
- Rename model keys and keep the configured default model reference in sync.
- Set or clear the default model.
- Remove a model or provider after explicit confirmation.
- Discover and add models from a compatible server.
- Refresh a provider's live `/models` catalog inside the TUI. Models already present in
  OpenCode are marked **Installed**; advertised models not configured locally are shown
  as **Pending**.
- Install a selected pending model directly from the catalog. Context metadata is used
  when advertised; otherwise conservative defaults are applied (32,768 context and up
  to 8,192 output tokens). Tool calling defaults to disabled and can be edited afterward.
- Remove an installed model from OpenCode configuration without affecting the server's
  model files or runtime.

The catalog is fetched on demand and is held in memory for the current TUI session.
Refreshing does not install, remove, or overwrite configured models. Catalog refresh
requires an OpenAI-compatible `/v1/models` endpoint; providers without that endpoint
can still be managed manually.

Existing credentials are reused during discovery. Environment-variable references remain
references; their values are never displayed. Missing referenced variables produce an
actionable error rather than silently prompting for a different key.

For scripted or non-interactive discovery, use `opencode-model-setup-add`; it retains
the original setup CLI options documented below.

## What it does

- **Full-screen terminal UI** — keyboard navigation, provider/model tables, edit dialogs, destructive-action confirmation, and status feedback.
- **Live model discovery** — reads the server's `/models` endpoint and validates the
  model IDs before offering them for selection.
- **Loaded-state awareness** — groups models reported as loaded/ready separately from
  unloaded or unknown models. Unknown status is not guessed.
- **Metadata-assisted defaults** — detects common context-window fields; lets you
  override context and output limits.
- **Optional completion test** — sends a minimal chat completion and can warm up a
  model. It retries the alternate token-limit field only when the server rejects the
  first field as unsupported.
- **OpenCode-aware config** — writes the documented OpenAI-compatible provider shape,
  including model IDs, capabilities, limits and optional compatibility fields.
- **Safe config updates** — merges into existing provider settings, validates config
  structure, creates timestamped backups, and uses an atomic replacement.
- **Secret-conscious handling** — supports hidden key entry and environment-variable
  references. `--dry-run` redacts inline API keys.
- **Small by design** — Textual provides the terminal UI; configuration parsing and safe writes use the Python standard library.

## Supported servers

Any server that implements the OpenAI-compatible endpoints used above should work.
Examples include:

| Server | Typical API base URL |
|---|---|
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (`llama-server`) | `http://host:8080/v1` |
| [Unsloth Studio](https://unsloth.ai/) | `http://host:8000/v1` |
| [vLLM](https://docs.vllm.ai/) | `http://host:8000/v1` |
| [LM Studio](https://lmstudio.ai/) | `http://host:1234/v1` |
| [Ollama](https://ollama.com/) | `http://host:11434/v1` |
| [KoboldCpp](https://github.com/LostRuins/koboldcpp) | Use its OpenAI-compatible API URL |
| [text-generation-webui](https://github.com/oobabooga/text-generation-webui) | Use its OpenAI extension URL |

Server-specific endpoint paths and authentication settings vary. Supply the API base
URL advertised by your server; reverse-proxy path prefixes are preserved. Redirects are
not followed, so bearer credentials are never forwarded to an unexpected redirect target.

## CLI reference

The options below belong to `opencode-model-setup-add`; the primary `opencode-model-setup` command opens the interactive manager.

| Option | Description |
|---|---|
| `--url URL` | API base URL. Accepts `host:port`, `http(s)://host:port`, or a full path such as `/openai/v1`. |
| `--api-key-env NAME` | Read the bearer token from an environment variable and store an OpenCode env reference. |
| `--api-key KEY` | Supply a bearer token directly. **Avoid on shared systems:** command arguments may be visible in process listings and shell history. |
| `--config PATH` | OpenCode config path. |
| `--provider ID` | Provider key under `providers`. Default: `local`. |
| `--provider-name NAME` | Human-readable provider name. |
| `--list` | Discover and list models without changing config. |
| `--select SPEC` | Select indexes (`1,3`), ranges (`2-4`), model IDs, or `all`. |
| `--test` | Test selected models before adding them. Failed models are skipped by default in `--yes` mode. |
| `--yes`, `-y` | Use safe defaults without interactive prompts; requires `--select`. |
| `--context TOKENS` | Override the context-window value for selected models. |
| `--output TOKENS` | Override the output-token limit for selected models. |
| `--tools` / `--no-tools` | Explicitly set tool-calling capability. Default in `--yes`: disabled. |
| `--reasoning-field NAME` | Record the custom streamed reasoning field, e.g. `reasoning_content`. |
| `--max-tokens-field FIELD` | Record `auto`, `max_tokens`, or `max_completion_tokens` compatibility. |
| `--timeout SECONDS` | Model discovery timeout (default: 15). |
| `--test-timeout SECONDS` | Per-model completion-test timeout (default: 120). |
| `--dry-run` | Print the proposed config without writing. Inline secrets are redacted. |
| `--no-backup` | Disable the timestamped pre-write backup. |
| `--version` | Print the installed version. |

### Useful examples

List the models served by llama.cpp:

```bash
opencode-model-setup-add --url http://gpu-box:8081/v1 --list
```

Configure one exact model ID and inspect the generated config:

```bash
opencode-model-setup-add \
  --url http://gpu-box:8000/v1 \
  --provider unsloth-local \
  --select 'unsloth/Inkling-2-Mini-GGUF' \
  --dry-run
```

Configure all models and mark tool calling as supported:

```bash
opencode-model-setup-add \
  --url http://gpu-box:8000/v1 \
  --provider local-gpu \
  --select all \
  --tools \
  --yes
```

Use a separate config file:

```bash
opencode-model-setup-add --config ./opencode.json --url http://127.0.0.1:1234/v1
```

## How compatibility fields work

The tool leaves optional compatibility settings unset by default so OpenCode can use
its own detection behavior.

- **Reasoning field:** set `--reasoning-field reasoning_content` only when your server's
  streamed assistant response actually contains that field. The name is server/model
  dependent; it is not inferred from the model name.
- **Token-limit field:** leave it at `auto` unless you have verified that the provider
  requires `max_tokens` or `max_completion_tokens`. `--test` checks the endpoint's
  behavior where possible, but it does not prove that every OpenCode feature works.
- **Tool calling:** enable it only for models and servers that support tool-call
  requests. A plain text completion test does not validate tool calling.

OpenCode configuration reference: <https://opencode.ai/docs/providers>.

## Configuration safety and behavior

- Existing unrelated providers, models and custom provider settings are retained. When a selected model already exists, generated fields are refreshed while unrelated custom model keys are kept.
- Before replacing an existing config, a timestamped `*.bak.<UTC timestamp>` copy is
  created unless `--no-backup` is specified.
- The new file is written to a temporary file in the same directory and atomically
  replaced, reducing the chance of leaving a truncated config after interruption.
- New config files are created with owner-only permissions (`0600`); existing file
  permissions are retained.
- JSONC is accepted on input. Saving normalizes it to JSON, so comments and trailing
  commas are **not preserved**.
- `--dry-run` does not create directories, backups or config files.

## Troubleshooting

**No models found**  
Check that the server is running and that `--url` points to the API base URL, normally
ending in `/v1`. Verify the endpoint directly with `curl http://HOST:PORT/v1/models`.

**HTTP 401 / 403**  
The endpoint requires authentication or the supplied key is invalid. Use
`--api-key-env NAME` or enter the key at the hidden prompt.

**Model appears as unloaded**  
This is server metadata, not necessarily an error. Some servers load a model only after
its first completion request; `--test` can trigger that load.

**Wrong context window**  
The server may report the model's theoretical maximum rather than the runtime context
configured for the loaded instance. Check the server launch flags and use `--context`
to override the value.

**Model test fails**  
Check the server's `/chat/completions` endpoint, model ID, API key and server logs. The
smoke test validates basic text generation only; it does not test reasoning streaming,
vision, structured output or tool calling.

## Development

```bash
python3 -m pip install -e '.[dev]'
python3 -m unittest discover -s tests -v
ruff check .
python3 -m build
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for development standards and [SECURITY.md](SECURITY.md)
for vulnerability reporting.

## License

MIT — see [LICENSE](LICENSE).

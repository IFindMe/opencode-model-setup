# opencode-model-setup

Point [OpenCode](https://opencode.ai) at **any locally-served model** in one
interactive command. It talks to your server's `/v1/models` API, lists what is
available (loaded and unloaded), lets you pick, and writes a correct provider
block into your OpenCode config — merging safely with what's already there.

Works with any **OpenAI-compatible** server: llama.cpp (`llama-server`),
[Unsloth Studio](https://unsloth.ai), vLLM, LM Studio, Ollama's OpenAI
endpoint, koboldcpp, text-generation-webui, gateways, and more.

## Features

- 🔎 **Dynamic discovery** — fetches the model list live from `<url>/models`
- 🟢 **Status aware** — groups *loaded* models (ready now) separately from
  *unloaded* ones (loaded on demand by the server)
- 📊 **Auto-fills settings** — reads `context_length`, quant, and other
  metadata the server reports, so defaults are usually correct
- ✅ **Optional smoke test** — sends a tiny request to verify each selected
  model actually responds (and warms up unloaded ones)
- 🧩 **Safe merging** — keeps existing providers/models/settings, supports
  JSONC (comments + trailing commas), and writes a `.bak` backup first
- 🔐 **No secrets in files** — can store the API key as an `{env:VAR}`
  reference instead of inline
- 🐍 **Zero dependencies** — Python 3.8+ stdlib only

## Install

```bash
# From a clone of this repo
pip install .

# Or just run it directly, no install needed
python3 -m opencode_model_setup
```

## Usage

### Interactive (the main flow)

```bash
opencode-model-setup
# or: python3 -m opencode_model_setup
```

```text
=== OpenCode model setup ===

Server URL [http://127.0.0.1:8000/v1]: http://100.100.3.6:8000/v1

Endpoint: http://100.100.3.6:8000/v1/models
API key (hidden input, leave empty if none): ****

Found 3 model(s).

Loaded models (ready now):
  • unsloth/Qwen4-35B-A3B-GGUF  LOADED  (quant=UD-Q4_K_XL, context=400000)

Unloaded models (server loads them on demand):
  • unsloth/Inkling-2-Mini-GGUF  UNLOADED  (quant=UD-IQ1_M)
  • local/Inkling-2-Mini-GGUF    UNLOADED  (quant=q8_0)

Select: 1

--- Provider ---
Provider id (config key) [local]: unsloth-local
...
Write to /home/you/.config/opencode/opencode.jsonc? [Y/n]: y
Backup: /home/you/.config/opencode/opencode.jsonc.bak
Wrote /home/you/.config/opencode/opencode.jsonc

Configured models:
  unsloth-local/qwen4-35b-a3b
```

Then in OpenCode: `/models` → pick your model. Config reloads live, no restart
needed.

### Common options

| Option | Description |
|---|---|
| `--url URL` | Server URL (skips the prompt). Bare `host:port` is accepted. |
| `--api-key KEY` | Bearer token (skips the hidden prompt). |
| `--config PATH` | Config file (default `~/.config/opencode/opencode.jsonc`). |
| `--list` | Only list the server's models, change nothing. |
| `--select SPEC` | `1,3`, `2-4`, model ids, or `all` — skips the picker. |
| `--test` | Verify each selected model with a tiny completion first. |
| `--yes` / `-y` | Accept all defaults without asking (needs `--select`). |
| `--provider ID` | Provider key to write under `providers`. |
| `--dry-run` | Print the resulting config without writing. |
| `--no-backup` | Skip the `.bak` copy. |

### Examples

```bash
# Just see what a server offers
opencode-model-setup --url http://gpu-box:8000/v1 --list

# Configure everything the server has, auto-verify, no questions asked
opencode-model-setup --url http://gpu-box:8000/v1 --select all --test --yes

# Add one specific model to an existing config, preview first
opencode-model-setup --url http://gpu-box:8000/v1 \
  --select unsloth/Qwen4-35B-A3B-GGUF --dry-run

# Non-default config location (e.g. a project-local one)
opencode-model-setup --config ./opencode.jsonc --url http://127.0.0.1:1234/v1
```

## What it writes

For the example server above, the config ends up like:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "providers": {
    "unsloth-local": {
      "name": "Unsloth local",
      "package": "@opencode/ai/providers/openai-compatible",
      "settings": {
        "baseURL": "http://100.100.3.6:8000/v1",
        "apiKey": "{env:UNSLOTH_LOCAL_API_KEY}"
      },
      "models": {
        "qwen4-35b-a3b": {
          "modelID": "unsloth/Qwen4-35B-A3B-GGUF",
          "name": "unsloth/Qwen4-35B-A3B-GGUF",
          "capabilities": { "tools": true, "input": ["text"], "output": ["text"] },
          "limit": { "context": 400000, "output": 8192 },
          "compatibility": {
            "reasoningField": "reasoning_content",
            "maxTokensField": "max_tokens"
          }
        }
      }
    }
  }
}
```

See [`examples/opencode.jsonc`](examples/opencode.jsonc) for a minimal
template. Full reference: [OpenCode providers docs](https://opencode.ai/docs/providers).

## Notes & troubleshooting

- **API key as env var**: if the config stores `{env:MY_KEY}`, export it in the
  shell that starts OpenCode: `export MY_KEY=sk-...`
- **Unloaded models**: servers like llama.cpp load a model on the first
  request; the first response may be slow. `--test` pre-warms them. Note some
  servers (e.g. Unsloth Studio) have a **"switch model by request"** setting —
  if it is off, requesting an unloaded model returns an error until you enable
  it or load the model manually. The tool detects this during `--test`.
- **Reasoning models**: if the server streams thinking in `reasoning_content`
  (common with GGUF reasoners), answer *yes* to the reasoning prompt so
  OpenCode displays it correctly.
- **Comments in config**: the tool preserves existing settings and merges into
  JSONC, but when it saves, the file is rewritten as plain JSON (it warns
  first if comments were present).
- **Wrong context limit?** The tool only guesses from server metadata; verify
  against your server's launch flags (e.g. `--ctx-size`).

## License

[MIT](LICENSE)

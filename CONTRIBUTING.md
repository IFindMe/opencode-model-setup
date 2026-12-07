# Contributing

Thanks for helping improve `opencode-model-setup`.

## Before opening a pull request

1. Open an issue for significant behavior changes so the approach can be discussed.
2. Keep the runtime dependency footprint at zero unless a dependency is essential.
3. Preserve existing OpenCode provider settings when updating configuration.
4. Add or update tests for every bug fix and user-visible behavior change.
5. Update the README and `CHANGELOG.md` when CLI behavior or compatibility changes.

## Local checks

Use Python 3.10 or newer:

```bash
python3 -m pip install -e '.[dev]'
python3 -m unittest discover -s tests -v
ruff check .
python3 -m build
```

## Pull request expectations

- Explain the problem and why the change is needed.
- Include reproduction steps for bug fixes.
- Document compatibility changes and any new CLI flags.
- Do not include real API keys, private server addresses, or personal configuration files.
- Keep changes focused; avoid unrelated formatting churn.

## Code principles

- Prefer the Python standard library for runtime functionality.
- Fail safely: never overwrite malformed configuration or silently discard unrelated settings.
- Treat unknown server metadata as unknown rather than guessing.
- Keep network timeouts bounded and error messages actionable.
- Avoid logging credentials or full authorization headers.

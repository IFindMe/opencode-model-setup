# Changelog

All notable changes to this project are documented here.

## [1.1.0] - 2026-12-07

### Added
- Automated unit tests and a Python-version CI matrix.
- Atomic config replacement, permission preservation, and unique timestamped backups.
- Environment-variable API-key input with `--api-key-env`.
- CLI overrides for context, output, tool calling, reasoning fields, and token-limit fields.
- Bounded API responses and configurable request timeouts.

### Changed
- Non-interactive mode now uses deterministic defaults and never prompts.
- Tool calling is disabled by default unless explicitly enabled.
- Config input is validated before merging; malformed structures fail without overwriting user config.
- Model IDs that normalize to the same config key receive stable unique suffixes.
- Completion smoke tests retry the alternate token-limit field only after an explicit parameter rejection.
- Requires Python 3.10 or newer.

### Fixed
- Correctly handles both standard `{ "data": [...] }` and top-level array model-list responses.
- Handles JSONC comments and trailing commas more reliably.
- Rejects malformed model metadata, unsupported URL schemes, embedded URL credentials, and ambiguous URL query/fragment components.
- Prevents prompt loops when stdin closes.
- Redacts inline API keys in dry-run output.

# Security policy

## Supported versions

Security fixes are applied to the latest release on the default branch. Upgrade to the
latest version before reporting an issue.

## Reporting a vulnerability

Please do not publish exploitable vulnerabilities in a public issue. Use GitHub's
**Private vulnerability reporting** feature for this repository when available. Include
an impact assessment, affected version, reproduction steps, and a suggested mitigation
if known.

Do not include live API keys, bearer tokens, private URLs containing credentials, or
unredacted configuration files in reports.

## Security design notes

- API keys can be read from environment variables and represented as OpenCode env
  references instead of being written into config files.
- Direct `--api-key` arguments may be visible in shell history or process listings;
  prefer `--api-key-env` or the hidden interactive prompt.
- Dry-run output redacts inline API keys.
- Config files are replaced atomically; newly created files use owner-only permissions.
- The tool sends bearer tokens only to the explicitly configured server URL.

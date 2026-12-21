#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
TMP="$(mktemp -d)"
trap 'rm -rf -- "$TMP"' EXIT

REAL_PYTHON3="$(command -v python3)"
export REAL_PYTHON3
mkdir -p "$TMP/fake-bin" "$TMP/home"
cat > "$TMP/fake-bin/python3" <<'WRAPPER'
#!/usr/bin/env bash
set -Eeuo pipefail
if [[ "${1:-}" == "-m" && "${2:-}" == "venv" ]]; then
    venv="$3"
    mkdir -p "$venv/bin"
    cat > "$venv/bin/python" <<'FAKEPY'
#!/usr/bin/env bash
set -Eeuo pipefail
if [[ "${1:-}" == "-m" && "${2:-}" == "pip" ]]; then
    for command_name in opencode-model-setup opencode-model-setup-add; do
        printf '#!/usr/bin/env bash\nexit 0\n' > "$(dirname "$0")/$command_name"
        chmod +x "$(dirname "$0")/$command_name"
    done
    exit 0
fi
exit 1
FAKEPY
    chmod +x "$venv/bin/python"
    exit 0
fi
exec "$REAL_PYTHON3" "$@"
WRAPPER
chmod +x "$TMP/fake-bin/python3"

export HOME="$TMP/home"
export XDG_DATA_HOME="$TMP/data"
export PATH="$TMP/fake-bin:$PATH"

# Local-checkout install must create only the expected links and paths.
bash "$ROOT/install.sh"
for command_name in opencode-model-setup opencode-model-setup-add; do
    link="$HOME/.local/bin/$command_name"
    target="$XDG_DATA_HOME/opencode-model-setup/venv/bin/$command_name"
    [[ -L "$link" ]]
    [[ "$(readlink "$link")" == "$target" ]]
    "$link"
done

# Uninstall removes only the links owned by this installation.
bash "$ROOT/install.sh" --uninstall
[[ ! -e "$XDG_DATA_HOME/opencode-model-setup" ]]
[[ ! -e "$HOME/.local/bin/opencode-model-setup" ]]
[[ ! -e "$HOME/.local/bin/opencode-model-setup-add" ]]

# An unrelated existing symlink must not be overwritten.
mkdir -p "$HOME/.local/bin"
ln -s /tmp/unrelated-command "$HOME/.local/bin/opencode-model-setup"
if bash "$ROOT/install.sh" >"$TMP/install.log" 2>&1; then
    echo "Installer unexpectedly replaced an unrelated symlink." >&2
    exit 1
fi
[[ "$(readlink "$HOME/.local/bin/opencode-model-setup")" == "/tmp/unrelated-command" ]]

echo "Installer lifecycle tests passed."

#!/usr/bin/env bash
#
# Install/update opencode-model-setup for the current user.
#
# Usage:
#   bash install.sh
#   OPENCODE_MODEL_SETUP_BRANCH=feature/provider-model-manager bash install.sh
#   bash install.sh --uninstall
#
set -Eeuo pipefail

readonly REPO_URL="https://github.com/IFindMe/opencode-model-setup.git"
readonly APP_NAME="opencode-model-setup"
readonly DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
readonly INSTALL_DIR="$DATA_HOME/$APP_NAME"
readonly VENV_DIR="$INSTALL_DIR/venv"
readonly BIN_DIR="$HOME/.local/bin"
readonly BRANCH_DEFAULT="main"

BRANCH="${OPENCODE_MODEL_SETUP_BRANCH:-$BRANCH_DEFAULT}"
BRANCH_EXPLICIT=0
[[ -n "${OPENCODE_MODEL_SETUP_BRANCH:-}" ]] && BRANCH_EXPLICIT=1
UNINSTALL=0

die() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

info() {
    printf '\n==> %s\n' "$*"
}

usage() {
    cat <<'EOF'
Install or update opencode-model-setup for the current user.

Usage:
  bash install.sh [--branch NAME]
  ./install.sh --uninstall
  OPENCODE_MODEL_SETUP_BRANCH=NAME bash install.sh

Options:
  --branch NAME   Install from a Git branch (default: main)
  --uninstall     Remove this installation and its command symlinks
  -h, --help      Show this help

The installer uses:
  Data:    ~/.local/share/opencode-model-setup
  Binaries: ~/.local/bin

No sudo or system Python modifications are required.
EOF
}

while (($#)); do
    case "$1" in
        --branch)
            (($# >= 2)) || die "--branch requires a branch name"
            BRANCH="$2"
            BRANCH_EXPLICIT=1
            shift 2
            ;;
        --uninstall)
            UNINSTALL=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            die "Unknown option: $1 (use --help)"
            ;;
    esac
done

COMMANDS=(opencode-model-setup opencode-model-setup-add)

if ((UNINSTALL)); then
    for command_name in "${COMMANDS[@]}"; do
        link="$BIN_DIR/$command_name"
        expected="$VENV_DIR/bin/$command_name"
        if [[ -L "$link" && "$(readlink "$link")" == "$expected" ]]; then
            rm -- "$link"
            printf 'Removed %s\n' "$link"
        fi
    done
    rm -rf -- "$INSTALL_DIR"
    printf 'Removed installation: %s\n' "$INSTALL_DIR"
    exit 0
fi

[[ -n "$BRANCH" ]] || die "Branch name cannot be empty"
command -v git >/dev/null 2>&1 || die "git is required"
command -v python3 >/dev/null 2>&1 || die "python3 is required"
command -v readlink >/dev/null 2>&1 || die "readlink is required"

python3 - <<'PY' || die "Python 3.10 or newer is required"
import sys
if sys.version_info < (3, 10):
    raise SystemExit(1)
PY

SCRIPT_DIR=""
if [[ "${BASH_SOURCE[0]}" != "/dev/stdin" && -f "${BASH_SOURCE[0]}" ]]; then
    SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
fi

if [[ -n "$SCRIPT_DIR" && "$BRANCH_EXPLICIT" -eq 0 && -f "$SCRIPT_DIR/pyproject.toml" && -d "$SCRIPT_DIR/opencode_model_setup" ]]; then
    SOURCE_DIR="$SCRIPT_DIR"
    info "Installing from local checkout: $SOURCE_DIR"
else
    SOURCE_DIR="$INSTALL_DIR/source"
    mkdir -p -- "$INSTALL_DIR"

    if [[ -d "$SOURCE_DIR/.git" ]]; then
        info "Updating source checkout (branch: $BRANCH)"
        git -C "$SOURCE_DIR" fetch --depth 1 origin "$BRANCH"
        git -C "$SOURCE_DIR" checkout -B "$BRANCH" FETCH_HEAD
        git -C "$SOURCE_DIR" reset --hard FETCH_HEAD
    else
        info "Downloading source (branch: $BRANCH)"
        rm -rf -- "$SOURCE_DIR"
        git clone --depth 1 --branch "$BRANCH" "$REPO_URL" "$SOURCE_DIR"
    fi
fi

[[ -f "$SOURCE_DIR/pyproject.toml" ]] || die "Invalid source directory: $SOURCE_DIR"
[[ -d "$SOURCE_DIR/opencode_model_setup" ]] || die "Package directory is missing"

mkdir -p -- "$INSTALL_DIR" "$BIN_DIR"

info "Creating isolated Python environment"
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    python3 -m venv "$VENV_DIR"
fi

info "Installing package"
"$VENV_DIR/bin/python" -m pip install --disable-pip-version-check --no-deps --force-reinstall "$SOURCE_DIR"

info "Creating command links"
for command_name in "${COMMANDS[@]}"; do
    target="$VENV_DIR/bin/$command_name"
    link="$BIN_DIR/$command_name"
    [[ -x "$target" ]] || die "Expected executable was not installed: $target"

    if [[ -e "$link" && ! -L "$link" ]]; then
        die "Refusing to overwrite existing file: $link"
    fi
    if [[ -L "$link" ]]; then
        current_target="$(readlink "$link")"
        [[ "$current_target" == "$target" ]] || die "Refusing to replace unrelated symlink: $link -> $current_target"
    fi
    ln -sfn -- "$target" "$link"
    printf '  %s -> %s\n' "$link" "$target"
done

printf '\nInstallation complete.\n'
printf 'Run: %s\n' "$BIN_DIR/opencode-model-setup"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
        printf '\nNote: %s is not currently in PATH. Add this to your shell profile:\n' "$BIN_DIR"
        printf '  export PATH="$HOME/.local/bin:$PATH"\n'
        ;;
esac

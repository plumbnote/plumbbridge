#!/bin/sh
# PlumbBridge installer for macOS / Linux / WSL / Git Bash.
#   curl -fsSL https://raw.githubusercontent.com/plumbnote/plumbbridge/main/install.sh | sh
#
# Env overrides:
#   PLUMBBRIDGE_REF     git ref to install (default: main)
#   PLUMBBRIDGE_SOURCE  pip-installable source (default: the GitHub repo at PLUMBBRIDGE_REF)
#   PLUMBBRIDGE_HOME    venv location when neither pipx nor uv is available (default: ~/.local/share/plumbbridge)
set -eu

REF="${PLUMBBRIDGE_REF:-main}"
if [ "$REF" = main ]; then
    printf '%s\n' "plumbbridge-install: note: installing the main branch (PlumbBridge has no release yet)"
fi
SRC="${PLUMBBRIDGE_SOURCE:-git+https://github.com/plumbnote/plumbbridge.git@$REF}"
BIN_DIR="$HOME/.local/bin"

say() { printf '%s\n' "plumbbridge-install: $*"; }
die() { say "error: $*" >&2; exit 1; }

PY=""
for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 &&
        "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
        PY="$cand"
        break
    fi
done
[ -n "$PY" ] || die "Python 3.9+ is required (https://www.python.org/downloads/)."
case "$SRC" in git+*) command -v git >/dev/null 2>&1 || die "git is required (https://git-scm.com/downloads)." ;; esac

if command -v pipx >/dev/null 2>&1; then
    say "installing with pipx from $SRC"
    pipx install --force --python "$PY" "$SRC"
elif command -v uv >/dev/null 2>&1; then
    say "installing with uv from $SRC"
    uv tool install --force --python "$PY" "$SRC"
else
    # Private venv sidesteps PEP 668 "externally-managed-environment" errors on modern distros.
    VENV="${PLUMBBRIDGE_HOME:-$HOME/.local/share/plumbbridge}/venv"
    say "installing into $VENV from $SRC"
    "$PY" -m venv "$VENV"
    if [ -x "$VENV/bin/python" ]; then VPY="$VENV/bin/python"; VBIN="$VENV/bin"; else VPY="$VENV/Scripts/python"; VBIN="$VENV/Scripts"; fi
    "$VPY" -m pip install --quiet --upgrade pip
    "$VPY" -m pip install --quiet --upgrade "$SRC"
    mkdir -p "$BIN_DIR"
    if [ -e "$VBIN/plumbbridge.exe" ]; then
        # Git Bash on Windows: symlinks are unreliable, use a tiny forwarding script.
        printf '#!/bin/sh\nexec "%s" "$@"\n' "$VBIN/plumbbridge.exe" > "$BIN_DIR/plumbbridge"
        chmod +x "$BIN_DIR/plumbbridge"
    else
        ln -sf "$VBIN/plumbbridge" "$BIN_DIR/plumbbridge"
    fi
fi

if command -v plumbbridge >/dev/null 2>&1; then
    say "installed: $(plumbbridge --version)"
elif [ -x "$BIN_DIR/plumbbridge" ]; then
    say "installed: $("$BIN_DIR/plumbbridge" --version)"
    say "add $BIN_DIR to your PATH, e.g.:  echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.profile"
else
    say "installed, but 'plumbbridge' is not on PATH yet. Run 'pipx ensurepath' or 'uv tool update-shell', then open a new shell."
fi
say "next: run 'plumbbridge demo' (no setup), then 'plumbbridge tools your-openapi.json'."

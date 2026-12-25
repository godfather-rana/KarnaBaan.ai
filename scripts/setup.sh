#!/bin/sh
# One-time setup: Python 3.11+ virtualenv, dependencies, LaTeX engine, config files.
set -eu
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3.13 python3.12 python3.11; do command -v "$c" >/dev/null 2>&1 && PY="$c" && break; done
fi
if [ -z "$PY" ] && command -v uv >/dev/null 2>&1; then PY="$(uv python find 3.11 2>/dev/null || true)"; fi
if [ -z "$PY" ] && python -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then PY=python; fi  # Windows
[ -n "$PY" ] || { echo "Python 3.11+ is required (or install uv: https://docs.astral.sh/uv/)." >&2; exit 1; }

[ -d .venv ] || "$PY" -m venv .venv
VPY=.venv/bin/python
[ -x "$VPY" ] || VPY=.venv/Scripts/python.exe  # Windows (Git Bash)
"$VPY" -m pip --version >/dev/null 2>&1 || "$VPY" -m ensurepip --upgrade >/dev/null  # uv makes virtualenvs without pip
"$VPY" -m pip install -q --upgrade pip
"$VPY" -m pip install -q -r requirements.txt
echo "Python env ready (.venv)"

if [ ! -x .tools/tectonic ]; then
  mkdir -p .tools
  echo "Installing tectonic (single-binary LaTeX engine) into .tools/ ..."
  SHIM=
  if [ -x .venv/Scripts/python.exe ] && ! command -v unzip >/dev/null 2>&1; then
    # Windows: the installer calls `unzip -qo FILE`, which Git Bash may lack; let Python do it.
    SHIM="$ROOT/.tools/shim"
    mkdir -p "$SHIM"
    printf '#!/bin/sh\nexec "%s" -m zipfile -e "$2" .\n' "$ROOT/.venv/Scripts/python.exe" > "$SHIM/unzip"
    chmod +x "$SHIM/unzip"
  fi
  (cd .tools && PATH="${SHIM:+$SHIM:}$PATH" && curl --proto '=https' --tlsv1.2 -fsSL https://drop-sh.fullyjustified.net | sh)
  [ -z "$SHIM" ] || rm -r "$SHIM"
fi
if V="$(.tools/tectonic --version 2>/dev/null)"; then
  echo "LaTeX engine: $V"
else
  echo "WARNING: .tools/tectonic does not run on this computer." >&2
  if [ -x .venv/Scripts/python.exe ]; then
    echo "Windows may block it because it is unsigned (Smart App Control). PDFs are built on GitHub instead;" >&2
    echo "that needs the GitHub CLI (https://cli.github.com) signed in with: gh auth login" >&2
  fi
fi

[ -f config/profile.yml ] || { cp config/profile.example.yml config/profile.yml; echo "Created config/profile.yml - fill it in."; }
[ -f .env ] || cp .env.example .env
chmod +x kb scripts/*.sh
echo "Done. Next: edit config/profile.yml and config/resume.yml, then ./kb check"

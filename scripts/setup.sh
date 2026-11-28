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
[ -n "$PY" ] || { echo "Python 3.11+ is required (or install uv: https://docs.astral.sh/uv/)." >&2; exit 1; }

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt
echo "Python env ready (.venv)"

if [ ! -x .tools/tectonic ]; then
  mkdir -p .tools
  echo "Installing tectonic (single-binary LaTeX engine) into .tools/ ..."
  (cd .tools && curl --proto '=https' --tlsv1.2 -fsSL https://drop-sh.fullyjustified.net | sh)
fi
echo "LaTeX engine: $(.tools/tectonic --version)"

[ -f config/profile.yml ] || { cp config/profile.example.yml config/profile.yml; echo "Created config/profile.yml - fill it in."; }
[ -f .env ] || cp .env.example .env
chmod +x kb scripts/*.sh
echo "Done. Next: edit config/profile.yml and config/resume.yml, then ./kb check"

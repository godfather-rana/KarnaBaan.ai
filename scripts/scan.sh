#!/bin/sh
# Optional wide scan: career-ops (https://github.com/santifer/career-ops) scans ~16k public
# Greenhouse/Lever/Ashby boards and writes data/scan-latest.json, which `./kb discover` imports.
# KarnaBaan works without it; its own boards list lives in config/companies.yml.
#   CAREER_OPS_DIR=/path/to/career-ops scripts/scan.sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
CAREER_OPS="${CAREER_OPS_DIR:-$ROOT/../career-ops}"
if [ ! -f "$CAREER_OPS/scan-ats-full.mjs" ]; then
  echo "career-ops not found at $CAREER_OPS (set CAREER_OPS_DIR). Skipping the wide scan." >&2
  exit 0
fi
export CAREER_OPS_ROOT="$ROOT"
export CAREER_OPS_PORTALS="$ROOT/config/portals.yml"
mkdir -p "$ROOT/data"
cd "$CAREER_OPS"
node scan-ats-full.mjs --ats greenhouse,lever,ashby --since 21 --limit 120 --json > "$ROOT/data/scan-latest.json"
echo "Wrote $ROOT/data/scan-latest.json. Next: ./kb discover --no-boards && ./kb filter"

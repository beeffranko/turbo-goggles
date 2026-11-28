#!/usr/bin/env bash
# ECU Workbench launcher: auto-update from GitHub, set up .venv, start http://localhost:8080, open the browser.
#   ECU_WORKBENCH_NO_UPDATE=1  skips the git pull
set -e
cd "$(dirname "$0")"
PORT="${WORKBENCH_PORT:-8080}"
URL="http://localhost:$PORT"

if curl -fs "$URL/api/status" >/dev/null 2>&1; then
  echo "ECU Workbench already running at $URL"
  (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || true
  exit 0
fi

# ---- auto-update (only when this folder is a git clone, and only fast-forward) ----
if [ "${ECU_WORKBENCH_NO_UPDATE:-}" != "1" ] && command -v git >/dev/null && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Checking for updates…"
  if git pull --ff-only --quiet; then echo "Up to date."; else echo "Update skipped (offline, or local changes) — starting the current version."; fi
fi

PY=$(command -v python3 || command -v python) || { echo "Python 3.10+ is required"; exit 1; }
[ -d .venv ] || { echo "Creating .venv…"; "$PY" -m venv .venv; }
VPY=.venv/bin/python; [ -x "$VPY" ] || VPY=.venv/Scripts/python.exe
REQ=workbench-ui/requirements.txt
SUM=$("$VPY" -c "import hashlib;print(hashlib.sha256(open('$REQ','rb').read()).hexdigest())")
if [ "$(cat .venv/.requirements.sha 2>/dev/null)" != "$SUM" ]; then
  echo "Installing dependencies…"
  "$VPY" -m pip install --disable-pip-version-check -q -U pip
  "$VPY" -m pip install --disable-pip-version-check -q -r "$REQ"
  echo "$SUM" > .venv/.requirements.sha
fi

[ "${ECU_WORKBENCH_NO_BROWSER:-}" = "1" ] || ( sleep 2; (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || echo "Open $URL in your browser" ) &
echo "ECU Workbench → $URL   (Ctrl+C to stop)"
exec "$VPY" workbench-ui/server.py

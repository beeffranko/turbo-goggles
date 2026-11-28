#!/usr/bin/env bash
# GM P59 Workbench launcher: create .venv, install deps, start http://localhost:8082, open the browser.
#   GM_P59_NO_UPDATE=1   skip the git pull     GM_P59_NO_BROWSER=1   don't open a browser
set -e
cd "$(dirname "$0")"
PORT="${WORKBENCH_PORT:-8082}"
URL="http://localhost:$PORT"

if curl -fs "$URL/api/status" >/dev/null 2>&1; then
  echo "GM P59 Workbench already running at $URL"
  [ "${GM_P59_NO_BROWSER:-}" = "1" ] || (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || true
  exit 0
fi

if [ "${GM_P59_NO_UPDATE:-}" != "1" ] && command -v git >/dev/null && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Checking for updates…"
  git pull --ff-only --quiet 2>/dev/null && echo "Up to date." || echo "Update skipped (offline or local changes)."
fi

PY=$(command -v python3 || command -v python) || { echo "Python 3.10+ is required"; exit 1; }
[ -d .venv ] || { echo "Creating .venv…"; "$PY" -m venv .venv; }
VPY=.venv/bin/python; [ -x "$VPY" ] || VPY=.venv/Scripts/python.exe
REQ=app/requirements.txt
SUM=$("$VPY" -c "import hashlib;print(hashlib.sha256(open('$REQ','rb').read()).hexdigest())")
if [ "$(cat .venv/.requirements.sha 2>/dev/null)" != "$SUM" ]; then
  echo "Installing fastapi, uvicorn, pyserial…"
  "$VPY" -m pip install --disable-pip-version-check -q -U pip
  "$VPY" -m pip install --disable-pip-version-check -q -r "$REQ"
  echo "$SUM" > .venv/.requirements.sha
fi
mkdir -p tools xdf-os-patches stock-bins backups

[ "${GM_P59_NO_BROWSER:-}" = "1" ] || ( sleep 2; (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || echo "Open $URL in your browser" ) &
echo "GM P59 Workbench → $URL   (Ctrl+C to stop)"
WORKBENCH_PORT="$PORT" exec "$VPY" app/server.py

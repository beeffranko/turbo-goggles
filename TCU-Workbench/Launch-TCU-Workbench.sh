#!/usr/bin/env bash
# TCU Workbench launcher (Linux / macOS): sets up .venv, starts http://localhost:8081, opens the browser.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${TCU_WORKBENCH_PORT:-8081}"
URL="http://localhost:${PORT}"

open_browser() {
  [ -n "${TCU_WORKBENCH_NO_BROWSER:-}" ] && return 0
  if command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1 &
  elif command -v open >/dev/null 2>&1; then open "$URL"
  else echo "Open $URL in your browser."; fi
}

if curl -fs "$URL/api/status" >/dev/null 2>&1; then
  echo "TCU Workbench already running at $URL"; open_browser; exit 0
fi

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then PY="$c"; break; fi
done
[ -z "$PY" ] && { echo "Python 3.9+ is required (https://www.python.org/downloads/)"; exit 1; }

if [ ! -x .venv/bin/python ]; then
  echo "Creating .venv ..."
  "$PY" -m venv .venv || { echo "venv failed. On Debian/Ubuntu: sudo apt install python3-venv"; exit 1; }
fi
STAMP=.venv/.requirements.sha
SUM="$(.venv/bin/python -c 'import hashlib;print(hashlib.sha256(open("requirements.txt","rb").read()).hexdigest())')"
if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$SUM" ]; then
  echo "Installing dependencies ..."
  .venv/bin/python -m pip install --disable-pip-version-check -q -U pip
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
  echo "$SUM" > "$STAMP"
fi

echo "Starting TCU Workbench on $URL  (Ctrl+C to stop)"
.venv/bin/python -m app.main &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' INT TERM EXIT
for _ in $(seq 1 60); do
  curl -fs "$URL/api/status" >/dev/null 2>&1 && break
  kill -0 $SERVER 2>/dev/null || { echo "Server exited during startup"; exit 1; }
  sleep 0.5
done
open_browser
wait $SERVER

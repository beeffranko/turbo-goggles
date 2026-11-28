#!/usr/bin/env bash
# One-click launcher: installs deps if missing, starts the dashboard, opens the browser.
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python) || { echo "Python 3 not found"; exit 1; }
"$PY" -c "import fastapi, uvicorn, serial, multipart" 2>/dev/null || \
  "$PY" -m pip install -q -r requirements.txt || "$PY" -m pip install -q --user -r requirements.txt
PORT="${WORKBENCH_PORT:-8080}"
( sleep 1.5; command -v xdg-open >/dev/null && xdg-open "http://localhost:$PORT" >/dev/null 2>&1 || \
  { command -v open >/dev/null && open "http://localhost:$PORT"; } ) &
exec "$PY" server.py

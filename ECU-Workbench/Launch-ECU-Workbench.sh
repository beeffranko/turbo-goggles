#!/usr/bin/env bash
# One-click launcher — creates a venv, installs deps, starts the dashboard, opens the browser.
set -e
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python) || { echo "Python 3 is required"; read -r; exit 1; }
VENV=".venv"
if [ ! -d "$VENV" ]; then echo "Creating virtual environment…"; "$PY" -m venv "$VENV" || "$PY" -m venv --without-pip "$VENV"; fi
# shellcheck disable=SC1091
source "$VENV/bin/activate" 2>/dev/null || source "$VENV/Scripts/activate"
python -m pip install --upgrade pip -q 2>/dev/null || true
python -c "import fastapi,uvicorn,serial,multipart" 2>/dev/null || \
  python -m pip install -q -r workbench-ui/requirements.txt
PORT="${WORKBENCH_PORT:-8080}"
( sleep 2
  (command -v xdg-open >/dev/null && xdg-open "http://localhost:$PORT") 2>/dev/null || \
  (command -v open >/dev/null && open "http://localhost:$PORT") 2>/dev/null || \
  echo "Open http://localhost:$PORT in your browser" ) &
echo "ECU Workbench → http://localhost:$PORT   (Ctrl+C to stop)"
exec python workbench-ui/server.py

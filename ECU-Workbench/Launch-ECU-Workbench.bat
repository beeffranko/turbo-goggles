@echo off
REM One-click launcher — creates a venv, installs deps, starts the dashboard, opens the browser.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  %PY% -m venv .venv
)
set VPY=.venv\Scripts\python.exe
"%VPY%" -c "import fastapi,uvicorn,serial,multipart" 2>nul || "%VPY%" -m pip install -q -r workbench-ui\requirements.txt
if "%WORKBENCH_PORT%"=="" set WORKBENCH_PORT=8080
start "" http://localhost:%WORKBENCH_PORT%
echo ECU Workbench -^> http://localhost:%WORKBENCH_PORT%   (close this window to stop)
"%VPY%" workbench-ui\server.py
pause

@echo off
REM One-click launcher: installs deps if missing, starts the dashboard, opens the browser.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% -c "import fastapi, uvicorn, serial, multipart" 2>nul || %PY% -m pip install -q -r requirements.txt
if "%WORKBENCH_PORT%"=="" set WORKBENCH_PORT=8080
start "" http://localhost:%WORKBENCH_PORT%
%PY% server.py
pause

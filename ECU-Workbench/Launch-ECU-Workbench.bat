@echo off
rem ECU Workbench launcher (Windows, CRLF): auto-update from GitHub, set up .venv, start http://localhost:8080, open the browser.
rem   set ECU_WORKBENCH_NO_UPDATE=1  to skip the git pull
setlocal
cd /d "%~dp0"
if "%WORKBENCH_PORT%"=="" set WORKBENCH_PORT=8080
set URL=http://localhost:%WORKBENCH_PORT%

curl -fs %URL%/api/status >nul 2>&1 && (echo ECU Workbench already running at %URL% & start "" %URL% & exit /b 0)

rem ---- auto-update (git clone only, fast-forward only). The whole update + relaunch sits in ONE block, which
rem      cmd parses before running, then control jumps to a fresh copy of this file, because a pull may rewrite it.
if not "%ECU_WORKBENCH_NO_UPDATE%"=="1" if not "%ECU_WORKBENCH_UPDATED%"=="1" (
  where git >nul 2>&1 && git rev-parse --is-inside-work-tree >nul 2>&1 && (
    echo Checking for updates ...
    git pull --ff-only --quiet || echo Update skipped ^(offline, or local changes^) - starting the current version.
  )
  set ECU_WORKBENCH_UPDATED=1
  "%~f0" %*
)

set PY=
where py >nul 2>&1 && set PY=py -3
if "%PY%"=="" where python >nul 2>&1 && set PY=python
if "%PY%"=="" (echo Python 3.10+ is required: https://www.python.org/downloads/ & pause & exit /b 1)

if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv ...
  %PY% -m venv .venv || (echo venv creation failed & pause & exit /b 1)
)
set REQ=workbench-ui\requirements.txt
set STAMP=.venv\.requirements.sha
for /f "usebackq" %%H in (`.venv\Scripts\python.exe -c "import hashlib;print(hashlib.sha256(open(r'%REQ%','rb').read()).hexdigest())"`) do set SUM=%%H
set OLD=
if exist "%STAMP%" set /p OLD=<"%STAMP%"
if not "%OLD%"=="%SUM%" (
  echo Installing dependencies ...
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -U pip
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r %REQ% || (echo pip install failed & pause & exit /b 1)
  >"%STAMP%" echo %SUM%
)

echo Starting ECU Workbench on %URL%  (close this window to stop)
start "" /min powershell -NoProfile -Command "Start-Sleep -Seconds 3; Start-Process '%URL%'"
.venv\Scripts\python.exe workbench-ui\server.py
pause

@echo off
rem GM P59 Workbench launcher (Windows): create .venv, install deps, start http://localhost:8082, open the browser.
rem   set GM_P59_NO_UPDATE=1  to skip the git pull
setlocal
cd /d "%~dp0"
if "%WORKBENCH_PORT%"=="" set WORKBENCH_PORT=8082
set URL=http://localhost:%WORKBENCH_PORT%

curl -fs %URL%/api/status >nul 2>&1 && (echo GM P59 Workbench already running at %URL% & start "" %URL% & exit /b 0)

if not "%GM_P59_NO_UPDATE%"=="1" (
  where git >nul 2>&1 && git rev-parse --is-inside-work-tree >nul 2>&1 && (
    echo Checking for updates ...
    git pull --ff-only --quiet && echo Up to date. || echo Update skipped ^(offline or local changes^).
  )
)

set PY=
where py >nul 2>&1 && set PY=py -3
if "%PY%"=="" where python >nul 2>&1 && set PY=python
if "%PY%"=="" (echo Python 3.10+ is required: https://www.python.org/downloads/ & pause & exit /b 1)

if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv ...
  %PY% -m venv .venv || (echo venv creation failed & pause & exit /b 1)
)
set REQ=app\requirements.txt
set STAMP=.venv\.requirements.sha
for /f "usebackq" %%H in (`.venv\Scripts\python.exe -c "import hashlib;print(hashlib.sha256(open(r'%REQ%','rb').read()).hexdigest())"`) do set SUM=%%H
set OLD=
if exist "%STAMP%" set /p OLD=<"%STAMP%"
if not "%OLD%"=="%SUM%" (
  echo Installing fastapi, uvicorn, pyserial ...
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -U pip
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r %REQ% || (echo pip install failed & pause & exit /b 1)
  >"%STAMP%" echo %SUM%
)
for %%D in (tools xdf-os-patches stock-bins backups) do if not exist "%%D" mkdir "%%D"

echo Starting GM P59 Workbench on %URL%  (close this window to stop)
start "" /min powershell -NoProfile -Command "Start-Sleep -Seconds 3; Start-Process '%URL%'"
.venv\Scripts\python.exe app\server.py
pause

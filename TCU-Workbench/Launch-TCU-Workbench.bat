@echo off
rem TCU Workbench launcher (Windows): sets up .venv, starts http://localhost:8081, opens the browser.
setlocal
cd /d "%~dp0"
if "%TCU_WORKBENCH_PORT%"=="" set TCU_WORKBENCH_PORT=8081
set URL=http://localhost:%TCU_WORKBENCH_PORT%

curl -fs %URL%/api/status >nul 2>&1 && (echo TCU Workbench already running at %URL% & start "" %URL% & exit /b 0)

set PY=
where py >nul 2>&1 && set PY=py -3
if "%PY%"=="" where python >nul 2>&1 && set PY=python
if "%PY%"=="" (echo Python 3.9+ is required: https://www.python.org/downloads/ & pause & exit /b 1)

if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv ...
  %PY% -m venv .venv || (echo venv creation failed & pause & exit /b 1)
)
set STAMP=.venv\.requirements.sha
for /f "usebackq" %%H in (`.venv\Scripts\python.exe -c "import hashlib;print(hashlib.sha256(open('requirements.txt','rb').read()).hexdigest())"`) do set SUM=%%H
set OLD=
if exist "%STAMP%" set /p OLD=<"%STAMP%"
if not "%OLD%"=="%SUM%" (
  echo Installing dependencies ...
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -U pip
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements.txt || (echo pip install failed & pause & exit /b 1)
  >"%STAMP%" echo %SUM%
)

echo Starting TCU Workbench on %URL%  (close this window to stop)
start "" /min powershell -NoProfile -Command "Start-Sleep -Seconds 3; Start-Process '%URL%'"
.venv\Scripts\python.exe -m app.main
pause

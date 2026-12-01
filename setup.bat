@echo off
rem One-time setup for Windows: creates a virtual environment, installs the
rem dependencies and runs the setup wizard (bot token, permissions, invite link).
setlocal
cd /d "%~dp0"

set "PY=python"
where py >nul 2>nul
if %errorlevel%==0 set "PY=py -3"

%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo Python 3.10 or newer is required.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist .venv\Scripts\python.exe (
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)

.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo.
  echo Note: ffmpeg is not installed. That's fine - the bot downloads its own copy
  echo the first time it starts ^(about 165 MB^), so it can shrink big videos.
  echo.
)

.venv\Scripts\python.exe -m dlbot setup
pause
exit /b 0

:fail
echo.
echo Setup failed - see the messages above.
pause
exit /b 1

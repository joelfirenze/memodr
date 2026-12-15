@echo off
rem Double-click this file to start Memodr on Windows. Leave the window open while you use it.
title Memodr
cd /d "%~dp0"
set "PYTHONPATH=%CD%"
set "PYTHONIOENCODING=utf-8"
echo.
echo   Starting Memodr...

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=python"

if not defined PY (
  echo.
  echo   Memodr needs Python, which isn't on this computer yet. It's free:
  echo   download it from python.org ^(opening now^) and install it.
  echo   When the installer starts, tick "Add python.exe to PATH".
  echo.
  echo   When that's done, double-click Start Memodr again.
  echo.
  start "" "https://www.python.org/downloads/"
  pause
  exit /b 1
)

%PY% -m memodr serve --open
pause

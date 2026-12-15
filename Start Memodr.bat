@echo off
rem Double-click this file to start Memodr on Windows. Leave the window open while you use it.
title Memodr
cd /d "%~dp0"
set "PYTHONPATH=%CD%"
set "PYTHONIOENCODING=utf-8"
echo.
echo   Starting Memodr...

rem Opened from inside the ZIP (Windows copies just this file somewhere temporary), or files are missing
if not exist "memodr\__init__.py" (
  echo.
  echo   Memodr's files aren't all here. This usually means it was opened from inside the ZIP.
  echo   Right-click the ZIP you downloaded, choose "Extract All", open the folder that appears,
  echo   and double-click Start Memodr in there.
  echo.
  pause
  exit /b 1
)

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=python"

if not defined PY (
  echo.
  echo   Memodr needs Python 3.9 or newer, which isn't on this computer yet. It's free:
  echo.
  echo    1. On the page that's opening, click the yellow Download Python button.
  echo    2. Open what it downloads. On its first screen, tick "Add python.exe to PATH",
  echo       then click Install Now.
  echo    3. Double-click Start Memodr again.
  echo.
  start "" "https://www.python.org/downloads/"
  pause
  exit /b 1
)

%PY% -m memodr serve --open
echo.
echo   Memodr has stopped. Double-click Start Memodr to start it again.
pause

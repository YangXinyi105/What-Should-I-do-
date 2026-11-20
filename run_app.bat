@echo off
setlocal
cd /d "%~dp0"
title FreeHour
set "PIP_NO_CACHE_DIR=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PY="
set "EXIT_CODE=0"
set "MODULES=flask, numpy, sklearn"
if /i "%~1"=="test" set "MODULES=flask, numpy, sklearn, pytest"

rem Prefer this folder's environment, then a suitable installed Python.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys; assert sys.version_info >= (3, 10); import %MODULES%" >nul 2>&1 && set "PY=.venv\Scripts\python.exe"
)
if not defined PY python -c "import sys; assert sys.version_info >= (3, 10); import %MODULES%" >nul 2>&1 && set "PY=python"
if not defined PY py -3 -c "import sys; assert sys.version_info >= (3, 10); import %MODULES%" >nul 2>&1 && set "PY=py -3"
if defined PY goto :ready
call :setup
if errorlevel 1 goto :fail

:ready
if /i "%~1"=="test" goto :test
echo.
echo FreeHour: http://127.0.0.1:5000
echo Use the demo button on the sign-in page, or create an account.
echo Close this window to stop the app.
echo.
if not defined FREEHOUR_NO_BROWSER start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 4; Start-Process 'http://127.0.0.1:5000'"
%PY% run.py %*
set "EXIT_CODE=%ERRORLEVEL%"
goto :end

:test
%PY% -m freehour.catalogue
if errorlevel 1 goto :failed_command
%PY% -m pytest -q -p no:cacheprovider
set "EXIT_CODE=%ERRORLEVEL%"
goto :end

:failed_command
set "EXIT_CODE=%ERRORLEVEL%"
goto :end

:setup
set "BASE="
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "BASE=python"
if not defined BASE py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "BASE=py -3"
if not defined BASE (
    echo Install Python 3.10 or newer from https://www.python.org/downloads/
    echo Select Add python.exe to PATH during installation.
    exit /b 1
)
echo Creating a local .venv and installing requirements.txt. Internet is needed once.
%BASE% -m venv .venv || exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt || exit /b 1
set "PY=.venv\Scripts\python.exe"
exit /b 0

:fail
set "EXIT_CODE=1"
echo Startup failed. Read the error above.

:end
echo.
if not defined FREEHOUR_NO_PAUSE pause
endlocal & exit /b %EXIT_CODE%

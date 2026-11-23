@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PIP_NO_CACHE_DIR=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "APP_PY=.venv\Scripts\python.exe"
set "EXIT_CODE=1"

if not exist "%APP_PY%" (
    call :create_env
    if errorlevel 1 goto :end
)
"%APP_PY%" -c "import sys; sys.exit(sys.version_info < (3, 10))" || goto :end

rem Compare the installed manifest so an unchanged working copy starts offline.
fc /b requirements.txt ".venv\freehour-requirements.txt" >nul 2>&1
if errorlevel 1 goto :install
rem Imports alone do not detect when installed packages have drifted from their pins.
"%APP_PY%" -m pip install --disable-pip-version-check --no-index -r requirements.txt >nul 2>&1
if not errorlevel 1 goto :run

:install
"%APP_PY%" -m pip install -r requirements.txt || goto :end
"%APP_PY%" -m pip check || goto :end
copy /y requirements.txt ".venv\freehour-requirements.txt" >nul || goto :end

:run
if /i "%~1"=="test" goto :test
if defined FREEHOUR_NO_BROWSER (
    "%APP_PY%" run.py %*
) else (
    "%APP_PY%" run.py --open-browser %*
)
set "EXIT_CODE=%ERRORLEVEL%"
goto :end

:test
"%APP_PY%" -m freehour.catalogue || goto :end
"%APP_PY%" -m pytest -q -p no:cacheprovider
set "EXIT_CODE=%ERRORLEVEL%"
goto :end

:create_env
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 (
    python -m venv .venv
    exit /b
)
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv .venv
    exit /b
)
echo Install Python 3.10 or newer and enable python.exe or the py launcher.
exit /b 1

:end
if not "%EXIT_CODE%"=="0" echo Command failed. See the message above.
if not defined FREEHOUR_NO_PAUSE pause
endlocal & exit /b %EXIT_CODE%

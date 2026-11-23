@echo off
setlocal
echo This deletes every FreeHour account and rating in this copy.
choice /c YN /n /m "Reset this database? [Y/N] "
if not "%ERRORLEVEL%"=="1" exit /b 0
call "%~dp0run_app.bat" --reset
exit /b %ERRORLEVEL%

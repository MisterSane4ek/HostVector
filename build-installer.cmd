@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Build-Installer.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo Build failed with exit code %RC%.
if "%RC%"=="0" echo Build completed successfully.
pause
exit /b %RC%

@echo off
setlocal
if /i "%~1"=="--web" goto web
set "desktop=%~dp0Cizhou.exe"
if not exist "%desktop%" set "desktop=%~dp0build\desktop\Cizhou.exe"
if not exist "%desktop%" goto web
set "CIZHOU_PROJECT_DIR=%~dp0."
start "" "%desktop%"
exit /b %ERRORLEVEL%

:web
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-windows.ps1"
set "exit_code=%ERRORLEVEL%"
if not "%exit_code%"=="0" pause
exit /b %exit_code%

@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Collect-GCC-RGB-Engine.ps1"
echo.
pause

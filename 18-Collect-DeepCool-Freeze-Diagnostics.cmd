@echo off
setlocal
cd /d "%~dp0"
echo Run this while the DeepCool LCD is frozen, before restarting its services.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Collect-Diagnostics.ps1"
echo.
pause

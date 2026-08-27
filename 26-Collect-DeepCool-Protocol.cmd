@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Collect-DeepCool-Protocol.ps1"
echo.
pause

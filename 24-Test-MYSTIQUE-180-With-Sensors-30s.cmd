@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Test-Mystique-Direct.ps1" -KeepHelperService -Rotation 180
echo.
pause

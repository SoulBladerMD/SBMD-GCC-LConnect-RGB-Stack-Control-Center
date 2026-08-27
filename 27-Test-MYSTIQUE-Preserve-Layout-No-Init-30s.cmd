@echo off
setlocal
cd /d "%~dp0"
echo Before continuing, select CPU FanSpeed + Pump Speed in DeepCool and confirm Apply.
echo Leave Motherboard RGB Sync enabled, then press Enter here.
pause
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Test-Mystique-Direct.ps1" -KeepHelperService -SkipInit -Rotation preserve
echo.
pause

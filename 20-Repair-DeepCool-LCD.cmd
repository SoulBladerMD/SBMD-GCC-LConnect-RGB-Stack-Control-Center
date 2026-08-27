@echo off
setlocal
cd /d "%~dp0"
title SBMD DeepCool MYSTIQUE LCD Repair
echo This will request administrator rights, restart only the MYSTIQUE USB device,
echo restart the two DeepCool services, and relaunch the DeepCool application.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Repair-DeepCool-LCD.ps1"
echo.
echo Repair log: %LOCALAPPDATA%\SBMD-GCC-LConnect-Bridge\deepcool-repair.log
pause

@echo off
setlocal
cd /d "%~dp0"
title SBMD DeepCool MYSTIQUE USB Re-enumeration TEST
echo This is the stronger, targeted recovery test.
echo It removes and redetects only USB\VID_3633^&PID_0009 (MYSTIQUE).
echo It does not restart the USB hub, L-Connect, GCC, iCUE, PWM or the pump.
echo Run it only once after 20-Repair-DeepCool-LCD.cmd reports new WinUSB errors.
echo.
choice /C YN /N /M "Continue with targeted MYSTIQUE remove/rescan? [Y/N] "
if errorlevel 2 exit /b 0
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Repair-DeepCool-LCD.ps1" -Reenumerate
echo.
echo Repair log: %LOCALAPPDATA%\SBMD-GCC-LConnect-Bridge\deepcool-repair.log
pause

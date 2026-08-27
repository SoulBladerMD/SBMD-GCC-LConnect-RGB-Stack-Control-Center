@echo off
setlocal
cd /d "%~dp0"
echo Before continuing, select CPU FanSpeed + Pump Speed in DeepCool and confirm Apply.
echo Leave Motherboard RGB Sync enabled, then press Enter here.
echo.
echo This test changes only the two numbers shown on the LCD. It does NOT change
echo the physical fan speed, pump speed, PWM curve, RGB setting or firmware.
pause
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Test-Mystique-Direct.ps1" -KeepHelperService -SkipInit -Rotation preserve -Pattern fan-pump-map
echo.
echo Please report which screen label followed field A and which followed field B.
pause

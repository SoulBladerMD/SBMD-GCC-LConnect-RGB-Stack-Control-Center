@echo off
setlocal
cd /d "%~dp0"
echo In DeepCool choose the Main Display and Auxiliary Display layouts you want,
echo leave Motherboard RGB Sync enabled, and confirm Apply before continuing.
echo.
echo During the 60-second test you may observe System Monitor, Voltage Mode or
echo Core Data. The script preserves the selected layout and changes only data.
pause
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Test-Mystique-Direct.ps1" -Seconds 60 -KeepHelperService -SkipInit -Rotation preserve -Pattern live-sensors
echo.
echo Please send the full output, especially every sensor_age value.
pause

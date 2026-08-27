@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
title SBMD Test Pulse as native Breathing - ALL GROUPS
echo Applies native L-Connect Breathing in red at 75%% speed to all three groups.
echo It sends one lighting command; the animation then runs inside L-Connect.
echo LCD and PWM are not changed.
echo.
pause
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --test-effect pulse --test-color FF0000 --test-speed 6
) else (
  python -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --test-effect pulse --test-color FF0000 --test-speed 6
)
echo.
pause

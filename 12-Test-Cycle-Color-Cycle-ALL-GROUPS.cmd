@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
title SBMD Test GCC Cycle as Color Cycle - ALL GROUPS
echo Restores the v0.2.7 Color Cycle look once on all three L-Wireless groups.
echo Only fan lighting is targeted; LCD and PWM are not changed.
echo.
pause
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --test-cycle color_cycle
) else (
  python -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --test-cycle color_cycle
)
echo.
pause

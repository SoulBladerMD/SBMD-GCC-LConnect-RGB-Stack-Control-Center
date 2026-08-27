@echo off
setlocal
cd /d "%~dp0"
title SBMD Parallel Entire first-group diagnostic v0.7.0 beta 1

echo This test stops only the SBMD bridge, not L-Connect or fan/PWM control.
echo The first configured L-Wireless group should become BLUE for 10 seconds.
echo This uses the officially captured Entire payload: FanNum=0, LedNum=0, four blue slots.
echo All groups are then restored through the known-good Merge route.
echo.
pause

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Stop-Bridge.ps1"
set "PYTHONPATH=%CD%\src"
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --diagnose-parallel-first-group --verbose
) else (
  python -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --diagnose-parallel-first-group --verbose
)

echo.
echo Please report whether ONLY the first group became blue during the 10-second window.
pause

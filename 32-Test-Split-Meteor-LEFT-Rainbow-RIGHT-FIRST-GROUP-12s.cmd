@echo off
setlocal
cd /d "%~dp0"
title SBMD Split-zone first-group diagnostic v0.7.0 beta 1

echo This test stops only the SBMD bridge, not L-Connect or fan/PWM control.
echo On the first configured L-Wireless group:
echo   INNER should run BLUE METEOR to the LEFT.
echo   OUTER should run RAINBOW to the RIGHT.
echo The test lasts 12 seconds, then restores all groups through Merge.
echo.
pause

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Stop-Bridge.ps1"
set "PYTHONPATH=%CD%\src"
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --diagnose-split-first-group --verbose
) else (
  python -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --diagnose-split-first-group --verbose
)

echo.
echo Please report whether INNER and OUTER showed the two independent effects and directions.
pause

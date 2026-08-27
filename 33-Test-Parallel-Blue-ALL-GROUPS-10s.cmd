@echo off
setlocal
cd /d "%~dp0"
title SBMD Parallel all-group diagnostic v0.7.0 beta 1

echo This test stops only the SBMD bridge, not L-Connect or fan/PWM control.
echo EVERY configured L-Wireless group should become BLUE for 10 seconds.
echo Each MAC receives the officially captured Entire payload independently.
echo All groups are then restored through the known-good Merge route.
echo.
pause

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Stop-Bridge.ps1"
set "PYTHONPATH=%CD%\src"
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --diagnose-parallel-all-groups --verbose
) else (
  python -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --diagnose-parallel-all-groups --verbose
)

echo.
echo Please report whether the single fan AND both triple LCD groups became blue.
pause

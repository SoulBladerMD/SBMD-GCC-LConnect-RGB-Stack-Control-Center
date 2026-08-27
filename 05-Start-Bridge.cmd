@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
title SBMD GCC to L-Connect Bridge v0.7.0 beta 1
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m gcc_lconnect_bridge.bridge --config "%CD%\config.json"
) else (
  python -m gcc_lconnect_bridge.bridge --config "%CD%\config.json"
)
echo.
pause

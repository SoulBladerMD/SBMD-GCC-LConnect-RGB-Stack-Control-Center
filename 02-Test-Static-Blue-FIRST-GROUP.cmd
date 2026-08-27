@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --test-static 0000FF --first-group --verbose
) else (
  python -m gcc_lconnect_bridge.bridge --config "%CD%\config.json" --test-static 0000FF --first-group --verbose
)
echo.
pause

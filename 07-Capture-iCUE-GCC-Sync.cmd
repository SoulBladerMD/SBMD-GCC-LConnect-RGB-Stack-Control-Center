@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
py -3 "%CD%\Probe-IcueGccSync.py" --fps 20 --duration 75
if errorlevel 1 (
  echo.
  echo Probe failed. Run 06-Install-iCUE-Probe.cmd and verify iCUE SDK access.
)
echo.
pause

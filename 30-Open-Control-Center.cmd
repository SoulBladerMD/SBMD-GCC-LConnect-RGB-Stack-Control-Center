@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
where pyw >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  start "" pyw -3 -m gcc_lconnect_bridge.ui --root "%CD%"
) else (
  where pythonw >nul 2>nul
  if %ERRORLEVEL% EQU 0 (
    start "" pythonw -m gcc_lconnect_bridge.ui --root "%CD%"
  ) else (
    py -3 -m gcc_lconnect_bridge.ui --root "%CD%"
  )
)

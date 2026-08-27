@echo off
setlocal
cd /d "%~dp0"
echo Installing the official Corsair iCUE SDK Python wrapper...
py -3 -m pip install --user --upgrade -r "%CD%\requirements.txt"
if errorlevel 1 (
  echo.
  echo Installation failed. Verify that Python 3.10 or newer is installed.
  pause
  exit /b 1
)
echo.
echo Dependency installed. The normal bridge remains standard-library only.
pause

@echo off
setlocal
cd /d "%~dp0"
title SBMD RGB Startup Orchestrator v0.7.0 beta 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CD%\Start-RGB-Stack.ps1" -SkipInitialDelay
echo.
pause

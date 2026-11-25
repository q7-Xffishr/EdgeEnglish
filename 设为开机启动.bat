@echo off
rem Add EdgeEnglish to Windows startup (logic lives in tools\make_startup.ps1)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\make_startup.ps1" -Action add
echo.
pause
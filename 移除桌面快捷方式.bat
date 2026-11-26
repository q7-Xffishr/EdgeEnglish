@echo off
rem Remove the desktop widget shortcut from the Desktop
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\make_desktop_shortcut.ps1" -Action remove
echo.
pause
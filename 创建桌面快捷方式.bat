@echo off
rem Put the desktop widget shortcut on the Desktop (logic in tools\make_desktop_shortcut.ps1)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\make_desktop_shortcut.ps1" -Action add
echo.
pause
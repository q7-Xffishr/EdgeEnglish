@echo off
rem EdgeEnglish local service launcher (ASCII only - logic lives in tools\start_server.ps1)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\start_server.ps1"
echo.
pause
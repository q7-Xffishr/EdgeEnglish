@echo off
rem Stop EdgeEnglish local service (ASCII only - logic lives in tools\stop_server.ps1)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\stop_server.ps1"
echo.
pause
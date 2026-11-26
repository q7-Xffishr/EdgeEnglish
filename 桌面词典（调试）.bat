@echo off
rem EdgeEnglish desktop widget - debug launcher (keeps console for error messages)
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
python desktop\main.py
echo.
pause

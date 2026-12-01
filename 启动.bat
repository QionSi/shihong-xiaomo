@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" -c "import PySide6" >nul 2>nul
if errorlevel 1 goto nodeps

"%PY%" main.py %*
if errorlevel 1 pause
exit /b 0

:nodeps
echo.
echo [ERROR] PySide6 is not installed in this environment.
echo.
echo Please run these commands in this folder first:
echo     python -m venv .venv
echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
pause
exit /b 1

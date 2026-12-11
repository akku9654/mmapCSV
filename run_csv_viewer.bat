@echo off
title mmapCSV Launcher
cd /d "%~dp0"

:: 1. Check Python installation
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in your system PATH.
    echo Please install Python and try again.
    pause
    exit /b 1
)

:: 2. Check if port 5000 is already active
netstat -ano | findstr LISTENING | findstr /R ":5000\>" >nul 2>&1
if %errorlevel% equ 0 (
    start http://127.0.0.1:5000
    exit /b 0
)

:: 3. Start Python server silently in the background
start "" /B pythonw app.py

:: 4. Small delay to let the Flask server spin up
timeout /t 1 >nul

:: 5. Launch browser
start http://127.0.0.1:5000
exit /b 0

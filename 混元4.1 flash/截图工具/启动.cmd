@echo off
cd /d "%~dp0"
title Screenshot Tool

where python >nul 2>nul
if errorlevel 1 (
    echo Python not found. Please install Python and add it to PATH.
    pause
    exit /b 1
)

python main.py %*
if errorlevel 1 (
    echo.
    echo Start failed. Run: pip install -r requirements.txt
    pause
)

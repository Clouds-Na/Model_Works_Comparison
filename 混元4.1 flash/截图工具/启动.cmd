@echo off
cd /d "%~dp0"
title Screenshot Tool

where pythonw >nul 2>nul
if errorlevel 1 (
    echo pythonw not found. Please install Python and add it to PATH.
    pause
    exit /b 1
)

start "" "pythonw.exe" "main.py" %*

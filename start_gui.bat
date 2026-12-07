@echo off
setlocal
title ScanAccountTool
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m obpy gui
) else (
    python -m obpy gui
)
if errorlevel 1 (
    echo.
    echo ScanAccountTool failed to start.
    echo Please install dependencies:
    echo   python -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
)
endlocal

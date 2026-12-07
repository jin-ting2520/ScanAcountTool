@echo off
setlocal
title Build ScanAccountTool EXE
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 goto :fail
)
echo Installing build dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :fail
echo Building dist\ScanAccountTool.exe ...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean ScanAccountTool.spec
if errorlevel 1 goto :fail
echo.
echo Build OK: dist\ScanAccountTool.exe
pause
exit /b 0
:fail
echo.
echo Build failed. Check the messages above.
pause
exit /b 1

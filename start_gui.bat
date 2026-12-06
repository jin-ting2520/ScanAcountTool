@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m obpy gui
) else (
    python -m obpy gui
)
if errorlevel 1 (
    echo.
    echo 启动失败：请先执行  python -m venv .venv  和  pip install -r requirements.txt
    pause
)
endlocal

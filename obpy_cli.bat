@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m obpy %*
) else (
    python -m obpy %*
)
endlocal

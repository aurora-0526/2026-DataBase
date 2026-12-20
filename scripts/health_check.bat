@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Create it and run: pip install -r requirements.txt
  exit /b 1
)
".venv\Scripts\python.exe" "scripts\health_check.py" %*
exit /b %errorlevel%

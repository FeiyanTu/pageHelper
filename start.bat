@echo off
title PageHelper (port 8020)
cd /d %~dp0backend

if not exist .env (
    copy .env.example .env >nul
    echo .env not found - template created. Edit backend\.env first.
    pause
    exit /b
)

rem prefer project venv, fallback to PATH python
set PY=python
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
%PY% -c "import uvicorn" >nul 2>&1
if errorlevel 1 goto NOENV

echo ============================================================
echo  PageHelper hot-restart  (Ctrl+C to stop, logs in this window)
echo ============================================================

echo [1/4] Checking port 8020...
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8020 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('  killed old process PID=' + $_.OwningProcess) } } else { Write-Host '  8020 free, starting directly' }"

echo [2/4] Waiting 2s for port release...
timeout /t 2 /nobreak >nul

echo [3/4] Scheduling Chrome to open http://localhost:8020 (3s delay)...
start "" /min cmd /c "timeout /t 3 /nobreak >nul & start chrome http://localhost:8020"

echo [4/4] Starting service with: %PY%
"%PY%" -m uvicorn app.main:app --host 0.0.0.0 --port 8020

echo.
echo Service stopped. Press any key to close.
pause
exit /b

:NOENV
echo [ERROR] No python with uvicorn found.
echo   Please run install.bat first, or create venv manually:
echo   python -m venv .venv
echo   .venv\Scripts\pip install -r requirements.txt
pause

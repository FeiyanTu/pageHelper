@echo off
rem One-click dependency installer (run once)
rem Creates backend\.venv and installs requirements into it.
cd /d %~dp0backend

if exist .venv\Scripts\python.exe (
    echo [1/2] .venv exists, reusing it.
) else (
    echo [1/2] Creating .venv ...
    python -m venv .venv
    if errorlevel 1 goto FAIL
)

echo [2/2] Installing requirements into .venv ...
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto FAIL

echo.
echo Done. Edit backend\.env (token + model), then run start.bat
pause
exit /b

:FAIL
echo.
echo *** INSTALL FAILED - see error above. ***
pause
exit /b 1

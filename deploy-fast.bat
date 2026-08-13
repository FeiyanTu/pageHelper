@echo off
rem ============================================================
rem  PageHelper One-Click Deploy (goto-only, no paren blocks)
rem  Usage:
rem    deploy-fast.bat            -> daily update (code only)
rem    deploy-fast.bat wheels     -> first deploy / deps changed
rem  Steps: pack -> scp upload -> server auto update -> health check
rem  Requires: Windows tar / ssh / scp (Win10 1809+)
rem ============================================================
title PageHelper Deploy
setlocal

echo.
echo ============================================================
echo  PageHelper Deploy - starting...
echo ============================================================
echo.

rem ---------- EDIT THESE ----------
set SERVER_USER=appuser
set SERVER_HOST=10.180.17.11
set SERVER_DIR=/data/demo/pageHelper
set APP_PORT=8020
rem --------------------------------

set WITH_WHEELS=0
if /i "%~1"=="wheels" set WITH_WHEELS=1

cd /d "D:\PageHelper"
if errorlevel 1 goto :FAIL_CD

del /q pagehelper-code.tar.gz 2>nul

if "%WITH_WHEELS%"=="1" goto :PACK_WHEELS

echo [1/4] Packing code only (daily update)...
tar -czf pagehelper-code.tar.gz --exclude=backend/.env --exclude=backend/.venv --exclude=.venv --exclude=__pycache__ --exclude=*.pyc --exclude=data --exclude=logs --exclude=wheels backend frontend
goto :PACK_DONE

:PACK_WHEELS
echo [1/4] Packing code + offline wheels (first deploy, may take a while)...
tar -czf pagehelper-code.tar.gz --exclude=backend/.env --exclude=backend/.venv --exclude=.venv --exclude=__pycache__ --exclude=*.pyc --exclude=data --exclude=logs backend frontend wheels

:PACK_DONE
if errorlevel 1 goto :FAIL

echo [2/4] Uploading to %SERVER_USER%@%SERVER_HOST%...
scp pagehelper-code.tar.gz update-server.sh %SERVER_USER%@%SERVER_HOST%:%SERVER_DIR%/
if errorlevel 1 goto :FAIL

echo [2.5/4] Syncing backend/.env (SCIVERSE_API_IP etc.) to server...
scp backend\.env %SERVER_USER%@%SERVER_HOST%:%SERVER_DIR%/backend/.env
if errorlevel 1 goto :FAIL

echo [3/4] Updating on server (stop-backup-overwrite-start-check)...
ssh %SERVER_USER%@%SERVER_HOST% "cd %SERVER_DIR% && bash update-server.sh"
if errorlevel 1 goto :FAIL

echo [4/4] DONE! Open http://%SERVER_HOST%:%APP_PORT%/  (Ctrl+Shift+R to refresh)
pause
exit /b 0

:FAIL_CD
echo.
echo [FATAL] Cannot cd to D:\PageHelper
pause
exit /b 1

:FAIL
echo.
echo *** DEPLOY FAILED - see error above. ***
pause
exit /b 1

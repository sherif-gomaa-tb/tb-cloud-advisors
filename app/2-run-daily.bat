@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
set "PY="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python --version >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto nopython
echo Running today's cycle on live market data (paper portfolio only).
echo.
%PY% run.py daily
if errorlevel 1 goto failed
echo.
%PY% run.py open-report --mode live
echo.
echo Done. Press any key to close.
pause >nul
exit /b 0
:failed
echo.
echo Today's cycle did not finish. Read the message above.
pause
exit /b 1
:nopython
echo.
echo Python 3 is not installed on this computer.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo.
pause
exit /b 1

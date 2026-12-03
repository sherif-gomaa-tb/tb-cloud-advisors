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
echo Starting the 25-day paper demo. No real money, no accounts.
echo.
%PY% run.py demo -d 25
if errorlevel 1 goto failed
echo.
%PY% run.py open-report --mode demo
echo.
echo Done. Press any key to close.
pause >nul
exit /b 0
:failed
echo.
echo The demo did not finish. Read the message above.
pause
exit /b 1
:nopython
echo.
echo Python 3 is not installed on this computer.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo.
pause
exit /b 1

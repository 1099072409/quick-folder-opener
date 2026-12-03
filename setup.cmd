@echo off
setlocal
cd /d "%~dp0"
echo Creating virtual environment .venv ...
python -m venv .venv || goto :fail
echo Installing dependencies ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
echo Done. Double click run.cmd to start.
pause
exit /b 0
:fail
echo [ERROR] setup failed.
pause
exit /b 1

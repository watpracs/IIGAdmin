@echo off
title IIG Admin Command Center - Server Launcher
color 0B

echo ==========================================================
echo        IIG SALONFLOW - ADMIN COMMAND CENTER
echo        Contests - Members - IIG/p - IIG/r - IIG/s
echo ==========================================================
echo.

if exist "%~dp0app\server.py" (
    cd /d "%~dp0app"
) else (
    cd /d "%~dp0"
)

echo [1/3] Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in your PATH!
    pause
    exit /b
)

echo [2/3] Checking dependencies...
python -c "import flask" >nul 2>&1
if errorlevel 1 (
    echo Installing required packages...
    pip install -r requirements.txt
)

echo [3/3] Starting IIG Admin Command Center on port 5050...
echo.
echo ==========================================================
echo  Server is running at: http://localhost:5050
echo  Press CTRL + C in this window to stop the server anytime.
echo ==========================================================
echo.

start "" cmd /c "timeout /t 1 /nobreak >nul && start http://localhost:5050"
python server.py

echo.
echo Server has stopped.
pause

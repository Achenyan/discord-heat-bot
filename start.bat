@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Discord Heat Bot

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

echo ============================================
echo   Discord Heat Bot - one click launcher
echo   Default proxy: 127.0.0.1:10808 (auto)
echo ============================================
echo.

set "PYTHON="
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if not errorlevel 1 set "PYTHON=py -3"
)
if not defined PYTHON (
    where python >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Python not found.
        echo         Install Python 3.10+ and enable "Add python.exe to PATH".
        goto :fail
    )
    set "PYTHON=python"
)

%PYTHON% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    goto :fail
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment ...
    %PYTHON% -m venv .venv
    if errorlevel 1 goto :fail
)

call :ensure_pip
if errorlevel 1 goto :fail

echo [2/3] Checking dependencies ...
".venv\Scripts\python.exe" -c "import discord, yaml, dotenv, aiohttp_socks, tzdata" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies, the first run may take a few minutes ...
    ".venv\Scripts\python.exe" -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :fail
)

if not exist "config.yaml" (
    if exist "config.example.yaml" copy /y "config.example.yaml" "config.yaml" >nul
)

if not exist ".env" (
    if exist ".env.example" (
        copy /y ".env.example" ".env" >nul
        echo.
        echo [SETUP] Created .env from the template.
        echo         Fill in DISCORD_TOKEN, save the file, then close Notepad.
        echo.
        notepad ".env"
    )
)

echo.
echo [3/3] Starting bot ...
echo        Proxy: 127.0.0.1:10808 ^(auto-detect, edit config.yaml to change^)
echo        Press Ctrl+C to stop.
echo.
".venv\Scripts\python.exe" run.py %*
set "CODE=%ERRORLEVEL%"
echo.
if not "%CODE%"=="0" (
    echo [EXIT] Bot stopped with code %CODE%. See the log above.
) else (
    echo [EXIT] Bot stopped.
)
pause
exit /b %CODE%

:ensure_pip
".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if not errorlevel 1 exit /b 0

echo [WARN] pip is missing in .venv, bootstrapping ...
".venv\Scripts\python.exe" -m ensurepip --upgrade
".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if not errorlevel 1 exit /b 0

".venv\Scripts\python.exe" -m ensurepip --default-pip
".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if not errorlevel 1 exit /b 0

echo [WARN] ensurepip unavailable, downloading get-pip.py ...
where powershell >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Cannot bootstrap pip: PowerShell not found.
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://bootstrap.pypa.io/get-pip.py' -OutFile 'get-pip.py'"
if errorlevel 1 (
    echo [ERROR] Failed to download get-pip.py. Check your network/proxy.
    exit /b 1
)

".venv\Scripts\python.exe" get-pip.py
if errorlevel 1 (
    if exist "get-pip.py" del "get-pip.py" >nul 2>nul
    echo [ERROR] get-pip.py failed.
    exit /b 1
)
if exist "get-pip.py" del "get-pip.py" >nul 2>nul

".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if errorlevel 1 (
    echo [ERROR] pip is still missing after bootstrap.
    exit /b 1
)
exit /b 0

:fail
echo.
echo [ERROR] Startup failed. See the message above.
pause
exit /b 1

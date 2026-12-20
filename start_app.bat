@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ==================================================
echo   Gemini AI Assistant - Windows Launcher
echo ==================================================

REM 1. Check Python installation
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11+ was not found in PATH.
    echo Please install Python from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

REM 2. Create virtual environment if missing
if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Creating virtual environment in .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

REM 3. Install backend dependencies if required
".venv\Scripts\python.exe" -c "import flask, flask_cors, dotenv; from google import genai" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing backend dependencies from backend\requirements.txt ...
    ".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
    if errorlevel 1 (
        echo [ERROR] Dependency installation failed.
        pause
        exit /b 1
    )
)

REM 4. Check whether .env exists
if not exist ".env" (
    if exist ".env.example" (
        copy /Y ".env.example" ".env" >nul
        echo [WARN] .env was not found, so .env was created from .env.example.
        echo [WARN] Open .env and set GEMINI_API_KEY before sending AI prompts!
    ) else (
        echo [WARN] .env file is missing. Create .env with GEMINI_API_KEY=your_key
    )
)

REM 5. Stop any older server windows on our titles and start fresh
taskkill /FI "WINDOWTITLE eq Gemini AI Backend*" /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq Gemini AI Frontend*" /F >nul 2>&1

echo [INFO] Starting Flask Backend (http://127.0.0.1:8010)...
start "Gemini AI Backend" cmd /k ""%~dp0.venv\Scripts\python.exe" backend\app.py"

REM 6. Start Frontend Server in a persistent terminal window
echo [INFO] Starting Frontend Server (http://127.0.0.1:5500)...
start "Gemini AI Frontend" cmd /k ""%~dp0.venv\Scripts\python.exe" frontend\server.py"

REM 7. Open the application in the default browser
timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:5500

echo [OK] Both servers launched in separate terminal windows.
endlocal

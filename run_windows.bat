@echo off
chcp 65001 >nul
set PYTHONUTF8=1

echo ============================================
echo   Jebena Bingo - Windows Local Launcher
echo ============================================

if not exist ".env" (
    echo [INFO] Creating .env from .env.example...
    copy ".env.example" ".env" >nul
)

if not exist "venv" (
    echo [INFO] Creating Python virtual environment...
    python -m venv venv
)

call venv\Scripts\activate.bat

echo [INFO] Installing/updating dependencies...
pip install -r requirements.txt --prefer-binary --quiet
if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    pause
    exit /b 1
)

echo [INFO] Starting Jebena Bingo on http://127.0.0.1:8000 ...
echo [INFO] Mini App (Test Mode): http://127.0.0.1:8000/app
echo [INFO] Admin Dashboard:      http://127.0.0.1:8000/admin
python main.py
pause

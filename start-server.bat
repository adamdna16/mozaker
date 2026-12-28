@echo off
setlocal
cd /d "%~dp0"

if not exist ".env" (
  echo .env file not found.
  echo Copy .env.example to .env and add your GEMINI_API_KEY.
  pause
  exit /b 1
)

where py >nul 2>nul
if errorlevel 1 (
  echo Python Launcher was not found. Install Python 3.11 or newer first.
  pause
  exit /b 1
)

if not exist "venv\Scripts\python.exe" (
  echo Creating virtual environment...
  py -3 -m venv venv
  if errorlevel 1 (
    echo Could not create the virtual environment.
    pause
    exit /b 1
  )
)

echo Installing or updating project dependencies...
venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed. Check your internet connection and try again.
  pause
  exit /b 1
)

echo Starting Mozaker at http://127.0.0.1:8000
start "" /b cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8000"
venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
pause

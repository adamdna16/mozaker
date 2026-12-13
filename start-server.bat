@echo off
cd /d "%~dp0"
if not exist ".env" (
  echo .env file not found. Create it with a line: GEMINI_API_KEY=your_key
  pause
  exit /b 1
)
if not exist "venv\Scripts\python.exe" (
  echo venv folder not found here. Run: python -m venv venv
  pause
  exit /b 1
)
start "" http://127.0.0.1:8000
venv\Scripts\python.exe -m uvicorn server:app --port 8000
pause

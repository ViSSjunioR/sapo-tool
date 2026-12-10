@echo off
rem Development: backend with auto-reload (new window) + Vite dev server on :5173.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
start "sapo-tool backend" cmd /k ".venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000"
cd frontend
if not exist node_modules call npm install
start "" cmd /c "timeout /t 4 >nul & start http://localhost:5173"
call npm run dev

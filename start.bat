@echo off
rem Start the app for sales: build the UI, then run the server (Ctrl+C to stop).
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if "%PORT%"=="" set PORT=8000

if not exist ".venv\Scripts\python.exe" (
  echo [LỖI] Chưa có môi trường Python ^(.venv^). Xem README, mục "Cài đặt trên một máy mới".
  pause
  exit /b 1
)
where npm >nul 2>nul
if errorlevel 1 (
  echo [LỖI] Chưa cài Node.js ^(không tìm thấy npm^). Cài từ https://nodejs.org rồi chạy lại.
  pause
  exit /b 1
)

echo === Build giao diện ===
pushd frontend
if not exist node_modules (
  call npm install
  if errorlevel 1 goto :fail
)
call npm run build
if errorlevel 1 goto :fail
popd

echo.
echo === App đang chạy - giữ cửa sổ này mở, bấm Ctrl+C để tắt ===
echo   Máy này:            http://localhost:%PORT%
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do (
  for /f "tokens=*" %%b in ("%%a") do echo   Máy khác cùng mạng: http://%%b:%PORT%
)
echo.
rem Open the browser once the server had a moment to start.
if not "%NO_BROWSER%"=="1" start "" cmd /c "timeout /t 4 >nul & start http://localhost:%PORT%"
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 0.0.0.0 --port %PORT%
exit /b %errorlevel%

:fail
popd
echo [LỖI] Build giao diện thất bại, xem thông báo ở trên.
pause
exit /b 1

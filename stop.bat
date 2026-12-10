@echo off
rem Stop the app: the Python server listening on PORT (default 8000). Only Python
rem processes are stopped, so another program on that port is left alone.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if "%PORT%"=="" set PORT=8000
set FOUND=
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%PORT% .*LISTENING"') do (
  tasklist /fi "PID eq %%p" /nh | findstr /i "python" >nul && (
    taskkill /PID %%p /T /F >nul 2>nul
    set FOUND=1
  )
)
if defined FOUND (
  echo Đã tắt app ^(cổng %PORT%^).
) else (
  echo App không chạy ^(không có máy chủ Python ở cổng %PORT%^).
)
if /i not "%~1"=="nopause" timeout /t 3 >nul
exit /b 0

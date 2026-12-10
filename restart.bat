@echo off
rem Restart the app: stop the running server, then start it again in a new window.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
call "%~dp0stop.bat" nopause
timeout /t 2 >nul
echo Đang khởi động lại trong cửa sổ mới "sapo-tool"...
start "sapo-tool" cmd /k ""%~dp0start.bat""
exit /b 0

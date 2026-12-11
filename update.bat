@echo off
rem Update this machine to the latest version of the tool, then restart it.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
git remote get-url origin >nul 2>nul
if errorlevel 1 (
  echo [LỖI] Thư mục này chưa nối với kho code chung ^(git remote^). Hỏi người quản lý tool.
  pause
  exit /b 1
)
echo === Tải bản mới ===
git pull --ff-only
if errorlevel 1 (
  echo [LỖI] Không cập nhật được ^(có file bị sửa tay trên máy này?^). Hỏi người quản lý tool.
  pause
  exit /b 1
)
echo === Cài thư viện Python nếu có thay đổi ===
".venv\Scripts\python.exe" -m pip install -q -e .
if errorlevel 1 goto :fail
echo === Khởi động lại ===
call "%~dp0restart.bat"
exit /b 0

:fail
echo [LỖI] Cài thư viện thất bại, xem thông báo ở trên.
pause
exit /b 1

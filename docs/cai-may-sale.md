# Cài sapo-tool trên máy của sale – hướng dẫn cho Claude Code

> Gửi file này cho Claude Code trên máy sale, kèm lời nhắn: *"Làm theo file này để cài
> sapo-tool cho tôi"*. Claude làm từng bước; bước nào cần người làm thì Claude dừng lại và
> nói rõ người cần làm gì.

## Quy tắc cho Claude (bắt buộc, áp dụng suốt quá trình)
- **Không đọc, không in, không mở, không chép nội dung** của `.env`, file JSON service
  account, thư mục `secrets/`, hồ sơ Chrome (`chrome-profile/`), cookie. Chỉ được kiểm tra
  file **có tồn tại** (theo tên) và kiểm tra gián tiếp bằng lệnh của tool (bước 7).
- **Không tạo đơn thật trên Sapo.** Không chạy `tool2_create` nếu không có `--dry-run`.
  Không bấm "Tạo đơn" trên giao diện. Người dùng tự tạo đơn.
- Không commit, không push gì lên GitHub từ máy này.
- Hệ điều hành là Windows. Trả lời người dùng bằng tiếng Việt, ngắn gọn.
- Bước nào lỗi: dừng lại, báo lỗi (tiếng Việt) và cách sửa; không tự đoán rồi làm tiếp.

## Bước 0 – Người dùng chuẩn bị trước (Claude hỏi lại đã có đủ chưa)
1. **Tài khoản GitHub** đã được mời vào repo `ViSSjunioR/sapo-tool` và **đã bấm chấp nhận**
   lời mời (trong email hoặc trên github.com).
2. **File zip từ người quản lý**, có 3 file: `.env`, file JSON service account, `settings.yaml`.
   Hỏi người dùng đường dẫn tới file zip (ví dụ `C:\Users\<tên>\Downloads\sapo-tool-config.zip`).
3. **Tài khoản Sapo** đăng nhập được 2 cửa hàng `bachoavanlieu` và `vanlieu165`.

## Bước 1 – Kiểm tra phần mềm cần có
Chạy và kiểm tra phiên bản:
```powershell
git --version
python --version     # cần 3.11 trở lên
node --version       # cần 18 trở lên
npm --version
```
Thiếu cái nào thì **người dùng tự cài** (Claude đưa link, không tự tải trình cài đặt):
- Git: https://git-scm.com/download/win
- Python 3.12: https://www.python.org/downloads/ – khi cài **tích "Add python.exe to PATH"**
- Node.js LTS: https://nodejs.org

Cài xong: người dùng **mở lại** Claude Code / cửa sổ lệnh rồi kiểm tra lại.

## Bước 2 – Tải code về
Thư mục cài: `%USERPROFILE%\Documents\sapo-tool` (hỏi người dùng nếu muốn chỗ khác).
```powershell
cd $env:USERPROFILE\Documents
git clone https://github.com/ViSSjunioR/sapo-tool.git
cd sapo-tool
```
Lần đầu Git mở trình duyệt để đăng nhập GitHub – **người dùng đăng nhập**. Lỗi
"Repository not found" = chưa được mời hoặc chưa chấp nhận lời mời (bước 0.1).

Từ đây mọi lệnh chạy trong thư mục `sapo-tool`. Đọc `CLAUDE.md` và `README.md` của dự án.

## Bước 3 – Môi trường Python
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m playwright install chromium
```

## Bước 4 – Giao diện
```powershell
cd frontend
npm install
npm run build
cd ..
```

## Bước 5 – Đặt 3 file cấu hình (từ file zip)
Giải nén vào thư mục tạm, **không mở các file bên trong**:
```powershell
Expand-Archive -Path "<đường dẫn file zip>" -DestinationPath "$env:TEMP\sapo-cfg" -Force
Get-ChildItem "$env:TEMP\sapo-cfg" -Recurse | Select-Object FullName   # chỉ xem tên file
```
Đặt file (chép, không mở):
- `.env` → `sapo-tool\.env`
- `settings.yaml` → `sapo-tool\config\settings.yaml`
- file `.json` (service account) → `sapo-tool\secrets\` (tạo thư mục nếu chưa có)

Rồi **người dùng** (không phải Claude) mở `.env` bằng Notepad (`notepad .env`) và sửa dòng
`GOOGLE_SERVICE_ACCOUNT_FILE=` thành đường dẫn tới file JSON vừa đặt, ví dụ
`GOOGLE_SERVICE_ACCOUNT_FILE=secrets\<tên-file>.json`. Nếu trong `.env` có dòng
`SAPO_CHROME_PROFILE_DIR` hoặc `SAPO_DB_PATH` trỏ tới `C:\Users\<người khác>\...` thì xóa
hai dòng đó (dùng mặc định). Lưu file.

Claude được kiểm tra một dòng (không phải bí mật) trong settings:
```powershell
Select-String -Path config\settings.yaml -Pattern "claim_column"
```
Phải ra `claim_column: G`. Không có → dừng lại, báo người dùng xin lại `settings.yaml`
(thiếu dòng này thì máy này có thể tạo trùng đơn với máy khác).

Cuối cùng xóa thư mục tạm: `Remove-Item "$env:TEMP\sapo-cfg" -Recurse -Force`, và nhắc
người dùng **xóa file zip** sau khi cài xong.

## Bước 6 – Đăng nhập Sapo (người dùng làm)
Nhờ người dùng gõ trong ô chat của Claude Code (dấu `!` ở đầu):
```
! npm run sapo:login
```
Một cửa sổ Chrome mở ra: người dùng đăng nhập **cả 2 cửa hàng**, xong thì đóng theo hướng
dẫn trên màn hình. Sau đó Claude kiểm tra:
```powershell
npm run sapo:ping
```
Phải báo đăng nhập được cả 2 cửa hàng.

## Bước 7 – Kiểm tra Google Sheet + lấy bảng ánh xạ chung
```powershell
$env:PYTHONIOENCODING="utf-8"; .venv\Scripts\python.exe -m sapo_tool.exclusions
$env:PYTHONIOENCODING="utf-8"; .venv\Scripts\python.exe -m sapo_tool.mapping_sheet
```
- Lệnh 1 in danh sách loại trừ → service account đọc được sheet master.
- Lệnh 2 in `Bảng ánh xạ: lấy về ~1500 …` → bảng ghép món đã về máy này.
- Lỗi về service account / quyền / không tìm thấy file: thường do dòng
  `GOOGLE_SERVICE_ACCOUNT_FILE` trong `.env` sai đường dẫn → nhờ người dùng sửa (bước 5).

## Bước 8 – Tạo tài khoản đăng nhập giao diện (người dùng làm)
Lệnh hỏi mật khẩu, nên người dùng tự gõ:
```
! npm run user:add -- <tên-đăng-nhập>
```
(ví dụ `sale02`; thêm `--admin` nếu cần quyền quản trị).

## Bước 9 – Chạy thử
```powershell
.\start.bat
```
(hoặc nhờ người dùng bấm đúp `start.bat`). Trình duyệt mở `http://localhost:8000` →
người dùng đăng nhập bằng tài khoản ở bước 8, chọn một ngày, bấm **Chuẩn bị**.
Thử tạo đơn **chỉ bằng dry-run** nếu cần:
```powershell
$env:PYTHONIOENCODING="utf-8"; .venv\Scripts\python.exe -m sapo_tool.tool2_create --date <YYYY-MM-DD> --dry-run
```

## Xong – báo cho người dùng
- Mở app: bấm đúp `start.bat` (giữ cửa sổ đen mở khi làm việc); tắt: `stop.bat`.
- Cập nhật khi có bản mới: bấm đúp `update.bat`.
- Hết phiên Sapo: bấm nút đăng nhập Sapo trên giao diện, hoặc `npm run sapo:login`.
- **Chia việc**: mỗi dòng sao kê chỉ một người xử lý; phần duyệt/sửa đơn chỉ nằm trên máy
  người làm. Ghép món thì dùng chung (tự đồng bộ qua sheet).
- Nhắc xóa file zip cấu hình.

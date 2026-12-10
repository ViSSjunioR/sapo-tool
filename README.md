# sapo-tool

Tạo đơn POS Sapo vanlieu165 từ sao kê chuyển khoản, bám đơn gốc bachoavanlieu,
kèm giao diện web cho sale duyệt đơn cần xác nhận.

## Cài đặt trên một máy mới (Windows)
```powershell
git clone <repo> sapo-tool
cd sapo-tool
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
playwright install chromium
copy .env.example .env                       # sửa đường dẫn
copy config\settings.example.yaml config\settings.yaml
```
Biến trong `.env`:
- `GOOGLE_SERVICE_ACCOUNT_FILE` – đường dẫn file JSON service account
- `SAPO_CHROME_PROFILE_DIR` – thư mục hồ sơ trình duyệt của tool (mặc định `chrome-profile/`)
- `SAPO_DB_PATH` – file SQLite (mặc định `data/app.db`)

Đăng nhập Sapo cho tool (lần đầu và mỗi khi hết phiên):
```powershell
python -m sapo_tool.sapo_client --login   # đăng nhập cả 2 cửa hàng trong cửa sổ mở ra
python -m sapo_tool.sapo_client --ping    # kiểm tra
```

## Chạy app (giao diện cho sale)
Cần Node.js. Bấm đúp **`start.bat`**, hoặc trong thư mục dự án:
```powershell
npm start          # build giao diện + bật máy chủ cổng 8000, tự mở trình duyệt
npm run stop       # tắt app (hoặc chạy stop.bat)
npm run restart    # tắt rồi bật lại trong cửa sổ mới, sau khi cập nhật code (restart.bat)
npm run dev        # khi sửa code: backend tự tải lại + giao diện ở http://localhost:5173
```
Cửa sổ in ra địa chỉ cho máy khác trong mạng (`http://<IP>:8000`); giữ cửa sổ mở,
Ctrl+C để tắt. Đổi cổng: `set PORT=9000` trước khi chạy.

Lệnh khác (Python chạy qua `.venv`, không cần kích hoạt):
| Lệnh | Việc |
|---|---|
| `npm run user:add -- sale01` | tạo tài khoản (hỏi mật khẩu; thêm `--admin`) |
| `npm run user:list` · `user:passwd -- <tên>` · `user:disable -- <tên>` | quản lý tài khoản |
| `npm run sapo:ping` · `npm run sapo:login` | kiểm tra / đăng nhập lại Sapo |
| `npm run backup` · `npm run mapping:export` | sao lưu DB · xuất bảng ánh xạ ra JSON |
| `npm test` | chạy test |

## Làm việc với Claude Code
```powershell
cd sapo-tool
claude
```
Gõ "làm tiếp". Claude đọc `CLAUDE.md` và `docs/progress.md`.
Skill: "đồng bộ sản phẩm", "chuẩn bị đơn", "tạo đơn".

Tài liệu: `docs/architecture.md`, `docs/decisions.md`, `docs/sapo-api.md`.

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

## Chạy giao diện cho sale
Cần Node.js (một lần, hoặc mỗi khi giao diện thay đổi):
```powershell
cd frontend; npm install; npm run build; cd ..
```
Tạo tài khoản (hỏi mật khẩu; `--admin` cho quản lý):
```powershell
.venv\Scripts\python -m backend.users add sale01
.venv\Scripts\python -m backend.users list      # passwd <tên> · disable <tên>
```
Chạy máy chủ (sale mở `http://<IP máy này>:8000` trong mạng nội bộ):
```powershell
.venv\Scripts\python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```
Khi sửa giao diện: chạy thêm `cd frontend; npm run dev` rồi mở `http://localhost:5173`.

## Làm việc với Claude Code
```powershell
cd sapo-tool
claude
```
Gõ "làm tiếp". Claude đọc `CLAUDE.md` và `docs/progress.md`.
Skill: "đồng bộ sản phẩm", "chuẩn bị đơn", "tạo đơn".

Tài liệu: `docs/architecture.md`, `docs/decisions.md`, `docs/sapo-api.md`.

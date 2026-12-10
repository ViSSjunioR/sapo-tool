# sapo-tool

Tạo đơn POS trên Sapo **vanlieu165** từ sao kê chuyển khoản, bám theo đơn gốc trên
**bachoavanlieu**. Có giao diện web để sale xem và duyệt các đơn cần xác nhận.

Đầu mỗi phiên: đọc `docs/progress.md` (đang ở đâu, việc tiếp theo).
Cuối mỗi phiên: cập nhật `docs/progress.md`, rồi commit.

## Quy trình
1. **Tool 1 – chuẩn bị** (`core/sapo_tool/tool1_prepare.py`): đọc sao kê (Google Sheet) +
   đơn bachoavanlieu trong ngày → ghép theo số tiền + thời gian → ghép món sang
   vanlieu165 → kiểm tra → ghi vào hàng chờ (SQLite) với trạng thái
   `ready` hoặc `needs_review` (kèm lý do).
2. **Người (sale)**: trên giao diện, xem đơn `needs_review`, sửa ghép món / chọn đúng đơn
   gốc, bấm Duyệt → `approved`.
3. **Tool 2 – tạo đơn** (`core/sapo_tool/tool2_create.py`): kiểm tra lại rồi tạo đơn
   `ready`/`approved` trên vanlieu165, ghi mã đơn, cập nhật cột F sheet sao kê.
   Chỉ tool 2 được gọi API tạo đơn.

Quy tắc nghiệp vụ và lý do: `docs/decisions.md`. API Sapo: `docs/sapo-api.md`.
Kiến trúc: `docs/architecture.md`.

## Cấu trúc
- `core/sapo_tool/` – lõi Python: sapo_client (Playwright + API nội bộ), sheets, catalog,
  mapping, linker, validator, order_builder, tool1_prepare, tool2_create
- `backend/` – FastAPI + SQLite: API cho giao diện, chạy tool nền
- `frontend/` – React + Vite + TypeScript + Ant Design + TanStack Query
- `tests/` – pytest; `tests/fixtures/` chứa JSON mẫu thật từ Sapo
- `config/settings.yaml` – ID sheet, location, phương thức thanh toán, khung giờ ghép
- `data/` – (gitignore) danh mục tải về, SQLite, log

## Lệnh
- Cài: `pip install -e ".[dev]"` rồi `playwright install chromium`
- Test: `pytest` · Lint: `ruff check .`
- Tool 1: `python -m sapo_tool.tool1_prepare --date YYYY-MM-DD`
- Tool 2: `python -m sapo_tool.tool2_create --dry-run` (bỏ `--dry-run` để tạo thật)
- Backend: `uvicorn backend.main:app --reload` · Frontend: `cd frontend && npm run dev`

## Quy ước
- Mọi lệnh có thể tạo đơn đều hỗ trợ `--dry-run`; khi thử luôn dùng dry-run.
- Tiền là số nguyên VND (`int`), không dùng float. Giờ lưu UTC, hiển thị giờ VN (UTC+7).
- Logic nằm trong `core/`, có test với fixtures; không gọi Sapo thật trong test.
- Không đọc/in/commit: `.env`, file JSON service account, hồ sơ Chrome, cookie.
- Code và comment tiếng Anh; chuỗi giao diện và log cho người dùng bằng tiếng Việt.
- Gọi API Sapo tuần tự, ~1 request/giây, dừng ngay nếu hết phiên đăng nhập hoặc
  response sai cấu trúc.

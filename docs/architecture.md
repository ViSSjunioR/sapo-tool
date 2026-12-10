# Kiến trúc

```
[Máy chủ: 1 PC luôn bật, hồ sơ Chrome đã đăng nhập 2 cửa hàng Sapo]
  core/sapo_tool   lõi Python (dùng được độc lập bằng dòng lệnh)
  backend/         FastAPI: REST cho giao diện + job nền (tool 1, tool 2)
  data/app.db      SQLite
  frontend/        React (build tĩnh, backend phục vụ)
        ↑ http://<IP máy chủ>:8000  (LAN; từ xa qua Tailscale/Cloudflare Tunnel)
  Sale (trình duyệt)
```

## Lõi (`core/sapo_tool/`)
| Module | Việc |
|---|---|
| `sapo_client.py` | Mở Playwright với hồ sơ Chrome; `get_json`, `post_json` trong phiên; phân trang; nhịp ~1 req/s; phát hiện hết phiên (401/redirect login) → dừng |
| `sheets.py` | gspread + service account: đọc sao kê, ghi cột F/G/H/I, đọc sheet loại trừ |
| `catalog.py` | Tải variants 2 cửa hàng → `data/catalog_<store>.json` + bảng DB |
| `mapping.py` | Chuẩn hóa tên (bỏ dấu, tách quy cách), rapidfuzz lấy ứng viên, tra/ghi bảng ánh xạ; mở rộng danh sách loại trừ |
| `linker.py` | Ghép dòng sao kê ↔ đơn gốc (quy tắc ở decisions #6) |
| `validator.py` | Đánh giá một đơn chờ → `ready` hoặc `needs_review` + danh sách lý do |
| `order_builder.py` | Dựng payload `orders/pos.json` từ đơn chờ đã hợp lệ |
| `tool1_prepare.py` | CLI: chạy chuẩn bị cho một ngày |
| `tool2_create.py` | CLI: tạo đơn `ready`/`approved`, có `--dry-run` |

## Dữ liệu (SQLite)
- `statement_lines`: id (mã dòng = ngày + STT), sheet_id, row, time_utc, amount,
  description, status_in_sheet
- `queue_orders`: id, statement_line_id, source_order_id/code, status
  (`ready` | `needs_review` | `approved` | `creating` | `created` | `error` | `skipped`),
  reasons (JSON), vanlieu_order_id/code, approved_by, approved_at, created_at, error
- `queue_lines`: queue_order_id, source_variant_id, source_name, unit, qty, price,
  target_variant_id, target_name, available, issue
- `name_mappings`: source_variant_id → target_variant_id, confidence, status
  (`auto` | `confirmed` | `rejected`), by, at
- `exclusions`: rule_text (từ sheet), variant_id, store, confirmed
- `users`: username, password_hash, role (`sale` | `admin`)
- `audit_log`: who, action, target, payload, at
- `runs`: tool, started, finished, summary (JSON), dry_run

## Backend (`backend/`)
- `GET /api/summary?date=` – số liệu tổng quan ngày
- `GET /api/queue?date=&status=` – danh sách
- `GET /api/queue/{id}` – chi tiết + món + ứng viên đơn gốc
- `PATCH /api/queue/{id}/lines/{line_id}` – đổi món ghép (target_variant_id)
- `PATCH /api/queue/{id}/source` – chọn đơn gốc (khi trùng)
- `POST /api/queue/{id}/approve` – chạy validator; chỉ nhận khi hợp lệ
- `POST /api/queue/{id}/skip` – bỏ qua kèm ghi chú
- `GET /api/catalog/search?q=` – tìm sản phẩm vanlieu165
- `POST /api/runs/tool1`, `POST /api/runs/tool2` – chạy nền; `GET /api/runs`
- Auth: đăng nhập session cookie; mọi thao tác ghi `audit_log`
- Job nền: tool 2 tự chạy mỗi N phút (cấu hình), một tiến trình tại một thời điểm (lock)

## Frontend (`frontend/`)
Màn hình: Đăng nhập · Tổng quan ngày · Danh sách cần xác nhận · Chi tiết đơn
(đối chiếu món gốc ↔ món vanlieu165, ô tìm sản phẩm, tổng tính lại tức thì, nút Duyệt
chỉ bật khi hợp lệ) · Bảng ánh xạ & loại trừ · Nhật ký.

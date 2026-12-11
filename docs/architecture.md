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
| `sheets.py` | gspread + service account: đọc sao kê, ghi cột F/G/H/I |
| `exclusions.py` | Danh sách loại trừ (decisions #30): đọc/ghi tab "Danh sách loại trừ" của sheet master, bản sao `excluded_products`, khớp sản phẩm vanlieu165 theo tên + đơn vị |
| `autofill.py`, `config/autofill_rules.yaml` | Nút "Tự động điền" (decisions #31): danh sách quy tắc + tìm tổ hợp sản phẩm theo số tiền; áp dụng ở `review.autofill` |
| `catalog.py` | Tải variants vanlieu165 → `data/catalog_<store>.json` (cache, tải lại khi cũ hơn `catalog_max_age_minutes`); giá theo bảng giá bán lẻ; tồn tính theo variant gốc của packsize |
| `mapping.py` | Chuẩn hóa tên (bỏ dấu, tách quy cách), rapidfuzz lấy ứng viên, tra/ghi bảng ánh xạ |
| `linker.py` | Ghép dòng sao kê ↔ đơn gốc (quy tắc ở decisions #6) |
| `validator.py` | Dựng đơn nháp (giá vanlieu165) và đánh giá → `ready` hoặc `needs_review` + lý do |
| `models.py`, `money.py`, `timeutil.py`, `config.py` | Đối tượng dữ liệu, tiền `int`, giờ UTC↔VN, đọc settings.yaml |
| `db.py`, `repo.py` | Bảng SQLite (SQLAlchemy) và các hàm đọc/ghi idempotent |
| `order_builder.py` | Dựng payload `orders/pos.json` từ đơn chờ đã hợp lệ |
| `source_orders.py` | Tải đơn bachoavanlieu theo khoảng giờ, lọc hủy/không chuyển khoản, lưu DB |
| `tool1_prepare.py` | Hàm `prepare(date)` (backend gọi) + CLI: tải tăng dần, ghép, đánh giá, ghi hàng chờ |
| `tool2_create.py` | Tạo đơn cho các dòng được chọn (#26): `create(keys, by, dry_run)` + CLI `--date`/`--keys`, `--dry-run`, `--limit` |
| `maintenance.py` | Sao lưu DB mỗi ngày, xóa dữ liệu ngày cũ, xuất/nhập bảng ánh xạ (decisions #24); tool 1 tự gọi trước mỗi lần chạy thật |

## Dữ liệu (SQLite)
Chế độ WAL + chờ khóa 30 giây (API và tool chạy nền ghi cùng lúc). Lưu giữ (decisions #24):
`statement_lines`, `source_orders`, `queue_*`, `fetch_state`, `runs` chỉ giữ
`storage.keep_days` = 10 ngày gần nhất; `name_mappings`, `mapping_history`, `exclusions`
giữ mãi. Bản sao DB mỗi ngày ở `data/backups/` (giữ 30 bản).

- `statement_lines`: id (hash giờ + số tiền + nội dung, decisions #11), date, sheet_id,
  row, time_utc, amount, description, status_in_sheet
- `source_orders`: id, code, created_on_utc, status, total, transfer_amount, lines_json
  (không lưu thông tin khách). Đơn đã dùng = `source_order_id` của hàng chờ đã khóa
  (`approved`/`creating`/`created`/`error`/`skipped`); tool 1 không ghi đè hàng chờ đã khóa.
- `fetch_state`: day, fetched_until_utc (mốc tải đơn gốc lần cuối, #15), sheet_id (link
  cuối của ngày, #19), last_read_at. `statement_lines.last_seen_at` < `last_read_at` → dòng
  đã biến khỏi sheet.
- `queue_orders`: id, statement_line_id, source_order_id/code, status
  (`ready` | `needs_review` | `manual` | `approved` | `creating` | `created` | `error` |
  `skipped`),
  reasons (JSON), vanlieu_order_id/code, approved_by, approved_at, created_at, error
- `queue_lines`: queue_order_id, source_variant_id, source_name, unit, qty, price,
  target_variant_id, target_name, available, issue
- `name_mappings`: source_variant_id → target_variant_id, source_name, target_name,
  status (`rule` | `auto` | `confirmed` | `hold` | `rejected` | `no_match`), by, at. Tra
  cứu dùng `rule`, `auto`, `confirmed`. Mọi thay đổi đi qua `repo.set_mapping` /
  `remove_mapping`.
- `mapping_history`: source_variant_id, old/new target + status, by, at (ai ghép gì, để
  hoàn tác khi ghép nhầm)
- `excluded_products`: bản sao tab loại trừ (sheet_row, key = tên|đơn vị chuẩn hóa, name,
  unit, sku, reason, added_by, added_on), thay toàn bộ mỗi lần đọc sheet. Bảng cũ
  `exclusions` không còn dùng.
- `app_meta`: key → JSON (vd. lần đọc sheet loại trừ cuối + lỗi dòng)
- `users`: username, password_hash, role (`sale` | `admin`)
- `audit_log`: who, action, target, payload, at
- `runs`: tool, started, finished, summary (JSON), dry_run

## Backend (`backend/`)
FastAPI, đăng nhập bằng cookie phiên (`users`, mật khẩu scrypt; `python -m backend.users`).
`main.py` (app, đăng nhập, phục vụ `frontend/dist`) · `routes_queue.py` · `routes_mapping.py`
· `jobs.py` (một việc nền tại một thời điểm) · `state.py` (danh mục cache, đọc lại khi file đổi).
Logic sửa/duyệt nằm trong `core/sapo_tool/review.py`; tìm sản phẩm trong `search.py`.
- `POST /api/login` · `POST /api/logout` · `GET /api/me`
- `GET /api/day?date=` – dòng sao kê + trạng thái + số liệu ô
- `POST /api/fetch` {date, sheet_link, mode} – chạy tool 1 nền; mode `sheet` (nút "Cập nhật sao kê"), `orders` ("Tải đơn Sapo"), `all` ("Tải cả hai") (#27); `GET /api/job`
  để theo dõi (lỗi tiếng Việt: sheet, hết phiên Sapo, không có dòng tiền vào)
- `GET /api/queue/{id}` – chi tiết: món, tồn, giá, đơn gốc cùng số tiền trong ngày
- `POST /api/queue/{id}/source` · `PATCH /api/queue/{id}/lines/{pos}` {target_variant_id?,
  price?} (null = về mặc định) · `POST /api/queue/{id}/approve|unapprove|reset|unskip` ·
  `POST /api/queue/{id}/skip` {note}. Sửa chỉ cho đơn đó, giữ qua lần tải sau (#22, #25)
- `GET /api/catalog/target?q=` · `GET /api/catalog/status` · `POST /api/catalog/refresh`
  {store} (tải danh mục, chạy nền)
- `GET /api/mapping/items?filter=todo|done|all&q=` · `GET /api/mapping/suggest?name=&unit=&price=&q=`
  · `POST /api/mappings` {source_variant_id, target_variant_id (0 = không có bên 165)} →
  `confirmed` và tính lại các dòng đang mở có món đó · `DELETE /api/mappings/{id}` ·
  `GET /api/mappings/recent`
- `GET /api/payment-methods`; `PATCH /api/queue/{id}/payment` {payment_method_id|null};
  `PUT /api/queue/{id}/manual` {items: [{target_id, quantity, price|null}] | null} (#28)
- `POST /api/create` {statement_keys, dry_run} – tool 2 chạy nền (#26); kết quả từng dòng
  trong `GET /api/job`

## Frontend (`frontend/`)
Bản phác đã được người dùng duyệt (2026-12-10):
https://claude.ai/artifact/6hQnUWn4Fvjf5PrXwR323x (màn Danh sách sao kê + Chi tiết dòng).

Màn chính (theo ngày): nút **Tải dữ liệu** → bảng dòng sao kê (giờ, số tiền, nội dung,
đơn gốc, tổng đơn vanlieu165, trạng thái, lý do) có ô chọn; chỉ chọn được dòng
`ready`/`approved`; nút **Tạo đơn (n dòng)**. Lỗi tải hiển thị thành thông báo.

Đã làm (React 19 + antd 6 + TanStack Query, `frontend/src/pages/`): Đăng nhập, Danh sách
sao kê (`/`), Chi tiết (`/dong/:id`, có Tự động điền và Tạo đơn), Bảng ánh xạ (`/anh-xa`),
Loại trừ (`/loai-tru`).

Màn khác: Đăng nhập · Chi tiết đơn
(đối chiếu món gốc ↔ món vanlieu165, ô tìm sản phẩm, tổng tính lại tức thì, nút Duyệt
chỉ bật khi hợp lệ) · Bảng ánh xạ & loại trừ · Nhật ký.

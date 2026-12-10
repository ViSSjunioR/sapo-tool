# Tiến độ

## Việc tiếp theo
Kế hoạch tool 1 (decisions #11–#16). Bước 1–4 xong code (78 test); bước 4 chờ chạy thật:
1. ~~`config`, `models`, `money`, `timeutil`~~
2. ~~`linker` + `validator`~~
3. ~~`db`/`repo` (chạy lại không nhân đôi, không đụng hàng chờ đã khóa)~~
4. Code xong `sapo_client` (--login/--ping), `source_orders`, `sheets`. Chờ người dùng:
   `--login` → `--ping` → `python -m sapo_tool.source_orders --date 2026-12-08
   --save-fixture tests/fixtures/source_orders_2026-12-08.json` (kiểm tra cấu trúc đơn thật,
   thay đơn mẫu tự tạo trong test) → `python -m sapo_tool.sheets --date 2026-12-08`.
   Chưa kiểm chứng: `context.request` có đủ để gọi API (nếu không, chuyển sang
   `page.evaluate(fetch)`); prepayment có trường trạng thái (hủy/hoàn) cần loại không.
5. `catalog` (giá bán lẻ + tồn vanlieu165) + `mapping.lookup`.
6. `tool1_prepare.prepare(date)` + CLI `--dry-run`; thử ngày 2026-12-08.
7. Backend `POST /api/fetch` + màn chính (Tải dữ liệu → bảng chọn dòng → Tạo đơn).

## Câu hỏi mở
- Mỗi ngày một file sao kê mới, hay dán tiếp vào cùng một file?
- Cột F trên sheet sao kê là **dropdown**: cần danh sách giá trị chính xác để
  `status_values` trong settings.yaml khớp nguyên văn. G/H/I có trống để tool ghi không?
  Đề xuất: chỉ tool 2 ghi cột F; "Cần xem lại" chỉ hiện trên web.
- Giai đoạn 5: sale sửa món ghép trên web phải lưu vào `name_mappings` (confirmed), nếu
  không thì lần "Tải dữ liệu" sau tính lại sẽ mất chỉnh sửa (hàng `needs_review` chưa khóa).
- Tồn của variant packsize (Lốc/Thùng) trên vanlieu165: kiểm tra `available` nằm ở variant
  nào khi tải catalog thật (bước 5).
- Máy nào làm máy chủ luôn bật?

## Chuẩn bị của người dùng
- [x] Cài Claude Code CLI (Windows)
- [ ] Python 3.11+, Git for Windows, Node.js 20+ (cho frontend)
- [ ] Repo GitHub riêng tư `sapo-tool`
- [ ] Service account Google, share 2 sheet (Editor) → đường dẫn file JSON vào `.env`
- [ ] Hồ sơ Chrome riêng cho tool, đăng nhập 2 cửa hàng Sapo → đường dẫn vào `.env`
- [ ] Hủy đơn thử SON37332 trên vanlieu165

## Các giai đoạn
- [x] 0. Khảo sát API Sapo, sheet; thử ghép sao kê (75% khớp 1 đơn)
- [ ] 1. Lõi + tool 1 + tool 2 chạy bằng lệnh, có dry-run, có test
- [ ] 2. Đồng bộ sản phẩm + bảng ánh xạ lần đầu + danh sách loại trừ chi tiết
- [ ] 3. Chạy thật 5–10 đơn → cả ngày
- [ ] 4. Backend + giao diện chỉ xem (tổng quan, danh sách)
- [ ] 5. Màn chi tiết: sửa ghép, chọn đơn gốc, Duyệt
- [ ] 6. Tài khoản sale, nhật ký, job nền tool 2, nút chạy tool
- [ ] 7. Triển khai trên máy chủ, truy cập cho sale

## Nhật ký
- 2026-12-08: khảo sát API sản phẩm/đơn 2 cửa hàng, bắt payload tạo đơn POS, đọc sheet.
- 2026-12-10: chốt quy trình 2 tool + người duyệt, giao diện React, cấu trúc repo.
- 2026-12-10: code bước 1–3 tool 1: config, money, timeutil, models, linker, validator,
  db, repo + test. `.env.example` bị chặn đọc → biến môi trường làm ở bước 4.
- 2026-12-10: code bước 4: sapo_client, source_orders, sheets, env (.env:
  SAPO_CHROME_PROFILE_DIR, GOOGLE_SERVICE_ACCOUNT_FILE, SAPO_DB_PATH). `--ping` chưa đăng
  nhập → báo hết phiên đúng.
- 2026-12-10: chốt chi tiết tool 1 (decisions #11–#16): khóa hash, so prepayment chuyển
  khoản, giá vanlieu165, giờ gần nhất, tải tăng dần, luồng Tải dữ liệu → chọn → Tạo đơn.

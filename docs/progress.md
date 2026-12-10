# Tiến độ

## Việc tiếp theo
Kế hoạch tool 1 (decisions #11–#16):
1. `config`, `models`, `money`, `timeutil` + test (không cần Sapo/Google).
2. `linker` (ghép giờ gần nhất, so prepayment chuyển khoản) + `validator` + test fixtures.
3. `db`/`repo`: statement_lines (khóa hash), source_orders, fetch_state, queue; test chạy
   lại không nhân đôi.
4. `sapo_client --ping` → `source_orders` tải tăng dần → `sheets.read_statement`.
5. `catalog` (giá bán lẻ + tồn vanlieu165) + `mapping.lookup`.
6. `tool1_prepare.prepare(date)` + CLI `--dry-run`; thử ngày 2026-12-08.
7. Backend `POST /api/fetch` + màn chính (Tải dữ liệu → bảng chọn dòng → Tạo đơn).

## Câu hỏi mở
- Mỗi ngày một file sao kê mới, hay dán tiếp vào cùng một file?
- Cột F (trạng thái) và G/H/I trên sheet sao kê có đang trống để tool ghi không?
  Đề xuất: chỉ tool 2 ghi cột F (Đang tạo/Đã tạo/Lỗi); "Cần xem lại" chỉ hiện trên web.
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
- 2026-12-10: chốt chi tiết tool 1 (decisions #11–#16): khóa hash, so prepayment chuyển
  khoản, giá vanlieu165, giờ gần nhất, tải tăng dần, luồng Tải dữ liệu → chọn → Tạo đơn.

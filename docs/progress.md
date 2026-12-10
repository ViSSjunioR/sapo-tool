# Tiến độ

## Việc tiếp theo
1. Trả lời câu hỏi mở bên dưới.
2. Dựng khung lõi: `pyproject` đã có → tạo package `core/sapo_tool`, `sapo_client.py`
   (mở Playwright với hồ sơ Chrome, `get_json` phân trang), lệnh thử
   `python -m sapo_tool.sapo_client --ping` in số variant 2 cửa hàng.
3. `sheets.py` đọc sao kê → `linker.py` + test với fixtures → tool 1 dry-run in kết quả
   ghép cho ngày 2026-12-08.

## Câu hỏi mở
- Mỗi ngày một file sao kê mới, hay dán tiếp vào cùng một file?
- Có được thêm cột G (mã đơn vanlieu165), H (mã đơn gốc), I (ghi chú) vào sheet sao kê?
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

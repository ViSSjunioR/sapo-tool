# Tiến độ

## Đang ở đâu (cuối ngày 11-12-2026)
App chạy được cho sale: `npm start` / `restart.bat` / `stop.bat` (README). 131 test, ruff sạch.
- **Tool 1**: 3 nút "Cập nhật sao kê" / "Tải đơn Sapo" / "Tải cả hai" (#27). Đọc thêm tab
  **"Tiền mặt"** trong file sao kê (#28): dòng tiền mặt không tự ghép, sale chọn đơn gốc gợi
  ý hoặc **tự nhập món**. Tab Tiền mặt ngày 10-12 người dùng tạo thử có ngày 02-12 nên bị bỏ
  qua (nay đã báo lỗi "ngày khác ngày đang xem").
- **Tool 2**: chạy thật được. **Đơn thật đầu tiên đã tạo** (dòng tiền mặt 107.000, 11-12,
  4 món tự nhập). Cần: object `variant` đầy đủ mỗi dòng + header `X-Sapo-LocationId`
  (docs/sapo-api.md). Đọc giá/tồn từng món lúc tạo (#29), không tải lại cả danh mục; thiếu
  tồn → về Cần xem kèm "cần X, còn Y". Phương thức thanh toán chọn theo đơn (#28).
  Chưa đo lại tốc độ sau #29 trên Sapo thật (ước ~10 s/đơn 4 món).
- Mapping: 107 auto + 50 rule + 83 hold; **tạm dừng**, người dùng sẽ báo khi cần.

## Việc tiếp theo
1. **Danh sách sản phẩm loại trừ (chưa có thông tin)**: người dùng chưa đưa danh sách sản
   phẩm không được dùng khi tạo đơn. Code đã có bảng `exclusions` + lý do `excluded` (đọc từ
   sheet `sheets.exclusions_id`), nhưng chưa có dữ liệu thật và chưa có màn quản lý. Hỏi
   người dùng: danh sách ở đâu, theo sản phẩm bachoavanlieu hay vanlieu165, ai sửa.
2. **Tự động chọn sản phẩm cho đơn theo rule (chưa có)**: sale đặt ra các rule, xếp thứ tự
   từ trên xuống; với mỗi dòng, rule **đầu tiên khớp** được dùng. Ví dụ người dùng đưa:
   - Rule 1: khớp đơn gốc trên bachoavanlieu (cách đang làm: ghép theo số tiền + giờ, chép
     món qua bảng ánh xạ).
   - Rule 2: ghép theo tên và số tiền (mapping).
   - …
   - Rule mặc định: chọn sản phẩm vanlieu165 **còn tồn**, **không thuộc danh sách loại
     trừ**, sao cho **tổng tiền các sản phẩm chọn bằng số tiền còn thiếu** (bài toán chọn
     tổ hợp theo tổng tiền).
   Cần bàn với người dùng trước khi code: rule do sale sửa trên giao diện hay file cấu
   hình; "số tiền còn thiếu" = số tiền dòng − tổng món đã ghép được; rule mặc định ưu tiên
   gì khi nhiều tổ hợp khớp (ít món nhất? món tồn nhiều? món bán chạy?), có giới hạn số
   món/số lượng không; đơn tạo theo rule tự động có cần sale duyệt không. Phụ thuộc việc 1.
3. Đo tốc độ tool 2 sau #29; tạo thêm vài đơn thật (cả chuyển khoản lẫn tiền mặt) và
   kiểm tra trên vanlieu165.
4. Còn thiếu khác: nhật ký `audit_log`, màn danh sách loại trừ, chọn máy chủ luôn bật.

## Câu hỏi mở
- Máy nào làm máy chủ luôn bật?
- Đã chốt: không ghi mã đơn vào cột G (#28).

## Chuẩn bị của người dùng
- [x] Cài Claude Code CLI (Windows)
- [ ] Python 3.11+, Git for Windows, Node.js 20+ (cho frontend)
- [ ] Repo GitHub riêng tư `sapo-tool`
- [ ] Service account Google, share 2 sheet (Editor) → đường dẫn file JSON vào `.env`
- [ ] Hồ sơ Chrome riêng cho tool, đăng nhập 2 cửa hàng Sapo → đường dẫn vào `.env`
- [ ] Hủy đơn thử SON37332 trên vanlieu165

## Các giai đoạn
- [x] 0. Khảo sát API Sapo, sheet; thử ghép sao kê (75% khớp 1 đơn)
- [x] 1. Lõi + tool 1 + tool 2 chạy bằng lệnh, có dry-run, có test
- [ ] 2. Đồng bộ sản phẩm + bảng ánh xạ lần đầu + danh sách loại trừ chi tiết
- [ ] 3. Chạy thật 5–10 đơn → cả ngày
- [x] 4. Backend + giao diện chỉ xem (tổng quan, danh sách)
- [x] 5. Màn chi tiết: sửa ghép, chọn đơn gốc, Duyệt
- [ ] 6. Tài khoản sale, nhật ký, job nền tool 2, nút chạy tool
- [ ] 7. Triển khai trên máy chủ, truy cập cho sale

## Nhật ký
- 2026-12-11: người dùng thêm 2 việc: danh sách loại trừ (chưa có thông tin) và tự động
  chọn sản phẩm theo rule do sale đặt (xem Việc tiếp theo 1–2).
- 2026-12-11: **đơn thật đầu tiên tạo được** (cần variant đầy đủ + header X-Sapo-LocationId).
  Tool 2 bỏ bước tải lại cả danh mục, đọc giá/tồn từng món (#29): ~33 s → ~10 s/đơn. 131 test.
- 2026-12-11: đơn thật đầu tiên (dòng tiền mặt 107.000) → Sapo HTTP 500, không có đơn nào
  được tạo (đã kiểm tra). Sửa: gửi kèm variant đầy đủ như màn POS. Chờ thử lại 1 đơn.
- 2026-12-11: bán tiền mặt (#28): tab "Tiền mặt", tự nhập món, chọn phương thức thanh toán
  từng đơn; tìm sản phẩm ưu tiên khớp đầu từ. 129 test. Chưa thử với tab Tiền mặt thật.
- 2026-12-10: tách nút "Cập nhật sao kê" / "Tải đơn Sapo" / "Tải cả hai" (#27); stop.bat,
  restart.bat. 123 test.
- 2026-12-10: tool 2 (tạo đơn, ghi cột F, chống trùng) + nút Tạo đơn/Chạy thử + lọc cột F.
  120 test.
- 2026-12-10: backend API + giao diện (danh sách, chi tiết, bảng ánh xạ, đăng nhập); sửa
  của sale giữ qua lần tải sau (#25). 111 test.
- 2026-12-10: DB: WAL + chờ khóa; giữ 10 ngày dữ liệu ngày, ánh xạ giữ mãi + lịch sử
  ánh xạ, sao lưu hằng ngày, xuất/nhập ánh xạ (`python -m sapo_tool.maintenance`). Tạm
  dừng ghép món theo lô (người dùng sẽ báo khi cần).
- 2026-12-10: màn Bảng ánh xạ được duyệt; thêm trạng thái `hold`; Claude duyệt lô 2–4
  (84 món ghép, 66 hold).
- 2026-12-10: bảng ánh xạ: matcher + quy tắc tự nhận (#21), lô 1 Claude duyệt; quyết định
  màn Bảng ánh xạ cho sale (#22).
- 2026-12-10: bản phác giao diện 2 màn (danh sách sao kê, chi tiết dòng) – người dùng duyệt.
- 2026-12-10: bước 5–6 tool 1: catalog vanlieu165 (giá bán lẻ, tồn theo variant gốc),
  `tool1_prepare` (CLI + `prepare()` cho backend, `--dry-run`), trạng thái `manual`, lý do
  `source_returned`, nhớ link sheet theo ngày. Decisions #17–#20.
- 2026-12-08: khảo sát API sản phẩm/đơn 2 cửa hàng, bắt payload tạo đơn POS, đọc sheet.
- 2026-12-10: chốt quy trình 2 tool + người duyệt, giao diện React, cấu trúc repo.
- 2026-12-10: code bước 1–3 tool 1: config, money, timeutil, models, linker, validator,
  db, repo + test. `.env.example` bị chặn đọc → biến môi trường làm ở bước 4.
- 2026-12-10: trang đăng nhập Sapo chặn Chrome tự động → `--login` mở Chrome thường
  (người tự đăng nhập), tool dùng Chrome đã cài (`browser_channel: chrome`). Ping OK.
  Tải đơn 08-12 OK; khoản thanh toán chỉ tính `status = active`.
- 2026-12-10: code bước 4: sapo_client, source_orders, sheets, env (.env:
  SAPO_CHROME_PROFILE_DIR, GOOGLE_SERVICE_ACCOUNT_FILE, SAPO_DB_PATH). `--ping` chưa đăng
  nhập → báo hết phiên đúng.
- 2026-12-10: chốt chi tiết tool 1 (decisions #11–#16): khóa hash, so prepayment chuyển
  khoản, giá vanlieu165, giờ gần nhất, tải tăng dần, luồng Tải dữ liệu → chọn → Tạo đơn.

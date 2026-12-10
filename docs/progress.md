# Tiến độ

## Việc tiếp theo
Tool 1 chạy trọn bằng lệnh (88 test). Dry-run 10-12: 109 dòng, 96 làm tay (cột F),
13 cần xem (12 món chưa ghép, 1 không có đơn gốc); 71 món bachoavanlieu chưa có ánh xạ.
1. **Giai đoạn 2 – bảng ánh xạ món** (TẠM DỪNG theo yêu cầu, chờ người dùng báo): `python -m sapo_tool.mapping
   auto | worklist | apply | stats`. Hiện có 107 `auto` (Claude, lô 1–4) + 50 `rule`
   (decisions #21) + 83 `hold` (Claude không chắc: vị/loại không rõ, gói↔kg, giá lệch,
   không thấy bên 165 → để sale ghép trên màn Bảng ánh xạ; `hold` không dùng để tạo đơn
   và không hiện lại trong `worklist`). File quyết định ở `data/mapping/batch_00N.json`
   (`null` = hold). Lô 1–4 đã phủ hết món có ≥4 đơn và phần đầu món 3 đơn; tiếp: phần
   còn lại món 3 đơn, rồi 2 đơn. Màn Bảng ánh xạ đã duyệt (canvas màn 3). Sau đó: danh
   sách loại trừ → variant cụ thể.
2. **Giao diện cho sale: đã xong bản đầu** (backend FastAPI + React, decisions #25). Chạy
   thử trên bản sao DB thật bằng Playwright: đăng nhập, danh sách, chi tiết (chọn sản
   phẩm, sửa giá, bỏ sửa), Bảng ánh xạ (ghép, bỏ ghép). Chưa thử "Tải dữ liệu" thật qua
   giao diện. Việc người dùng cần làm: tạo tài khoản sale, chọn máy chạy máy chủ (README).
   Còn thiếu: nhật ký `audit_log` (hiện có `edited_by`, `approved_by`, `mapping_history`),
   màn danh sách loại trừ.
3. **Tool 2 đã code xong** (decisions #26, test với Sapo/sheet giả). **Chưa tạo đơn thật nào**:
   cần người dùng đồng ý rồi thử 1 đơn (Chạy thử trước), kiểm tra trên vanlieu165: thuế,
   tổng, ghi chú `[SK …]`, cột F; nếu Sapo đòi object `variant` thì bật `tool2.send_variant`.
   Lọc theo cột F trên màn danh sách đã có.

Lưu ý khi làm giao diện: sửa ở màn chi tiết chỉ cho đơn đó (decisions #22) → cần cờ
`edited` trên `queue_orders` để lần "Tải dữ liệu" sau không tính lại và xóa chỉnh sửa.

## Câu hỏi mở
- Máy nào làm máy chủ luôn bật?
- Cột G/H/I trên sheet sao kê có được dùng để ghi mã đơn không?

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

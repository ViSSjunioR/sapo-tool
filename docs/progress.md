# Tiến độ

## Đang ở đâu (cuối ngày 11-12-2026, phiên 2)
App chạy được cho sale: `npm start` / `restart.bat` / `stop.bat` (README). 160 test, ruff sạch.
- **Tool 1**: 3 nút "Cập nhật sao kê" / "Tải đơn Sapo" / "Tải cả hai" (#27); tab **"Tiền mặt"**
  (#28). Đọc lại danh sách loại trừ mỗi lần chạy (#30).
- **Tool 2**: chạy thật được (đơn thật đầu tiên 11-12). Đọc giá/tồn từng món (#29); đọc lại
  danh sách loại trừ trước khi tạo (#30). Chưa đo lại tốc độ trên Sapo thật.
- **Danh sách loại trừ (#30)**: chạy với sheet thật "Sp Exclude Order" (đã share). Tab mới
  "Danh sách loại trừ": **70 dòng** Claude dựng từ 3 mô tả ở Sheet1 (sữa ADM 32, nước La Vie
  22, bánh hộp sắt 16: Challot hộp thiếc, Danisa, Richy HT), người dùng đã duyệt; khớp đủ 70
  sản phẩm vanlieu165. Sheet1 giữ nguyên. Màn **Loại trừ** (`/loai-tru`) thêm/xóa ghi thẳng sheet.
- **Tự động điền (#31)**: `config/autofill_rules.yaml` (theo đơn gốc → đủ số tiền theo nhóm
  giá, mỗi sản phẩm 1 cái, từ nhóm cao xuống). Nút ở màn chi tiết, nhãn quy tắc trên món thêm,
  nút **Tạo đơn** ở màn chi tiết. Bỏ món chưa ghép / loại trừ / hết tồn ra khỏi đơn (tự động
  hoặc "Bỏ khỏi đơn"); không dùng đơn gốc đã trả hàng. Người dùng đã dùng thử trên dòng thật
  ngày 11-12 và **thấy tạm ổn**; hết phiên Sapo có nút "Đăng nhập Sapo".
- Mapping: 107 auto + 50 rule + 83 hold; **tạm dừng**, người dùng sẽ báo khi cần.

## Việc tiếp theo
1. Theo dõi khi sale dùng "Tự động điền" hằng ngày; chỉnh nhóm giá / thêm món không muốn
   dùng vào loại trừ nếu cần (món rẻ hay bị dùng để bù lẻ: kẹo Sour Belt 2k,
   Chén sứ 1k, bút bi 4k).
2. Quy tắc mới từ phía sale: người dùng sẽ gửi sau (ví dụ "ghép theo tên và số tiền" chỉ là ví
   dụ, bỏ qua).
3. Đo tốc độ tool 2 sau #29; tạo thêm vài đơn thật (cả chuyển khoản lẫn tiền mặt).
4. Còn thiếu khác: nhật ký `audit_log`, chọn máy chủ luôn bật.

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
- 2026-12-11: nhiều máy cùng chạy (#33): bảng ánh xạ dùng chung qua tab "Bảng ánh xạ" sheet
  master (đã đẩy 1.518 dòng lên), tool 2 giữ chỗ cột G + tìm đơn trên Sapo trước khi tạo,
  `update.bat`. Màn chi tiết: "+ Thêm sản phẩm" cho đơn theo đơn gốc. Kho code chung:
  github.com/ViSSjunioR/sapo-tool (private, 12-12-2026).
- 2026-12-11: ghép 1 món bachoavanlieu với nhiều món vanlieu165 (#32): checkbox ở màn Bảng
  ánh xạ, tool chọn món đủ tồn/nhiều tồn nhất; xuất/nhập ánh xạ giữ nhóm.
- 2026-12-11: Claude duyệt hết món chưa ghép của 1.719 đơn gốc đã lưu (17 lô): bảng ánh xạ
  auto 629 / rule 56 / hold 833. Dòng hàng đơn CK đã ghép 37% → 49%, đơn ghép đủ 9% → 15%.
  Phần còn lại chủ yếu là `hold` (đuôi dài: hàng vanlieu165 không bán — thuốc lá, thạch Long
  Hải, bánh mì Tâm Long, đồ chơi, văn phòng phẩm…, hoặc khác cỡ/vị) — sale ghép tay nếu có.
- 2026-12-11: Tự động điền đổi sản phẩm giữa các đơn (ưu tiên món ít dùng 7 ngày, ngẫu nhiên
  khi ngang nhau). Mô phỏng 13 dòng ngày 11-12: chỉ còn món bù lẻ 1–2k lặp lại. 160 test.
- 2026-12-11: Tự động điền không còn từ chối khi đơn có món chưa ghép/loại trừ: bỏ các món
  đó ra khỏi đơn (hiện ở mục "Không đưa vào đơn") rồi điền phần thiếu. Dòng queue lưu vị trí
  món theo đơn gốc. 156 test.
- 2026-12-11: hết phiên Sapo → thông báo lỗi có nút **"Đăng nhập Sapo"** (mở Chrome hồ sơ tool
  trên máy chạy app; trong lúc cửa sổ mở không chạy job Sapo). 156 test.
- 2026-12-11 (phiên 2): danh sách loại trừ theo tên + đơn vị, sheet master + màn Loại trừ
  (#30); nút Tự động điền theo `config/autofill_rules.yaml` + nút Tạo đơn ở màn chi tiết (#31).
  Sau đó: chọn món theo nhóm giá từ cao xuống, mỗi sản phẩm 1 cái; ghi 70 dòng loại trừ
  vào sheet thật. 154 test.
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

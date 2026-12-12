# Quyết định đã chốt

Thêm quyết định mới ở cuối, kèm ngày. Không xóa quyết định cũ; nếu thay đổi, ghi
"thay cho #N".

1. **(2026-12-08) Đơn vanlieu165 bám món thật của đơn gốc bachoavanlieu.** Món được ghép
   sang đúng sản phẩm tương ứng trên vanlieu165 (tên có thể khác nhau). Tool không thêm
   hay thay món để tổng tiền khớp sao kê.
2. **(2026-12-08) Dòng không đạt → `needs_review`, không tự tạo.** Các lý do: không tìm
   thấy đơn gốc; nhiều đơn gốc cùng khớp; món chưa ghép được; món thuộc danh sách loại
   trừ; món không đủ tồn; tổng lệch số tiền sao kê.
3. **(2026-12-08) Món loại trừ không bao giờ xuất hiện trong đơn tạo ra.** Danh sách loại
   trừ (Google Sheet, mô tả theo nhóm) được đổi thành danh sách variant cụ thể, người dùng
   duyệt, lưu trong DB.
4. **(2026-12-08) Không dùng API key Anthropic.** Ghép tên theo nghĩa: rapidfuzz lọc
   ứng viên → Claude (phiên Claude Code) chọn → lưu bảng ánh xạ. Chạy hằng ngày chỉ tra
   bảng ánh xạ; tên mới đưa ra để ghép bổ sung.
5. **(2026-12-08) Không ghép sản phẩm bằng SKU/barcode.** SKU "PVN…" hai cửa hàng không
   cùng nghĩa; barcode vanlieu165 là mã nội bộ. Ghép theo tên + đơn vị (packsize) + giá.
6. **(2026-12-08) Ghép sao kê ↔ đơn gốc**: chỉ đơn có phương thức chuyển khoản, cùng số
   tiền, tạo trong khoảng [giờ tiền về − 60 phút, giờ tiền về + 10 phút], chưa từng được
   ghép. Thử 52 dòng: 75% khớp đúng 1 đơn.
7. **(2026-12-10) Chỉ tool 2 gọi API tạo đơn.** Tool 1 chỉ chuẩn bị + đánh giá.
   Tool 2 luôn kiểm tra lại (tổng = sao kê, không món loại trừ, đủ tồn) trước khi tạo.
8. **(2026-12-10) Chống tạo trùng**: ghi mã dòng sao kê vào `note` của đơn; trước khi
   tạo, tìm đơn theo mã đó trên vanlieu165. Trạng thái `creating` được ghi trước khi gọi API.
9. **(2026-12-10) Có giao diện web cho sale** (FastAPI + React). Hàng chờ lưu SQLite thay vì
   Google Sheets; sheet sao kê vẫn là nguồn vào và nhận trạng thái ở cột F.
10. **(2026-12-10) Chạy trên một máy chủ luôn bật, đã đăng nhập Sapo.** Sale truy cập qua
    mạng nội bộ; truy cập từ xa thì qua Tailscale/Cloudflare Tunnel + đăng nhập.
    Không mở thẳng ra internet.
11. **(2026-12-10) Khóa dòng sao kê = hash(giờ, số tiền, nội dung).** Không dùng STT vì
    sheet có thể được dán tiếp/sắp xếp lại. Số dòng (row) chỉ lưu để ghi ngược cột F.
    Mã ghi vào `note` đơn (#8) là hash rút gọn.
12. **(2026-12-10) Số tiền sao kê so với tổng `prepayments` chuyển khoản của đơn gốc**
    (không so `order.total`). Đơn trả một phần tiền mặt + một phần chuyển khoản vẫn ghép
    được theo phần chuyển khoản. (Làm rõ #6.)
13. **(2026-12-10) Giá món trên đơn vanlieu165 = giá bán lẻ vanlieu165** (price list
    2374621), tạm thời. Tổng đơn khác số tiền sao kê → `needs_review: amount_mismatch`
    để sale kiểm tra và sửa.
14. **(2026-12-10) Nhiều ứng viên → chọn theo giờ gần nhất** (thay cho lý do "nhiều đơn
    gốc cùng khớp" ở #2). Ghép toàn cục: xếp mọi cặp (dòng sao kê, đơn gốc) hợp lệ theo
    |Δt| tăng dần, gán lần lượt, mỗi đơn gốc/dòng dùng một lần. Các ứng viên khác vẫn lưu
    để sale đổi. Chỉ khi |Δt| bằng nhau tuyệt đối mới `needs_review: multiple_sources`.
15. **(2026-12-10) Tải dữ liệu tăng dần, 2–3 lần/ngày.** Mỗi lần "Tải dữ liệu" lấy đơn
    gốc từ mốc lần trước (lùi 15 phút chồng lấn) đến hiện tại, lưu vào DB; đọc lại toàn
    bộ sao kê trong ngày. Ghép chạy trên mọi dòng sao kê chưa có đơn với mọi đơn gốc đã
    lưu chưa được ghép, nên dòng `no_source` ở lần trước được thử lại ở lần sau.
16. **(2026-12-10) Luồng giao diện: Tải dữ liệu → danh sách → người dùng chọn dòng để tạo
    đơn.** Không còn tool 2 tự chạy theo lịch (thay cho "job nền tool 2 mỗi N phút" ở
    kiến trúc). Chỉ chọn được dòng `ready`/`approved`. Tải lỗi hoặc không có dữ liệu
    (không đọc được sheet, hết phiên Sapo, không có dòng tiền vào) → báo rõ cho người
    dùng, không ghi gì.
17. **(2026-12-10) Giao diện hiển thị mọi dòng sao kê** kèm thông tin và trạng thái. Dòng
    có cột F = "Đã tạo"/"Đang tạo" (người làm tay) → trạng thái `manual`, không chọn được,
    không tạo; vẫn tham gia ghép để đơn gốc của nó không bị gán cho dòng khác.
18. **(2026-12-10) Cột F là dropdown đúng 3 giá trị**: "Chưa tạo", "Đang tạo", "Đã tạo".
    Tool 2 chỉ ghi các giá trị này; lỗi / cần xem chỉ hiện trên web.
19. **(2026-12-10) Mỗi ngày một file sao kê, cập nhật nhiều lần trong ngày.** Người dùng
    dán link sheet của ngày trước khi bấm "Tải dữ liệu"; tool nhớ link cuối của mỗi ngày.
20. **(2026-12-10) Đơn gốc đã trả hàng** (`return_status` ≠ `unreturned`) →
    `needs_review: source_returned`.
21. **(2026-12-10) Tự nhận ánh xạ khi rất chắc** (bổ sung cho #4): ứng viên đứng đầu được
    lưu `status = rule` nếu tên gần (token_set ≥ 85), mọi từ nội dung của tên
    bachoavanlieu có trong tên vanlieu165, cùng dung tích/khối lượng (khi tên có), cùng
    đơn vị bao bì, giá lệch ≤ 10%, hơn ứng viên khác loại ≥ 8 điểm, không phải hàng
    combo/KM. Trùng tin đăng → chọn cái còn tồn. Thử trên 40 món Claude đã duyệt: không sai
    món nào; 53/1.361 món đạt (1 cặp combo bị loại sau kiểm tra tay). Phần còn lại: Claude
    duyệt theo lô (`auto`) và sale ghép trên màn Bảng ánh xạ (`confirmed`).
22. **(2026-12-10) Sale ghép món trên màn "Bảng ánh xạ" riêng**: hai cột trái/phải
    (bachoavanlieu / vanlieu165), tìm kiếm ở cả hai bên, bấm "Ghép" → lưu `confirmed`.
    Đổi sản phẩm hay giá ở màn chi tiết đơn **chỉ áp dụng cho đơn đó**, không ghi vào bảng
    ánh xạ (thay cho ý "lưu lựa chọn của sale khi duyệt" đã bàn).

## 23. Trạng thái `hold` cho món Claude chưa chắc
Khi duyệt theo lô, món Claude không chắc (vị/loại không rõ, gói↔kg, giá lệch nhiều, không
thấy bên vanlieu165) được lưu `hold` thay vì đoán. `hold` không dùng để tạo đơn (đơn vẫn
vào "cần xem") và không hiện lại trong worklist của Claude; trên màn Bảng ánh xạ nó hiện
như "Chưa ghép" để sale quyết định. **Lý do:** ghép sai nguy hiểm hơn để trống; tránh
Claude xem lại cùng món ở mỗi lô.

## 24. Lưu giữ dữ liệu
Sao kê, đơn gốc, hàng chờ, mốc tải, lịch sử chạy: chỉ giữ **10 ngày** gần nhất (theo ngày
VN, tính cả hôm nay; `storage.keep_days`). Bảng ánh xạ, lịch sử ánh xạ, danh sách loại trừ:
**giữ mãi**. Mỗi lần tool 1 chạy thật: sao lưu cả DB (1 bản/ngày, giữ 30 bản) rồi mới xóa
dữ liệu cũ. Có lệnh xuất/nhập bảng ánh xạ ra JSON để giữ bản ở nơi khác. **Lý do:**
người dùng chỉ cần tra đơn trong vài ngày; bảng ánh xạ là dữ liệu duy nhất do người làm
ra, mất là phải ghép lại từ đầu. SQLite đủ dùng lâu dài (DB ổn định khoảng 10–20 MB).

## 25. Sửa trên màn chi tiết được giữ khi tải lại
Sale đổi đơn gốc, đổi sản phẩm hoặc giá của một món trên màn chi tiết: lưu vào
`queue_orders.overrides`, chỉ cho đơn đó (không vào bảng ánh xạ, #22). Tool 1 chạy lại thì
giữ đơn gốc sale đã chọn (nếu đơn đó chưa bị dòng đã duyệt khác dùng) và áp lại các sửa
món/giá. Đổi đơn gốc thì bỏ các sửa món/giá cũ (vị trí món thuộc đơn cũ). Duyệt chỉ được
khi đánh giá lại không còn lý do nào (tổng khớp đúng, đủ ghép, đủ tồn theo danh mục cache);
tool 2 kiểm tra lại trước khi tạo. Ghép món trên màn Bảng ánh xạ thì tính lại ngay các dòng
đang mở có món đó. **Lý do:** "Tải dữ liệu" chạy nhiều lần mỗi ngày, không được xóa công
sức của sale.

## 26. Tool 2: kiểm tra lại, ghi cột F, chống tạo trùng
Sale chọn dòng (Sẵn sàng / Đã duyệt / Lỗi) rồi bấm Tạo đơn (hoặc Chạy thử). Mỗi dòng, theo
giờ: (1) đọc lại sheet – dòng phải còn, cột F đã "Đang tạo"/"Đã tạo" thì coi là làm tay,
không tạo; (2) đánh giá lại với giá/tồn vanlieu165 đọc mới từng món (#29),
trừ phần tồn các đơn trước trong cùng lượt đã dùng; không hợp lệ thì về Cần xem; (3) lưu
`creating` + giờ gửi, cột F "Đang tạo", gửi API đúng **một lần**, rồi `created` + mã đơn,
cột F "Đã tạo". Sapo từ chối → `error`, cột F về "Chưa tạo". Lỗi mạng/5xx (không rõ đã tạo
chưa) → `error`, dừng lượt; lần tạo lại sẽ tìm đơn trên vanlieu165 có `[SK <mã dòng>]` trong
ghi chú trước khi gửi. Hết phiên Sapo → dừng, dòng trở lại trạng thái cũ. Ghi sheet lỗi
không làm mất đơn đã tạo (ghi chú lỗi trên dòng). Ghi mã đơn vào cột G và gửi kèm object
`variant` là tùy chọn (`tool2.write_order_code`, `tool2.send_variant`), mặc định tắt.

## 27. Tách "Cập nhật sao kê" và "Tải đơn Sapo"
Đọc sheet nhanh (1 lần gọi Google), còn tải đơn bachoavanlieu chậm (Sapo ~1 request/giây,
mở trình duyệt nền). Nên tool 1 có 3 chế độ: `sheet` chỉ đọc sheet rồi ghép với đơn gốc đã
lưu (không gọi Sapo, dùng danh mục vanlieu165 đã lưu dù cũ); `orders` chỉ tải đơn gốc mới
(và danh mục nếu cũ) rồi ghép với sao kê đã lưu (bỏ dòng đã xóa khỏi sheet ở lần đọc trước,
không đổi giờ đọc sheet); `all` làm cả hai. Giao diện có 3 nút tương ứng; "Tải đơn Sapo" chỉ
bấm được khi ngày đó đã đọc sheet.

## 28. Bán tiền mặt ở chợ: tab "Tiền mặt", tự nhập món, phương thức thanh toán
Đơn bán tiền mặt ở chợ không có trong sao kê, nên ghi vào tab **"Tiền mặt"** trong cùng
file sao kê của ngày, cột giống tab sao kê (B giờ, C ghi chú, E số tiền, F trạng thái).
Giờ ghi tay không chính xác: nhận "dd-mm-yyyy hh:mm:ss", chỉ "9:30" / "14h", hoặc để
trống. Vì vậy dòng tiền mặt **không ghép tự động**: luôn "Cần xem", tool gợi ý đơn
bachoavanlieu trong ngày có phần không phải chuyển khoản (`total - transfer_amount`) bằng
số tiền; sale chọn đơn, hoặc **tự nhập món** (chọn sản phẩm vanlieu165, số lượng, giá) khi
đơn chưa có trên bachoavanlieu. Tự nhập món dùng được cho mọi dòng; bỏ tự nhập thì quay về
đơn gốc trước đó. Khóa dòng tiền mặt có tiền tố riêng, không trùng dòng chuyển khoản.
**Phương thức thanh toán** chọn theo từng đơn (cột "Thanh toán" ở danh sách và ở màn chi
tiết), mặc định Chuyển khoản cho tab sao kê, Tiền mặt (3661212) cho tab Tiền mặt; danh sách
cho chọn nằm trong `stores.target.payment_methods`. Lựa chọn giữ qua các lần cập nhật và
khi sửa món. Tool 2 ghi cột F vào đúng tab của dòng. Không ghi mã đơn vào cột G.

## 29. Tool 2 đọc giá/tồn từng món thay vì tải lại cả danh mục
Tải lại cả danh mục vanlieu165 (~6.200 sản phẩm, 25 trang, ~25 giây) trước mỗi lượt tạo đơn
là thừa: để Sapo nhận đơn, tool đã phải đọc `GET /admin/variants/{id}.json` của từng món, và
response đó có sẵn giá và tồn mới nhất. Nay với mỗi dòng: đọc các món của đơn (và thùng gốc
nếu món tính theo quy cách), đánh giá lại bằng giá/tồn đó, trừ phần tồn các đơn trước trong
cùng lượt đã dùng. Không đủ tồn → không tạo, về Cần xem, ghi "Lúc tạo đơn: Có món không đủ
tồn (<tên>: cần X, còn Y)" (hiện ở cột Ghi chú và màn chi tiết). Giá/tồn đọc được ghi lại
vào danh mục đã lưu để màn hình hiện số mới. Màn hình vẫn dùng danh mục đã lưu nên tồn có
thể cũ; không sao vì tool 2 luôn kiểm tra lại. Danh mục chỉ tải cả khi chưa có.

## 30. Danh sách loại trừ: sheet master, phân biệt theo tên + đơn vị (thay cho #3 phần "đổi thành variant")
Danh sách loại trừ là tab **"Danh sách loại trừ"** (`sheets.exclusions_tab`) trong file sheet
master `sheets.exclusions_id`, cột: No, SKU, Tên sản phẩm, Đơn vị, Lý do (không bắt buộc),
Người thêm (mặc định "tool"), Ngày thêm. Tool tìm cột theo tiêu đề nên đổi thứ tự cột vẫn
được; các tab khác của file (mô tả chung chung) không bị đụng tới. Một sản phẩm vanlieu165 bị
loại khi **tên + đơn vị** trùng một dòng (không phân biệt hoa thường, khoảng trắng thừa);
cùng tên khác đơn vị là sản phẩm khác. **Lý do:** khi in hóa đơn hay chuyển cho đơn vị khác
chỉ có 2 thông tin này để xác định sản phẩm. Sheet là nguồn chính: màn "Loại trừ" thêm
(chọn từ danh mục vanlieu165) / xóa thì ghi sheet trước rồi đọc lại; tool 1 và tool 2 đọc lại
sheet mỗi lần chạy (đọc lỗi → dùng bản đã lưu, báo "Lưu ý"). Sau mỗi thay đổi, các dòng đang
mở (Sẵn sàng / Cần xem) được đánh giá lại ngay. Không còn loại trừ theo món bachoavanlieu.

## 31. Nút "Tự động điền" theo quy tắc trong file cấu hình (bổ sung #1)
Quy tắc nằm ở `config/autofill_rules.yaml` (có trong git): thứ tự, bật/tắt, tham số. Mỗi
**loại** quy tắc là code có test (ghép theo khớp, không theo nghĩa); muốn thêm loại mới thì
sale mô tả, Claude phân tích và viết thêm. Không có màn sửa quy tắc. Bấm "Tự động điền" ở màn
chi tiết: **giữ các món đang có**, còn thiếu tiền thì dùng quy tắc đầu tiên làm được việc, rồi
xét tiếp phần còn thiếu với các quy tắc sau. Món thêm vào đơn có đơn gốc lưu ở
`overrides.extra` (giữ qua các lần tải lại, xóa/sửa được); đơn không có đơn gốc thành "tự nhập
món" (bấm "Bỏ tự nhập" để quay lại). Mỗi món ghi quy tắc đã thêm nó. Quy tắc mặc định
`fill_amount`: sản phẩm vanlieu165 còn tồn (trừ phần đơn đã dùng), không bị loại trừ, giá chia
hết `price_step`, **mỗi sản phẩm lấy 1 cái, dùng nhiều sản phẩm khác nhau** (vd. 200k = A 50k
+ B 60k + C 39k + D 51k, không phải 4 × A). Cách chọn (`strategy: bands`, 11-12): chia sản phẩm
theo **nhóm giá** <50k, 50–100k, 100–200k, 200–300k, 300–400k, ≥400k (`price_bands`); lấy từ nhóm
cao nhất còn vừa số tiền còn lại, các món sau ở cùng nhóm hoặc thấp hơn, món cuối bù đúng số
tiền; trong một nhóm: **sản phẩm ít được thêm vào đơn khác trong 7 ngày trước** (tự điền hoặc
tự nhập, `variety`/`recent_days`), ngang nhau thì bốc ngẫu nhiên có trọng số theo log(tồn), để
các đơn không lặp lại cùng sản phẩm (11-12: đơn nào cũng Bia Saigon, Trà xanh…); không dồn cả số tiền vào 1 sản phẩm nếu còn cách
khác. Không ghép đúng được bằng cách đó → cách dự phòng: ít dòng nhất, mỗi sản phẩm 1 cái
trước, rồi mới cho nhiều cái một sản phẩm. **Không giới hạn số món/số lượng**. Không có tổ hợp khớp đúng → chọn tổng **gần nhất**; đơn vẫn báo
"Tổng đơn lệch" nên không duyệt/tạo được cho tới khi sale sửa tay. Món chưa ghép / bị loại
trừ / **hết tồn** được **bỏ ra khỏi đơn** trước khi điền; sale cũng bỏ tay được từng món đơn gốc
("Bỏ khỏi đơn") (`overrides.dropped`, vị trí trong đơn gốc; vẫn hiện
ở màn chi tiết mục "Không đưa vào đơn", bấm "đưa lại vào đơn" được). Đơn gốc đã trả hàng (#20)
không được dùng: quy tắc theo đơn gốc bỏ qua nó; dòng đang gắn với nó thì chuyển sang tự nhập
món và điền mới toàn bộ. Tool 1 vẫn không tự thêm món (#1); chỉ thêm khi sale bấm, và
sale xem lại rồi mới bấm **Tạo đơn** (nút mới ở màn chi tiết: duyệt nếu cần rồi chạy tool 2
cho đúng dòng đó).

## 32. Một món bachoavanlieu ghép với nhiều món vanlieu165 (bổ sung #21, #22)
bachoavanlieu bán gộp (vd. "Thạch Long Hải cốc"), vanlieu165 chia theo màu/vị. Ở màn
Bảng ánh xạ sale tích nhiều ô; điều kiện: cùng món, cùng đơn vị (màn hình nhắc nếu khác đơn
vị); giá được khác nhau — mỗi món lấy giá riêng của nó, lệch tiền thì đơn cần xem như thường.
Lưu ở `name_mappings.target_ids` (món đầu = `target_variant_id`; ghép 1-1 để trống). Khi
tạo/kiểm tra đơn, mỗi dòng chọn 1 món trong nhóm: món tồn kho đủ cho số lượng, nhiều tồn nhất;
không món nào đủ thì lấy món nhiều tồn nhất và báo hết hàng. Chọn cố định (không ngẫu nhiên)
để kiểm tra lại cho cùng kết quả. Không chia một dòng ra nhiều màu; sale đổi màu cho từng đơn
ở màn chi tiết như cũ.

## 33. Mỗi sale tự chạy tool trên máy mình (bổ sung #7, #8, #22)
Chọn ngày 11-12-2026 thay cho một máy chủ chung (máy cửa hàng không bật cả ngày, chưa thuê
VPS). Mỗi máy một SQLite riêng; dùng chung qua Google Sheet:
- **Bảng ánh xạ**: tab "Bảng ánh xạ" của file `sheets.mappings_id` (12-12-2026: chủ chọn
  dùng chung file loại trừ, tab riêng; đổi file chỉ cần sửa cấu hình), một dòng một
  món bachoavanlieu (mã, tên, mã vanlieu165 – nhiều mã cách dấu phẩy theo #32, trạng thái,
  người ghép, lúc UTC). Ghép/bỏ ghép trên màn hình ghi lên sheet ngay (bỏ ghép: ghi sheet
  trước, lỗi thì không bỏ); tool 1 và nút "Đồng bộ với sheet" gộp hai chiều: quyết định của
  người (confirmed, no_match, removed) thắng của máy (rule, auto, hold), cùng loại thì cái
  mới hơn thắng. Bỏ ghép lưu thành dòng `removed` để máy khác cũng bỏ.
- **Chống tạo trùng đơn**: tool 2 giữ chỗ trước khi tạo – cột F "Đang tạo" + "Giữ chỗ:
  người@máy #mã" ở cột `tool2.claim_column` (G), chờ `claim_wait_seconds` (3 giây), đọc
  lại; khác mã của mình → máy khác đang tạo, bỏ qua (`manual`). Rồi tìm trên vanlieu165
  đơn có mã dòng trong ghi chú (máy khác đã tạo) trước khi tạo. Không giữ chỗ được trên
  sheet → không tạo. Tạo xong cột G được xóa (hoặc ghi mã đơn nếu `write_order_code`).
- Phần duyệt/sửa của từng đơn vẫn chỉ nằm trên máy người làm: sale chia việc (theo ca /
  khoảng giờ), mỗi dòng sao kê một người xử lý.
- Mọi máy phải bật `claim_column` (mặc định G trong settings.example.yaml); cập nhật code
  bằng `update.bat` (cần kho git chung).

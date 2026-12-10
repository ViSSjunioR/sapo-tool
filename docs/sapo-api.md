# Sapo v2 – API nội bộ

Không có tài liệu chính thức (gói v2). Xác thực bằng cookie trình duyệt: gọi API từ
trong phiên Playwright dùng hồ sơ Chrome đã đăng nhập (`context.request` hoặc
`page.evaluate(fetch)`), không trích xuất cookie ra file.

Hai cửa hàng: `https://bachoavanlieu.mysapogo.com`, `https://vanlieu165.mysapogo.com`.
Khảo sát ngày 2026-12-08.

## Sản phẩm (cả hai cửa hàng)
`GET /admin/variants.json?page=N&limit=250` (tối đa 250/trang; `metadata.total`).
Tìm kiếm: thêm `&query=<tên hoặc mã>`. (`/admin/products.json` cũng có, lồng variants.)

Trường dùng: `id`, `product_id`, `name`, `product_name`, `sku`, `barcode`, `unit`,
`variant_retail_price`, `variant_prices[]`, `packsize`, `packsize_quantity`,
`packsize_root_id`, `output_vat_id`, `output_vat_rate`, `output_vat_invoice_tax_name`,
`sellable`, `status`, `inventories[].{location_id, on_hand, available}`.

| | bachoavanlieu | vanlieu165 |
|---|---|---|
| Số variant | ~28.751 | ~6.164 |
| Chi nhánh | 53999, 789781 | 785056 |
| Barcode | EAN thật | mã nội bộ (= SKU) |

SKU dạng "PVN…" hai bên KHÔNG cùng nghĩa → không dùng để ghép.

## Đơn hàng (bachoavanlieu)
`GET /admin/orders.json?page=N&limit=250&created_on_min=<ISO Z>&created_on_max=<ISO Z>`
Ngày VN D = `D-1T17:00:00Z` → `DT16:59:59Z`. ~700–780 đơn/ngày.

Trường dùng: `id`, `code`, `created_on`, `status` (bỏ `cancelled`), `total`,
`customer_data`, `prepayments[].{payment_method_id, amount}`,
`order_line_items[].{variant_id, product_name, variant_name, unit, quantity, price,
line_amount, is_packsize, pack_size_quantity, discount_amount, tax_rate}`.

Kiểm chứng ngày 2026-12-08 (777 đơn, gọi qua `context.request` trong hồ sơ Chrome thật):
- `status`: `completed` (775), `cancelled` (2). `return_status`: `unreturned` | `partial` |
  `returned`.
- `prepayments[]` có thêm `status` (`active`; đơn hủy có thể khác), `type` (`normal`),
  `paid_on`, `returned_amount`. Với chuyển khoản `paid_on` = `created_on` → không giúp ghép.
  Tiền mặt: `paid_amount` > `amount` (khách đưa dư, có tiền thối).
- Tổng `prepayments.amount` = `total` ở mọi đơn chưa hủy. 49 đơn trả 2 phương thức.
- Số tiền, số lượng là float; 11/2952 dòng có số lượng lẻ (cân ký). 1 dòng `variant_id` null
  (món tùy chọn). 583 dòng `is_packsize`.
- Mã chuyển khoản gặp trong ngày: 3666001 (157 khoản), 203194 (118).

Phương thức thanh toán: `GET /admin/payment_methods.json`.
Tính là chuyển khoản: 203194 Chuyển khoản, 3666001 Chuyển khoản Cty, 1813364 VNPAY-QR,
2914874 QRPay 365, 3347565 / 3347566 Techcombank VietQR.
Không tính: 203193 Tiền mặt, 203195 COD, 203196 Thanh toán bằng điểm, 1830326 Thẻ, ví sàn.

Phương thức thanh toán vanlieu165 (đọc 11-12-2026): 3661212 Tiền mặt (type cash),
3661213 Chuyển khoản (transfer), 3661216 Quẹt thẻ (mpos), 3661214 COD, 3661215 Thanh toán
bằng điểm. Response: `{"payment_methods": [{id, name, type, status, ...}], "metadata"}`.

## Tạo đơn POS (vanlieu165)
Lần tạo thật đầu tiên (11-12-2026) gửi dòng KHÔNG kèm `variant` → **HTTP 500**, không tạo đơn
nào. Từ đó tool 2 lấy `GET /admin/variants/{id}.json` (trả `{"variant": {...}}`, đúng các
trường màn POS gửi) cho từng món ngay trước khi tạo và gửi kèm (`tool2.send_variant: true`),
`late_delivery_days: null`, thuế số nguyên. Lỗi lưu vào `data/logs/tool2-*.json`.
Lần 2 → HTTP 500 `"Truyền thiếu X-Sapo-LocationId trên header rồi"`: POST tạo đơn phải có
header **`X-Sapo-LocationId: <location_id>`** (785056). Tool 2 đã gửi header này.

`POST /admin/orders/pos.json`, body `{"order": {...}}`. Mẫu thật:
`tests/fixtures/pos_create_request.json`, `tests/fixtures/pos_create_response.json`.

Cấp đơn:
- `status: "fulfilled"`, `channel: "POS"`, `location_id: 785056`, `source_id: 8809632`
- `price_list_id: 2374621` (Giá bán lẻ), `assignee_id: 1279770`, `customer_id: null`
- `tax_treatment: "exclusive"` (Sapo lưu thành "inclusive"; tổng vẫn đúng)
- `note`, `tags: []`, `discount_items: []`, `operation_system: "web"`
- `prepayments: [{payment_method_id: 3661213, amount, paid_amount, returned_amount: 0,
  payment_method_name: "Chuyển khoản", operation_system: "web"}]`

Dòng món: `variant_id`, `product_id`, `quantity`, `price`, `tax_included: true`,
`tax_rate_override`, `tax_rate`, `tax_type_id` (= `output_vat_id`), `invoice_tax_name`,
`is_freeform: false`, `note: ""`, `discount_items: []`.
POS gửi kèm nguyên object `variant` trong mỗi dòng. **Chưa kiểm chứng** bản rút gọn
(không có `variant`) có được chấp nhận không → thử 1 đơn; nếu bị từ chối thì gửi kèm.

Response: `order.id`, `order.code` (SON…), `order.total`, `status: "completed"`,
`einvoice_status`, `create_invoice: false`. Luôn so `order.total` với số tiền sao kê.

Tìm đơn theo note (chống trùng): tool 2 không dùng `query` (chưa kiểm chứng) mà liệt kê
`GET /admin/orders.json?created_on_min=&created_on_max=` quanh giờ gửi và tìm `[SK <mã>]`
trong `note`. **Chưa thử trên vanlieu165**: kiểm chứng ở đơn thật đầu tiên.

Hủy đơn, hóa đơn điện tử: chưa khảo sát.

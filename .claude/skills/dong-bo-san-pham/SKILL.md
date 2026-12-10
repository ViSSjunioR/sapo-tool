---
name: dong-bo-san-pham
description: Đồng bộ danh mục sản phẩm 2 cửa hàng Sapo và ghép các tên sản phẩm mới vào bảng ánh xạ. Dùng khi người dùng nói "đồng bộ sản phẩm", "cập nhật bảng ánh xạ", "ghép tên mới".
---

# Đồng bộ sản phẩm

1. Chạy `python -m sapo_tool.catalog sync` để tải variants của bachoavanlieu và vanlieu165.
   Nếu lệnh báo hết phiên đăng nhập Sapo: dừng, báo người dùng mở hồ sơ Chrome của tool
   và đăng nhập lại, không thử cách khác.
2. Chạy `python -m sapo_tool.mapping pending --out data/pending_mappings.json`. File liệt kê
   các món nguồn chưa có ánh xạ, mỗi món kèm tối đa 10 ứng viên vanlieu165 (tên, đơn vị,
   packsize_quantity, giá, tồn).
3. Với từng món, chọn ứng viên là **cùng một sản phẩm**: cùng hãng, cùng loại/vị, cùng
   dung tích/khối lượng, cùng đơn vị bán (lốc ≠ hộp ≠ thùng). Giá chênh nhiều là dấu hiệu
   sai. Không có ứng viên đúng → chọn `none`. Không chắc → `confidence: low`.
   Không chọn sản phẩm "gần giống" để thay thế.
4. Ghi kết quả vào `data/mapping_decisions.json` theo định dạng
   `[{"source_variant_id", "target_variant_id" | null, "confidence": "high"|"low", "reason"}]`
   rồi chạy `python -m sapo_tool.mapping apply data/mapping_decisions.json`.
   `high` → lưu `auto`; `low` và `none` → chờ người dùng xác nhận trên giao diện.
5. Báo cáo ngắn: số món mới, số đã ghép chắc chắn, số cần xác nhận (liệt kê tên).

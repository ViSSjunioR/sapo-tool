---
name: chuan-bi-don
description: Chạy tool 1 – đọc sao kê và đơn bachoavanlieu của một ngày, ghép và đưa vào hàng chờ. Dùng khi người dùng nói "chuẩn bị đơn", "chạy tool 1", "ghép sao kê hôm nay".
---

# Chuẩn bị đơn (tool 1)

1. Xác định ngày (mặc định hôm nay, giờ VN) và file sao kê (hỏi link nếu mỗi ngày một file
   và người dùng chưa đưa).
2. Nếu lần đồng bộ sản phẩm gần nhất quá 1 ngày, chạy skill `dong-bo-san-pham` trước.
3. Chạy `python -m sapo_tool.tool1_prepare --date <YYYY-MM-DD> [--sheet <id>]`.
4. Đọc tóm tắt in ra và báo cáo: số dòng sao kê, `ready`, `needs_review` theo từng lý do,
   tổng tiền `ready` so với tổng sao kê.
5. Nếu có món chưa ghép tên, đề nghị chạy `dong-bo-san-pham` rồi chạy lại bước 3
   (tool 1 chạy lại an toàn, không nhân đôi hàng chờ).
6. Không tạo đơn ở bước này.

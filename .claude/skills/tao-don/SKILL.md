---
name: tao-don
description: Chạy tool 2 – tạo đơn POS trên vanlieu165 cho các đơn ready/approved trong hàng chờ. Dùng khi người dùng nói "tạo đơn", "chạy tool 2".
---

# Tạo đơn (tool 2)

1. Luôn chạy trước `python -m sapo_tool.tool2_create --dry-run` và báo: số đơn sẽ tạo,
   tổng tiền, các đơn bị loại ở bước kiểm tra lại và lý do.
2. Chỉ chạy thật (`python -m sapo_tool.tool2_create`) khi người dùng xác nhận trong
   cuộc trò chuyện này, sau khi đã thấy kết quả dry-run. Lần chạy thật đầu tiên của dự án:
   dùng `--limit 1`, kiểm tra đơn trên Sapo cùng người dùng rồi mới chạy tiếp.
3. Nếu gặp lỗi hết phiên, lỗi cấu trúc response, hoặc tổng tiền đơn tạo ra khác sao kê:
   tool tự dừng; báo người dùng, không chạy lại tự động.
4. Báo cáo: số đơn đã tạo (mã SON…), lỗi, đơn còn lại.

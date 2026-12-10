# sapo-tool

Tạo đơn POS Sapo vanlieu165 từ sao kê chuyển khoản, bám đơn gốc bachoavanlieu,
kèm giao diện web cho sale duyệt đơn cần xác nhận.

## Cài đặt trên một máy mới (Windows)
```powershell
git clone <repo> sapo-tool
cd sapo-tool
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
playwright install chromium
copy .env.example .env                       # sửa đường dẫn
copy config\settings.example.yaml config\settings.yaml
```
Hồ sơ Chrome của tool: lần đầu chạy lệnh đăng nhập (sẽ có), đăng nhập cả 2 cửa hàng Sapo.

## Làm việc với Claude Code
```powershell
cd sapo-tool
claude
```
Gõ "làm tiếp". Claude đọc `CLAUDE.md` và `docs/progress.md`.
Skill: "đồng bộ sản phẩm", "chuẩn bị đơn", "tạo đơn".

Tài liệu: `docs/architecture.md`, `docs/decisions.md`, `docs/sapo-api.md`.

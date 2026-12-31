# BẢN BÀN GIAO — Khách để lại số: ghi nhận, email, CRS, API (31/12/2026)
Trạng thái: PR nháp trên `claude/project-thread-h06dvv`, CHỜ anh Sơn duyệt. Chưa gộp, chưa nạp PC-02.
(Bản bàn giao cũ nằm trong Git. Tiến độ chính thức: `PROGRESS.md`, `MASTER_ROADMAP.md`.)

## Gốc lỗi
Lead chỉ được ghi khi tenant có `CRSSettings` bật, mà chỉ Django admin tạo được. Khách thuê không có
bản ghi đó nên mục "Khách để lại số" luôn trống.

## Trong PR
- Mọi số khách tự gõ đều được lưu (lưới an toàn chạy sau 180 giây), nút "Tìm số trong tin cũ" (90 ngày).
- Cài đặt → "Chuyển khách mới": email, webhook CRS riêng của khách, khóa API chỉ đọc `/api/v1/leads/`.
- Migration `crs/0003`. Bộ não: LEAD-1, LEAD-2.

## Khi nạp
1. Sao lưu DB, chạy `migrate`, dựng lại web/worker/beat (không đụng sidecar).
2. Webhook CRS cần `.env` có `CRS_INTEGRATION_ENABLED=true` (thêm dòng, không ghi đè .env).
3. Tenant Phan Quỳnh: bấm "Tìm số trong tin cũ", rồi bật email / CRS trong Cài đặt.

## Chờ anh
Công cụ AI của Phan Quỳnh là gì (đã làm theo hướng công cụ đó đọc lead từ Zalova).

# BẢN BÀN GIAO — Affiliate, dùng thử, tặng gói, sổ doanh thu (30/12/2026)
Trạng thái: PR nháp trên `claude/project-thread-u8h0sv`, CHỜ anh Sơn duyệt. Chưa gộp, chưa deploy.
(Bản bàn giao cũ nằm trong Git. Tiến độ chính thức: `PROGRESS.md`, `MASTER_ROADMAP.md`.)

## Anh Sơn chốt 30/12
Hoa hồng 10% tiền thực thu chưa VAT, mọi đơn trong 12 tháng đầu; chờ 14 ngày, chi ngày 15 tháng sau.
Giá đã gồm VAT (mã đang trừ `BILLING_VAT_PERCENT=10`). Dùng thử chỉnh được trong quản trị.
Số điện thoại bắt buộc khi đăng ký. Bật affiliate chỉ cần chủ ứng dụng xác nhận.

## Đã làm
- Một email / số điện thoại chỉ dùng thử một lần, kể cả sau khi xóa tài khoản (`TrialClaim`, chỉ lưu mã băm).
- Giới hạn đăng ký: 30 tài khoản/giờ toàn hệ thống, 3 tài khoản/IP công khai/24 giờ.
- Nâng gói giữa kỳ: ngày còn lại quy đổi theo giá. Một luật mua gói (`services.buy_state`).
- Sổ doanh thu (`RevenueEntry`), xác nhận chuyển khoản tay, ghi thu tay, ghi hoàn tiền, tặng/thu hồi gói (`PlanGrant`).
- Affiliate (`apps/affiliate`), tắt mặc định, bật ở Quản trị nền tảng › Thu tiền.
- Migration: billing 0003–0007 (có chép dữ liệu cũ vào `TrialClaim` và sổ doanh thu), affiliate 0001.

## Khi deploy
1. Sao lưu DB trước; chạy `migrate`.
2. Đặt `TRUSTED_PROXY_COUNT` đúng sau Cloudflare Tunnel, nếu không giới hạn theo IP không có tác dụng.
3. `ENCRYPTION_KEY` phải có (hồ sơ nhận tiền được mã hóa). Sửa `.env` bằng cách thêm, không ghi đè.

## Chưa làm
Link mời doanh nghiệp mới kèm sẵn gói tặng. Trang bán hàng aitangtoc.com chưa nhắc affiliate.

## Cần tránh
Không nhắc tên sản phẩm tham khảo trong mã/giao diện. Không bật affiliate hay thử tiền thật khi anh chưa đồng ý.

# BẢN BÀN GIAO — Tổng kiểm thử trước thương mại (24/12/2026)
Luồng nguồn: "Tổng kiểm thử ứng dụng trước khi thương mại" | Phiên bản: 1.0.0-rc1 | Trạng thái: PR nháp, CHỜ anh Sơn duyệt. Chưa gộp main, chưa nạp PC-02.
(Lịch sử bản bàn giao cũ nằm trong Git. Tiến độ chính thức: `PROGRESS.md`, `MASTER_ROADMAP.md`.)

## Đã xong
- 5 bài test trên bản cách ly, dữ liệu demo: khách mới tự đăng ký; chủ shop dùng hằng ngày; 5 vai + chéo công ty; người vận hành; người phá.
- Sửa lỗi nặng: giá sai ở trang giới thiệu, CSV của gói Pro không tải được, chủ tự mở khóa tính năng trả phí, công ty mất chủ, vượt hạn mức nhân viên qua lời mời, một link mời tạo hai tài khoản, bản nháp nhóm gửi hai lần, 13 địa chỉ API sập khi nhập sai.
- Mới: dùng thử Pro 14 ngày (`apps/billing/trial.py`), tự đổi mật khẩu/hồ sơ (`apps/accounts/profile.py`), đăng nhập bằng email, trang Điều khoản và Bảo mật (bản dự thảo).

## Cấu hình mới (xem `.env.example`)
`SIGNUP_TRIAL_DAYS`, `SIGNUP_TRIAL_TIER`, `SUPPORT_EMAIL`, `SUPPORT_PHONE`, `COMPANY_NAME`, `COMPANY_ADDRESS`, `LEGAL_PAGES_APPROVED`. Không có migration mới.

## Chờ anh Sơn
1. Số ngày và gói dùng thử (đang đặt Pro 14 ngày).
2. Duyệt lời Điều khoản, Chính sách bảo mật; cho thông tin công ty và kênh hỗ trợ.
3. Hợp đồng OnePay thật (đang sandbox nên app không hứa thanh toán trực tuyến).

## Chưa làm, là đề xuất
Trần lượt AI trả lời cho gói Base; chặn thật hạn mức liên hệ; tạm dừng kênh/nhóm vượt hạn mức khi hết dùng thử; tắt DEBUG và `/api/docs` công khai trên PC-02; khách tự tải/xóa dữ liệu.

## Cần tránh
- Thêm địa chỉ API đọc số từ query: dùng `common.api_input.int_param`, đừng `int(request.query_params…)`.
- Khóa mới trong `tenant.settings` mà khách không được tự sửa: thêm vào `PROTECTED_SETTINGS`.
- Trang mới dành cho vai cao: thêm vào `ROUTE_MIN` (app.js), máy chủ vẫn phải tự chặn.
- CI ô `security` đỏ do pillow chưa có bản vá, đỏ sẵn trên main.

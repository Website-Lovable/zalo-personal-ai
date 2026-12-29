# BẢN BÀN GIAO — Zalova mua được bằng SePay ngay trên web (29/12/2026)
Luồng nguồn: "Hoàn thiện Zalova end-to-end" | Trạng thái: PR nháp, CHỜ anh Sơn duyệt gộp.
(Lịch sử bản bàn giao cũ nằm trong Git. Tiến độ chính thức: `PROGRESS.md`, `MASTER_ROADMAP.md`.)

## Mục tiêu
Người lạ vào https://aitangtoc.com/kho-ung-dung/zalova/ phải xem được gói và trả tiền ngay
bằng SePay (chuyển khoản QR) mà không phải chờ ai liên hệ.

## Đã xong (7 lỗi trong bản bàn giao 29/12 + 1 lỗi mới tìm thấy)
1. Tên sản phẩm: mọi trang, email và thông báo nay gọi là **Zalova** (`settings.PRODUCT_NAME`,
   `PRODUCT_NAME` trong `core.js`). Tiền tố email đổi từ `[Zalo AI]` sang `[Zalova]`.
2. Điều khoản / Bảo mật: `LEGAL_PAGES_APPROVED` mặc định `true` (anh Sơn duyệt 29/12), hết nhãn
   "bản dự thảo".
3. Trang Bảo mật nói đúng cổng đang dùng: SePay đối soát chuyển khoản, nêu rõ không nhận và
   không lưu thông tin đăng nhập ngân hàng / OTP / số thẻ. Mục OnePay chỉ hiện khi OnePay live.
4. Bảng giá công khai hết câu "chúng tôi sẽ liên hệ để kích hoạt": `/api/auth/plans/` trả thêm
   `sepay_payment`, giao diện hứa trả tiền ngay khi **một trong hai** cổng đang bật.
5. Chống đơn trùng: mở lại cùng một đơn SePay chưa trả trong 24 giờ thì trả lại đúng đơn và
   đúng mã QR cũ (`SEPAY_ORDER_REUSE_HOURS`), không đẻ thêm đơn pending.
6. Thông tin liên hệ: mặc định là thông tin AIVA GROUP đã công khai trên aitangtoc.com
   (hotline 0987 68 3080, địa chỉ Golden Field). `SUPPORT_EMAIL` vẫn trống — chờ anh Sơn.
7. Đăng ký xong, kích hoạt email: gói đã chọn không còn bị mất — `/api/auth/register/verify/`
   trả `requested_tier`, app mở thẳng "Gói và thanh toán" với gói đó.
8. (Mới tìm thấy) Trang Thanh toán: khi OnePay chưa live, nút chuyển khoản thành nút chính và
   danh sách "Phương thức thanh toán hỗ trợ" không còn liệt kê thẻ / Apple Pay / Google Pay là
   thứ khách không dùng được. Khách chưa đăng nhập vào thẳng `#/checkout/pro` từ trang bán hàng
   nay thấy một dòng giải thích thay vì ô đăng nhập trống không.

## Kiểm thử
`ruff check .` và `ruff format --check .` sạch. `pytest`: **2054 passed, 2 skipped**, coverage
94.61%. Thêm 8 test mới (`apps/billing/tests/test_sepay.py`, `apps/accounts/tests/test_signup.py`).
Chụp lại giao diện thật ở 320 / 390 / 768 / 1440 px trên bản chạy cục bộ.

## Chờ anh Sơn
1. Duyệt và gộp PR, rồi triển khai lên máy chạy appzalo.aitangtoc.com.
2. `SUPPORT_EMAIL`: chưa có địa chỉ chính thức nào trong kho. Gói Base vẫn quảng cáo
   "Hỗ trợ qua email" nên cần một địa chỉ, hoặc đổi lời quảng cáo đó.
3. Xác nhận `SEPAY_ENABLED=true` trên máy thật (webhook đã trả 401 đúng chuẩn nên khóa và số
   tài khoản đã có; chưa đọc được biến môi trường từ xa).

## Cần tránh
- Không thử thanh toán bằng tiền thật để kiểm tra; dùng test hoặc tài khoản thử.
- Chuỗi khách nhìn thấy phải lấy từ `settings.PRODUCT_NAME` / `PRODUCT_NAME`, đừng gõ tay tên sản phẩm.

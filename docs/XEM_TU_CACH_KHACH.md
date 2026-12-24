# Xem với tư cách khách (Quản trị nền tảng)

Để nhìn đúng màn hình một khách hàng đang thấy (trang trắng, danh sách trống, trang gói…)
mà **không mượn mật khẩu** của họ và **không đổi mật khẩu** của họ.

## Cách dùng

1. Vào **Quản trị nền tảng → Danh sách tenants**.
2. Ở hàng tenant cần xem, bấm **“Xem với tư cách khách”** rồi xác nhận.
3. Cả ứng dụng chuyển sang dữ liệu của khách, trên đầu trang có dải băng
   *“Đang xem với tư cách &lt;tên khách&gt; — chế độ chỉ đọc”* kèm nút **Thoát**.
4. Bấm **Thoát** (hoặc nút góc trên bên phải) để quay lại tài khoản của mình.

Mỗi phiên xem kéo dài `IMPERSONATION_MINUTES` phút (mặc định 30). Hết hạn thì tự quay về
tài khoản của mình, không gia hạn được: phiên xem không có refresh token.

## Ranh giới an toàn

- **Chỉ tài khoản staff của nền tảng** gọi được (`permissions.IsAdminUser`). Chủ tài khoản
  của chính khách, admin của tenant khác, hay người chưa đăng nhập đều nhận 403/401.
- **Chỉ đọc.** `apps/accounts/impersonation.py` → `ImpersonationMiddleware` chặn **mọi**
  phương thức ghi (POST/PUT/PATCH/DELETE) của token phiên xem, bất kể view đó cấu hình quyền
  thế nào. Trong dự án này mọi hành vi gửi tin Zalo, đổi cài đặt, xóa, thanh toán đều đi qua
  một phương thức ghi, nên tất cả đều bị chặn. Ngoại lệ duy nhất được phép là
  `POST /api/operator/impersonate/exit/` (chỉ ghi nhật ký rồi thoát).
- **Không mượn quyền quản trị:** từ chối tenant của chính mình và mọi tenant có tài khoản
  `is_staff`/`is_superuser`; token phát ra luôn thuộc tài khoản **chủ** của khách, nên không
  vào lại được màn Quản trị nền tảng.
- **Nhật ký:** `operator.impersonation_started` khi vào và `operator.impersonation_ended` khi
  thoát, kèm ai xem, tenant nào (id, tên, slug), xem bằng tài khoản nào, lúc nào, từ IP nào.
  Ghi trên **tenant của nền tảng**, KHÔNG ghi trên tenant của khách: theo yêu cầu của anh Sơn
  (23/12), khách không thấy dòng "đã xem" nào trong Nhật ký của họ.
- Trong chế độ này không mở kết nối thông báo trực tiếp (WebSocket), vì phiếu kết nối cũng là
  một lệnh ghi.

## Chỗ chưa chặn (nói rõ)

- Phiên xem **đọc được mọi dữ liệu** của khách: hội thoại, số điện thoại khách để lại, nhật ký.
  Đây là mục đích của tính năng, nên hãy dùng khi thật sự cần hỗ trợ.
- Chặn theo **phương thức HTTP**. Nếu sau này có endpoint làm thay đổi dữ liệu bằng `GET`
  (hiện tại rà lại không có), nó sẽ không bị chặn — thêm endpoint kiểu đó thì phải chặn riêng.
- Nút “Xem với tư cách khách” hiện phát token cho **tài khoản chủ** của khách; chưa chọn được
  vai khác (nhân viên, chỉ xem). Muốn xem giao diện từng vai thì dùng bộ tài khoản thử
  (`docs/TAI_KHOAN_THU.md`).

Test: `tests/integration/test_impersonation.py`.

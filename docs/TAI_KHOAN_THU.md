# Tài khoản thử — xem đúng giao diện khách hàng

Mục đích: chủ dự án xem được trang quản trị mà KHÁCH nhìn thấy ở từng gói (Base / Pro /
Enterprise) và từng vai (chủ tài khoản, quản trị, trưởng nhóm, nhân viên, chỉ xem) mà không phải
mượn tài khoản khách thật.

## Dựng bộ tài khoản thử

```bash
python manage.py tao_tai_khoan_thu                 # tạo (hoặc bổ sung) + in bảng tài khoản
python manage.py tao_tai_khoan_thu --reset         # xóa bộ cũ rồi dựng lại từ đầu
python manage.py tao_tai_khoan_thu --mat-khau abc  # dùng chung một mật khẩu cho dễ thử
python manage.py tao_tai_khoan_thu --xuat bang.md  # ghi thêm bảng tài khoản ra file
```

Trên máy chạy Docker:

```bash
docker compose exec web python manage.py tao_tai_khoan_thu --xuat /app/bang-tai-khoan-thu.md
```

Lệnh in ra bảng: **Gói — Vai trò — Tên đăng nhập — Mật khẩu — Thấy được gì**. Mật khẩu chỉ hiện
một lần; chạy lại với `--reset` nếu quên.

## Nó tạo ra gì

| Gói | Tenant | Kênh Zalo | Nhóm Zalo (bật) | Liên hệ | Quà | Thanh toán |
| --- | --- | --- | --- | --- | --- | --- |
| Base | `thu-base` | 1 | 1 (1) | 3 | 2 | chưa có giao dịch |
| Pro | `thu-pro` | 2 | 3 (2) | 6 | 5 | 1 đơn "đã thanh toán" (thử nghiệm) |
| Enterprise | `thu-enterprise` | 3 | 5 (4) | 9 | 8 | 1 đơn "đã thanh toán" (thử nghiệm) |

Mỗi tenant có đủ 5 vai, tên đăng nhập dạng `chu@thu-pro.test`, `quantri@…`, `truongnhom@…`,
`nhanvien@…`, `chixem@…` (đuôi `.test` không bao giờ trỏ ra Internet). Dữ liệu kèm theo: hội thoại
có tin chờ duyệt, bản nháp chủ tự gửi, hội thoại đang người tiếp quản, nhóm Zalo có bản nháp chờ
duyệt, kho tri thức có tài liệu đã duyệt làm quà, khách để lại số.

## An toàn với dữ liệu thật

- Mọi bản ghi là `data_origin="demo"` (CLAUDE.md quy tắc 6), tách hẳn dữ liệu khách thật.
- Tenant mang dấu `settings["demo_account"] = True` và slug bắt đầu bằng `thu-`.
- Tenant thử bật sẵn `settings["ui"]["show_demo"]`, nếu không màn hình sẽ trống vì giao diện mặc
  định ẩn bản ghi demo. Riêng thẻ "Giá trị tháng này" cố ý chỉ đếm dữ liệu thật nên vẫn bằng 0.
- Gặp một slug `thu-*` không mang dấu đó, cả hai lệnh dừng ngay và không đụng gì.
- Mật khẩu sinh ngẫu nhiên, chỉ dùng cho bản thử; không đặt trùng mật khẩu thật.

## Xóa sạch

```bash
python manage.py xoa_tai_khoan_thu
```

Xóa tenant thử cùng toàn bộ dữ liệu của chúng. Nếu trong tenant thử có bất kỳ bản ghi nào
`data_origin="real"`, lệnh dừng và báo, không xóa gì.

## Xem luồng mua / nâng gói ở đâu

- **Thanh gói** ở đầu mọi trang: tên gói + hạn mức sắp đầy, bấm vào là tới trang gói.
- **Cài đặt → Gói và thanh toán** (`#/plan`): gói hiện tại, hạn mức đã dùng (kênh, người dùng,
  liên hệ, nhóm Zalo), bảng so sánh 3 gói, thẻ giá, nút nâng cấp và lịch sử thanh toán.
- **Khóa tính năng theo gói**: `common/limits.FEATURE_MIN_TIER` (hiện chỉ "Xuất báo cáo CSV" cần
  Pro). Đăng nhập tài khoản Base để thấy ô bị khóa, tài khoản Pro để thấy mở.
- **Thanh toán OnePay**: nút nâng cấp chỉ thành trang thanh toán khi `BILLING_ENABLED=true` và
  slug tenant nằm trong `BILLING_SANDBOX_TENANTS`. Chưa bật thì nút là "Yêu cầu nâng cấp" (gửi
  email cho người vận hành) — đúng như khách thật đang thấy hôm nay.

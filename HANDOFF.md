# BẢN BÀN GIAO — Bảng giá trong quản trị (30/12/2026)
Trạng thái: PR nháp trên `claude/project-thread-3i5qor`, CHỜ anh Sơn duyệt. Chưa gộp, chưa deploy.
(Bản bàn giao cũ nằm trong Git. Tiến độ chính thức: `PROGRESS.md`, `MASTER_ROADMAP.md`.)

## Anh Sơn chốt 30/12
Hết thời gian miễn phí: CHỈ tạm dừng AI; khách vẫn đăng nhập, trả lời tay, giữ dữ liệu.

## Đã làm
- Quản trị nền tảng › Bảng giá: giá 1/3/6/12 tháng, kênh, người dùng, liên hệ, lượt AI, nhóm, câu giới thiệu, dòng quyền lợi; số ngày gói Base miễn phí (mặc định trống = không giới hạn).
- Một nguồn: `common/limits.py` (mặc định + `billing.PlanConfig`). Giữ giá/quyền lợi cũ cho khách đang trong kỳ: `tenant.settings.billing.locked`.
- Hết hạn miễn phí: `apps/billing/free_period.py`. Khách cũ chỉ bị áp khi quản trị chọn, đếm từ hôm chọn.
- Migration billing 0008.

## Khi deploy
Sao lưu DB, `migrate`. Không có gì đổi cho khách tới khi quản trị sửa số.

## Chưa làm
Bán thêm lẻ (thêm người/kênh/lượt AI), hạn mức kho tri thức chưa sửa được trên màn này.

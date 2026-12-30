# BẢN BÀN GIAO — "Tự trả lời" phải tự gửi thật (30/12/2026)
Trạng thái: PR nháp trên `claude/project-thread-t3xxij`, CHỜ anh Sơn duyệt. Chưa gộp, chưa nạp PC-02.
(Bản bàn giao cũ nằm trong Git. Tiến độ chính thức: `PROGRESS.md`, `MASTER_ROADMAP.md`.)

## Gốc lỗi
Liên hệ mới lưu sẵn "Cần duyệt"; tenant không có quy tắc trả lời nên kênh "Tự trả lời" vẫn chỉ ra nháp.
Tenant Phan Quỳnh đã được sửa riêng trên PC-02 bằng PermissionRule #13 (xóa quy tắc là lùi).

## Trong PR
- Liên hệ có mức mới "Theo chế độ kênh" (mặc định). Kênh tự trả lời thì gửi, kênh soạn nháp thì chờ duyệt.
- Migration `contacts/0003`: "Cần duyệt" do người tự lưu (nhật ký) giữ nguyên, còn lại chuyển sang "Theo chế độ kênh".
- Cảnh báo một nick Zalo nối nhiều kênh (trang Kênh Zalo + Sức khỏe).

## Khi nạp
1. Sao lưu DB, chạy `migrate`, dựng lại web/worker/beat (không đụng sidecar).
2. Hỏi anh có xóa PermissionRule #13 không (xóa thì đặt riêng "Cần duyệt" mới có tác dụng).
3. Lùi bản: `migrate contacts 0002` bằng image mới TRƯỚC, rồi mới quay về image cũ.

## Cần tránh
Không bấm "Kết nối" ở kênh trùng nick: sẽ đá kênh đang chạy (mã 3003).

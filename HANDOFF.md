# BẢN BÀN GIAO DỰ ÁN — ZALO PERSONAL AI ASSISTANT (ZALO AI V7.0)
Cập nhật: 2026-12-20 12:00 | Luồng nguồn: Chuẩn hóa Tầng 4 (Phương án tối ưu Token) | Trạng thái: Đang làm dở (xem PROGRESS.md để biết chi tiết)

## 1. Mục tiêu & Quy tắc bất biến
- Trợ lý AI trả lời tin nhắn Zalo đa tài khoản (OA/Bot/cá nhân), multi-tenant SaaS, tích hợp AIVA Sales & Marketing System. Xem đầy đủ ở `CLAUDE.md`.
- **File này KHÔNG thay thế `PROGRESS.md`/`MASTER_ROADMAP.md`** — đó vẫn là nguồn sự thật chính thức về tiến độ 10 hạng mục/cổng G1-G10. `HANDOFF.md` chỉ là bản tóm tắt siêu ngắn cho việc đổi luồng Claude Code/Cowork giữa các phiên tối ưu token.
- Quy tắc bất biến quan trọng nhất: cách ly tenant tuyệt đối, kênh zalo_personal phải cô lập trong `apps/channels/providers/personal_unofficial/` + mặc định tắt, AI chỉ đề xuất (người duyệt báo giá/chính sách/nội dung gửi ngoài).

## 2. Tài liệu, File, Repo & Link quan trọng
- `PROGRESS.md` — tiến độ thật, cập nhật 17/12/2026: Giai đoạn G1, hạng mục 01/10, chưa qua cổng G1.
- `MASTER_ROADMAP.md` — 10 hạng mục + cổng nghiệm thu.
- `AGENTS.md` — quy tắc chủ động thực thi, điều kiện dừng, mẫu báo cáo (nguồn sự thật cho báo cáo, không trùng với mẫu chung của HANDOFF.md này).
- `docs/BO_NAO_ZALO_AI.md` — "bộ não" trả lời, có test `test_brain_doc.py` giữ khớp.
- `SESSION_QUEUE.md`, `scripts/pre_check.py`, `archive/SESSION_ARCHIVE.md` — vừa tạo hôm nay, dùng cho tác vụ nền 0-token.

## 3. Đã hoàn thành (Xong tới đâu)
- Theo `PROGRESS.md`: baseline G0 trong phạm vi Cloud, dựng staging, diễn tập sao lưu/phục hồi/rollback, kiểm chứng mất kết nối Redis với dữ liệu demo đã xong. Quy tắc dự án đã hợp nhất.
- Hôm nay (20/12/2026): bổ sung khối "Quy tắc tối ưu Token & Sổ nhịp tim" vào `CLAUDE.md` (không đụng tới nội dung nghiệp vụ/bảo mật sẵn có); tạo `HANDOFF.md`, `SESSION_QUEUE.md`, `scripts/pre_check.py`, `archive/`.

## 4. Đang làm dở & Lỗi cần tránh
- Hạng mục 01/10 (Môi trường phát triển an toàn): 2 PR kỹ thuật đã merge, bảo vệ nhánh còn chờ phê duyệt (theo `PROGRESS.md`).
- Chưa xác minh phiên bản production đang chạy.
- Chưa script hóa bất kỳ thao tác Zalo cá nhân lặp lại nào (ngoài phạm vi Tầng 4 hôm nay — đã chốt để phiên sau, cần quyền truy cập thật).

## 5. Kế hoạch bước tiếp theo (Ưu tiên 1 → 2 → 3)
1. Tiếp tục đúng theo `MASTER_ROADMAP.md`/`PROGRESS.md` — không đổi phạm vi nghiệp vụ qua file tối ưu token này.
2. Dán khối "Quy tắc tối ưu Token & Sổ nhịp tim" (đã thêm vào `CLAUDE.md`) vào Thiết lập → Hướng dẫn trên UI Claude.ai cho dự án này (Pha 3, anh Sơn tự bấm).
3. Khi có tác vụ nền đầu tiên (ví dụ pre-check tin nhắn mới), nối `scripts/pre_check.py` với hàng đợi `SESSION_QUEUE.md` thật.

## 6. Lệnh kích hoạt luồng mới
> "Đọc `AGENTS.md`, `PROGRESS.md`, `MASTER_ROADMAP.md`, `CLAUDE.md` và `HANDOFF.md` này, xác nhận đã nắm bối cảnh trong 3 dòng, tiếp tục từ mốc PROGRESS.md đã ghi."

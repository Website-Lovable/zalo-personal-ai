# Tiến độ Zalo AI V7.0

Cập nhật ngày 17/12/2026 (UTC). Áp dụng các cổng và tiêu chí trong [Master Roadmap](MASTER_ROADMAP.md).

## Tình trạng hiện tại

| Mục | Tình trạng |
| --- | --- |
| Tiến độ toàn dự án | Chưa tính được /100%. Lộ trình có trọng số chấm nghiệm thu, chưa có phân bổ trọng số tiến độ theo hạng mục. |
| Giai đoạn hiện tại | G1 — Nền tảng an toàn đang triển khai, chưa qua cổng G1. |
| Hạng mục hiện tại | 01/10 — Môi trường phát triển an toàn. |
| Tiến độ hạng mục 01 | Chưa tính được %. Hai PR staging và phục hồi đã lập trình và qua CI, cả hai đang chờ duyệt merge. Quy tắc bảo vệ nhánh và điều kiện vận hành production còn chờ xác minh hoặc quyết định. |
| Đã hoàn thành | Khảo sát G0 trong phạm vi Cloud, lập baseline, dựng môi trường kiểm thử, triển khai và kiểm thử các thay đổi staging/phục hồi trên nhánh riêng. |
| Chưa thực hiện | Hạng mục 02–10 chưa có mốc triển khai được ghi nhận trong lộ trình V7.0. |
| Codex Cloud | Bản nháp đã lưu lệnh cài đặt và khởi động. Lần kiểm tra này vẫn thấy phiên bản nguồn ban đầu là bản xuất bản mới nhất, nên chưa xác minh được việc lưu môi trường cho các chat sau. |
| Production | Chưa xác minh phiên bản đang chạy. `main` trên GitHub tại `4c51747b531fa2a41ae3c7bbc77fe1d38d256e36` là mốc mã nguồn đã xác minh, còn phiên bản đang phục vụ cần bằng chứng từ môi trường production. |

## Mốc đã kiểm chứng

| Mốc | Trạng thái và bằng chứng |
| --- | --- |
| G0, baseline Cloud tại `4c51747` | Đã xác minh checkout và dựng sandbox. 1.419 bài backend đạt với độ phủ 95,48%, 30 bài UI và 39 bài Sidecar đạt. Kiểm tra sao lưu/phục hồi với dữ liệu mẫu và ghi các giới hạn về production. [Commit baseline](https://github.com/Website-Lovable/zalo-personal-ai/commit/4c51747b531fa2a41ae3c7bbc77fe1d38d256e36) |
| Hạng mục 01, staging | Đã lập trình và kiểm thử trên `d898b4e`. Staging dùng PostgreSQL, Redis và tích hợp giả lập trong mạng cách ly. Preflight từ chối cấu hình live. Smoke kiểm tra đăng nhập demo, đọc dữ liệu, Celery heartbeat và Sidecar ở standby. Tại Cloud, 1.428 bài backend, 30 bài UI và 39 bài Sidecar đạt. Smoke UI ở 360, 390, 768 và 1440 px đạt. [CI 7/7](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50023598802) |
| Hạng mục 01, phục hồi | Đã lập trình và kiểm thử trên `091e9f9`. Diễn tập rollback từ ứng viên trượt smoke, từ chối dump hỏng, chặn deploy lại sau migration lỗi và chuyển sang DB phục hồi sau khi đối chiếu. Lượt Cloud ghi nhận 120 giây để từ chối ứng viên và xác minh bản ổn định, cùng 2 giây để phục hồi và đối chiếu bộ dữ liệu demo. Đây là số đo diễn tập. [CI 7/7](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50026499734) |
| Quy tắc làm việc V7.0 | Đã ghi quy tắc, lộ trình và mốc bàn giao trên nhánh tài liệu riêng. Đã kiểm tra lại mã nguồn GitHub, cây commit của các PR và trạng thái CI trên đúng commit. [Tra cứu PR tài liệu](https://github.com/Website-Lovable/zalo-personal-ai/pulls?q=is%3Apr+head%3Afeature%2Fv7-project-governance) |

## Pull request

| PR | Nhánh đích | Trạng thái khi đối chiếu |
| --- | --- | --- |
| [#84 — Staging cách ly](https://github.com/Website-Lovable/zalo-personal-ai/pull/84) | `main` | Draft, CI 7/7 đạt tại `d898b4e`, chờ duyệt merge. |
| [#85 — Sao lưu, phục hồi và rollback](https://github.com/Website-Lovable/zalo-personal-ai/pull/85) | `feature/v7-staging-bootstrap` | Draft, CI 7/7 đạt tại `091e9f9`, phụ thuộc #84. Chờ #84 được merge và kiểm tra lại CI khi chuyển đích sang `main`. |
| [Tài liệu quản lý V7.0](https://github.com/Website-Lovable/zalo-personal-ai/pulls?q=is%3Apr+head%3Afeature%2Fv7-project-governance) | `main` | Thay đổi độc lập trên `feature/v7-project-governance`. Xem liên kết để biết trạng thái Draft PR và CI sau lần cập nhật tài liệu này. |

## Blocker và việc kế tiếp

1. **Chờ quyết định merge.** Đề xuất merge PR tài liệu để lưu quy tắc trên nhánh mặc định, rồi merge #84. Sau đó chuyển #85 sang `main`, xác minh diff chỉ chứa phần phục hồi và chờ CI trên đích mới đạt trước khi merge. Cả ba thao tác hợp nhất cần phê duyệt.
2. **Cấu hình GitHub.** API báo `main` có `protected: false` và trả danh sách ruleset áp dụng rỗng. Quyền đọc và tạo PR đã xác minh. Đề xuất yêu cầu PR có người duyệt và CI đạt trước khi merge. Việc thay đổi thiết lập kho chờ phê duyệt riêng.
3. **Phiên bản production và cổng triển khai.** API môi trường `production` trả HTTP 404 với quyền hiện tại. Lịch sử deploy truy cập được trên GitHub chưa có bản ghi. Cần bằng chứng từ môi trường đang phục vụ để xác nhận tag, điều kiện duyệt và hiện trạng mô hình hai máy trước mọi tác vụ production. RPO/RTO production chờ ngưỡng được duyệt sau khi có số đo phù hợp.
4. **Khi hết blocker merge.** Cập nhật commit đã hợp nhất và CI trong tệp này. Tiếp tục các tiêu chí còn lại của hạng mục 01 trong phạm vi đã duyệt. Chỉ mở hạng mục 02 khi đủ điều kiện theo lộ trình.

Câu phê duyệt có thể gửi lại để xử lý phần merge.

> Duyệt merge PR tài liệu quản lý V7.0 và PR #84. Sau đó hãy chuyển PR #85 sang main, kiểm tra lại CI và merge nếu đạt. Tiếp tục các việc đã duyệt của hạng mục 01 trong staging.

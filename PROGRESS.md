# Tiến độ Zalo AI V7.0

Cập nhật ngày 17/12/2026 (UTC). Áp dụng các cổng và tiêu chí trong [Master Roadmap](MASTER_ROADMAP.md).

## Tình trạng hiện tại

| Mục | Tình trạng |
| --- | --- |
| Tiến độ toàn dự án | Chưa tính được /100%. Lộ trình có trọng số chấm nghiệm thu, chưa có phân bổ trọng số tiến độ theo hạng mục. |
| Giai đoạn hiện tại | G1 — Nền tảng an toàn đang triển khai, chưa qua cổng G1. |
| Hạng mục hiện tại | 01/10 — Môi trường phát triển an toàn. |
| Tiến độ hạng mục 01 | Chưa tính được %. Hai PR kỹ thuật đã merge và bản hợp nhất đã qua kiểm chứng trên staging tạm. Thiết lập bảo vệ nhánh còn chờ phê duyệt. |
| Đã hoàn thành | Baseline G0 trong phạm vi Cloud, dựng staging, diễn tập sao lưu/phục hồi/rollback và kiểm chứng mất kết nối Redis với dữ liệu demo. Quy tắc dự án đã được hợp nhất. |
| Chưa thực hiện | Hạng mục 02–10 chưa có mốc triển khai được ghi nhận trong lộ trình V7.0. |
| Codex Cloud | Bản nháp đã lưu lệnh cài đặt và khởi động. Lần kiểm tra này vẫn thấy phiên bản nguồn ban đầu là bản xuất bản mới nhất, nên chưa xác minh được việc lưu môi trường cho các chat sau. |
| Production | Chưa xác minh phiên bản đang chạy. Mã nguồn `main` đã xác minh tại `f511df79ffb77f318dfc07ff3350c52a796d3b4b`. Phiên bản đang phục vụ cần bằng chứng từ môi trường production. |

## Mốc đã kiểm chứng

| Mốc | Trạng thái và bằng chứng |
| --- | --- |
| G0, baseline Cloud tại `4c51747` | Đã xác minh checkout và dựng sandbox. 1.419 bài backend đạt với độ phủ 95,48%, 30 bài UI và 39 bài Sidecar đạt. Kiểm tra sao lưu/phục hồi với dữ liệu mẫu và ghi các giới hạn về production. [Commit baseline](https://github.com/Website-Lovable/zalo-personal-ai/commit/4c51747b531fa2a41ae3c7bbc77fe1d38d256e36) |
| Hạng mục 01, staging | Đã lập trình và kiểm thử trên `d898b4e`. Staging dùng PostgreSQL, Redis và tích hợp giả lập trong mạng cách ly. Preflight từ chối cấu hình live. Smoke kiểm tra đăng nhập demo, đọc dữ liệu, Celery heartbeat và Sidecar ở standby. Tại Cloud, 1.428 bài backend, 30 bài UI và 39 bài Sidecar đạt. Smoke UI ở 360, 390, 768 và 1440 px đạt. [CI 7/7](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50023598802) |
| Hạng mục 01, phục hồi | Đã lập trình và kiểm thử trên `091e9f9`. Diễn tập rollback từ ứng viên trượt smoke, từ chối dump hỏng, chặn deploy lại sau migration lỗi và chuyển sang DB phục hồi sau khi đối chiếu. Lượt Cloud ghi nhận 120 giây để từ chối ứng viên và xác minh bản ổn định, cùng 2 giây để phục hồi và đối chiếu bộ dữ liệu demo. Đây là số đo diễn tập. [CI 7/7](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50026499734) |
| Quy tắc làm việc V7.0 | Đã ghi quy tắc, lộ trình và mốc bàn giao. Hợp nhất qua #86 sau khi 6/6 job CI đạt. [CI tài liệu](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50030849311) |
| Kiểm chứng staging sau hợp nhất | Stack Docker tạm có volume PostgreSQL riêng và image tại `f511df7`. Readiness đạt 200 (5/5) trước khi tách Redis khỏi mạng nội bộ, trả 503 trong phép thử mất kết nối và đạt 200 (5/5) sau khi gắn lại mạng. PostgreSQL và liveness vẫn đáp ứng trong phép thử. |
| Tổng kiểm thử trước thương mại (24/12/2026) | 5 bài test với tài khoản demo, sửa lỗi và thêm dùng thử, bản 1.0.0-rc1. 2.105 ca tự động đạt (119 ca giao diện), độ phủ 95%. PR nháp chờ duyệt, chưa gộp main, chưa nạp máy live. Tóm tắt ở [HANDOFF.md](HANDOFF.md). |
| Hồi phục Redis và dữ liệu demo | Redis giữ cùng tiến trình. Nhịp Celery mới được ghi nhận sau 59,9 giây từ lúc nối mạng. Dấu vân tay dữ liệu PostgreSQL demo khớp trước và sau phép thử. Smoke đăng nhập, đọc dữ liệu, Celery và Sidecar đều đạt. Đã đối chiếu ID container và volume của staging hiện có trước và sau phép thử. |
| Số đo kiểm chứng | Trung vị độ trễ `/readyz/` là 6,7 ms trước sự cố và 4,8 ms sau hồi phục, mỗi mốc 5 lượt gọi trong container. Đây là số đo trên stack demo. [CI trên main](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50069353543) |

## Pull request

| PR | Nhánh đích | Trạng thái khi đối chiếu |
| --- | --- | --- |
| [#86 — Tài liệu quản lý V7.0](https://github.com/Website-Lovable/zalo-personal-ai/pull/86) | `main` | Đã merge tại `c03c9f5`, ngày 17/12 lúc 10:35 UTC. |
| [#84 — Staging cách ly](https://github.com/Website-Lovable/zalo-personal-ai/pull/84) | `main` | Đã merge sau #86 tại `b0bd22f`, ngày 17/12 lúc 10:36 UTC. |
| [#85 — Sao lưu, phục hồi và rollback](https://github.com/Website-Lovable/zalo-personal-ai/pull/85) | `main` | Đổi đích sang `main` và đồng bộ tại `ee917fd`. CI mới đạt 7/7 trên đúng đích và commit trước khi merge tại `f511df7`, ngày 17/12 lúc 13:56 UTC. Cây mã nguồn sau merge khớp bản đã qua CI. [CI của #85 trên main](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50033287059) |
| [Ghi kết quả sau merge](https://github.com/Website-Lovable/zalo-personal-ai/pulls?q=is%3Apr+head%3Adocs%2Fv7-postmerge-progress) | `main` | Hồ sơ cập nhật tiến độ và bằng chứng trên nhánh tài liệu riêng. |

## Blocker và việc kế tiếp

1. **Cấu hình GitHub.** Sau khi merge, API vẫn báo `main` có `protected: false`. Đề xuất yêu cầu thay đổi qua PR, đủ điều kiện duyệt của dự án và CI đạt trước khi merge. Việc áp dụng thiết lập cấp kho cần phê duyệt riêng.
2. **Phiên bản production và cổng triển khai.** Lần kiểm tra trước, API môi trường `production` trả HTTP 404 với quyền hiện tại và lịch sử deploy truy cập được trên GitHub chưa có bản ghi. Cần bằng chứng từ môi trường đang phục vụ để xác nhận tag, điều kiện duyệt và hiện trạng mô hình hai máy trước tác vụ production. RPO/RTO production chờ ngưỡng được duyệt sau khi có số đo phù hợp.
3. **Nghiệm thu hạng mục 01.** Xác minh bảo vệ nhánh sau khi được phép áp dụng. Ghi kết quả kiểm tra và quyết định nghiệm thu trước khi mở hạng mục 02.

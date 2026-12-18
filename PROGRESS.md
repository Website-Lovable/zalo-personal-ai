# Tiến độ Zalo AI V7.0

Cập nhật ngày 18/12/2026 (UTC). Áp dụng các cổng và tiêu chí trong [Master Roadmap](MASTER_ROADMAP.md).

## Tình trạng hiện tại

| Mục | Tình trạng |
| --- | --- |
| Tiến độ toàn dự án | Chưa tính được /100%. Lộ trình có trọng số chấm nghiệm thu, chưa có phân bổ trọng số tiến độ theo hạng mục. |
| Giai đoạn hiện tại | G1 — Nền tảng an toàn đang triển khai, chưa qua cổng G1. |
| Hạng mục hiện tại | 01/10 — Môi trường phát triển an toàn. |
| Tiến độ hạng mục 01 | Chưa tính được %. Hai PR kỹ thuật đã merge và bản hợp nhất đã qua kiểm chứng trên staging tạm. Chủ dự án đã duyệt bảo vệ nhánh `main`. Việc áp dụng đang chờ truy cập trang quản trị GitHub. |
| Đã hoàn thành | Baseline G0 trong phạm vi Cloud, dựng staging, diễn tập sao lưu/phục hồi/rollback và kiểm chứng mất kết nối Redis với dữ liệu demo. Quy tắc dự án đã được hợp nhất. |
| Chưa thực hiện | Hạng mục 02–10 chưa có mốc triển khai được ghi nhận trong lộ trình V7.0. |
| Codex Cloud | Cloud Desktop đã kết nối lại. Hai miền `github.githubassets.com` và `chatgpt.com` đã được áp dụng. Quyền kho `selected_only` hiện chỉ cho Git qua HTTPS với kho được chọn. |
| Production | Chưa xác minh phiên bản đang chạy. Mã nguồn `main` đã xác minh tại `6ad2ad9dc6fd6434e6b0045b41a4a0aad9d19cc3`. Phiên bản đang phục vụ cần bằng chứng từ môi trường production. |

## Mốc đã kiểm chứng

| Mốc | Trạng thái và bằng chứng |
| --- | --- |
| G0, baseline Cloud tại `4c51747` | Đã xác minh checkout và dựng sandbox. 1.419 bài backend đạt với độ phủ 95,48%, 30 bài UI và 39 bài Sidecar đạt. Kiểm tra sao lưu/phục hồi với dữ liệu mẫu và ghi các giới hạn về production. [Commit baseline](https://github.com/Website-Lovable/zalo-personal-ai/commit/4c51747b531fa2a41ae3c7bbc77fe1d38d256e36) |
| Hạng mục 01, staging | Đã lập trình và kiểm thử trên `d898b4e`. Staging dùng PostgreSQL, Redis và tích hợp giả lập trong mạng cách ly. Preflight từ chối cấu hình live. Smoke kiểm tra đăng nhập demo, đọc dữ liệu, Celery heartbeat và Sidecar ở standby. Tại Cloud, 1.428 bài backend, 30 bài UI và 39 bài Sidecar đạt. Smoke UI ở 360, 390, 768 và 1440 px đạt. [CI 7/7](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50023598802) |
| Hạng mục 01, phục hồi | Đã lập trình và kiểm thử trên `091e9f9`. Diễn tập rollback từ ứng viên trượt smoke, từ chối dump hỏng, chặn deploy lại sau migration lỗi và chuyển sang DB phục hồi sau khi đối chiếu. Lượt Cloud ghi nhận 120 giây để từ chối ứng viên và xác minh bản ổn định, cùng 2 giây để phục hồi và đối chiếu bộ dữ liệu demo. Đây là số đo diễn tập. [CI 7/7](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50026499734) |
| Quy tắc làm việc V7.0 | Đã ghi quy tắc, lộ trình và mốc bàn giao. Hợp nhất qua #86 sau khi 6/6 job CI đạt. [CI tài liệu](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50030849311) |
| Kiểm chứng staging sau hợp nhất | Stack Docker tạm có volume PostgreSQL riêng và image tại `f511df7`. Readiness đạt 200 (5/5) trước khi tách Redis khỏi mạng nội bộ, trả 503 trong phép thử mất kết nối và đạt 200 (5/5) sau khi gắn lại mạng. PostgreSQL và liveness vẫn đáp ứng trong phép thử. |
| Hồi phục Redis và dữ liệu demo | Redis giữ cùng tiến trình. Nhịp Celery mới được ghi nhận sau 59,9 giây từ lúc nối mạng. Dấu vân tay dữ liệu PostgreSQL demo khớp trước và sau phép thử. Smoke đăng nhập, đọc dữ liệu, Celery và Sidecar đều đạt. Đã đối chiếu ID container và volume của staging hiện có trước và sau phép thử. |
| Số đo kiểm chứng | Trung vị độ trễ `/readyz/` là 6,7 ms trước sự cố và 4,8 ms sau hồi phục, mỗi mốc 5 lượt gọi trong container. Đây là số đo trên stack demo. [CI trên main](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50069353543) |

## Pull request

| PR | Nhánh đích | Trạng thái khi đối chiếu |
| --- | --- | --- |
| [#86 — Tài liệu quản lý V7.0](https://github.com/Website-Lovable/zalo-personal-ai/pull/86) | `main` | Đã merge tại `c03c9f5`, ngày 17/12 lúc 10:35 UTC. |
| [#84 — Staging cách ly](https://github.com/Website-Lovable/zalo-personal-ai/pull/84) | `main` | Đã merge sau #86 tại `b0bd22f`, ngày 17/12 lúc 10:36 UTC. |
| [#85 — Sao lưu, phục hồi và rollback](https://github.com/Website-Lovable/zalo-personal-ai/pull/85) | `main` | Đổi đích sang `main` và đồng bộ tại `ee917fd`. CI mới đạt 7/7 trên đúng đích và commit trước khi merge tại `f511df7`, ngày 17/12 lúc 13:56 UTC. Cây mã nguồn sau merge khớp bản đã qua CI. [CI của #85 trên main](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50033287059) |
| [#87 — Ghi kết quả sau merge](https://github.com/Website-Lovable/zalo-personal-ai/pull/87) | `main` | CI đạt 7/7 trước khi hợp nhất tại `6ad2ad9`, ngày 17/12 lúc 14:20 UTC. CI của commit hợp nhất đạt 7/7. [CI trên main](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50074306489) |
| [#88 — Ghi tiến độ bảo vệ nhánh](https://github.com/Website-Lovable/zalo-personal-ai/pull/88) | `main` | Lần xác minh gần nhất là Draft. CI của `13a5402` đạt 7/7. [Kết quả CI](https://github.com/Website-Lovable/zalo-personal-ai/actions/runs/50094350137) |

## Blocker và việc kế tiếp

1. **Cấu hình GitHub.** Chủ dự án đã phê duyệt yêu cầu PR và CI cho `main`. Lần đọc API gần nhất trước khi đổi quyền kho cho thấy `protected: false`. Ngày 18/12, kết nối Cloud Desktop hoạt động và Git qua HTTPS đọc được `main` tại `6ad2ad9`. Trang Rulesets trả `GitHub repository access forbidden` với chính sách kho `selected_only`, nên trạng thái bảo vệ hiện tại chưa được xác minh lại. Tệp nhập `main-pr-ci.json` đã được đối chiếu với workflow CI. Cấu hình áp dụng riêng cho `main`, ở trạng thái Active, danh sách bỏ qua trống, bắt buộc PR và bảy job `deploy-config`, `lint`, `security`, `sidecar`, `staging`, `test` và `ui`. Cần truy cập trang quản trị để lưu ruleset, sau đó xác minh GitHub áp dụng cấu hình.
2. **Phiên bản production và cổng triển khai.** Lần kiểm tra trước, API môi trường `production` trả HTTP 404 với quyền hiện tại và lịch sử deploy truy cập được trên GitHub chưa có bản ghi. Cần bằng chứng từ môi trường đang phục vụ để xác nhận tag, điều kiện duyệt và hiện trạng mô hình hai máy trước tác vụ production. RPO/RTO production chờ ngưỡng được duyệt sau khi có số đo phù hợp.
3. **Nghiệm thu hạng mục 01.** Xác minh bảo vệ nhánh sau khi được phép áp dụng. Ghi kết quả kiểm tra và quyết định nghiệm thu trước khi mở hạng mục 02.

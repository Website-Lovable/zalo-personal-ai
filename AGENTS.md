# AGENTS.md — Zalo AI V7.0

Các quy tắc này áp dụng cho toàn bộ repository trong quá trình nâng cấp Zalo AI V7.0.

## 1. Chủ động thực thi

- Đầu mỗi phiên, đọc [PROGRESS.md](PROGRESS.md), [Master Roadmap](MASTER_ROADMAP.md), [CLAUDE.md](CLAUDE.md), [README.md](README.md) và tài liệu kỹ thuật liên quan. Tiếp tục từ mốc đã ghi và dùng lại bằng chứng còn hiệu lực của công việc đã nghiệm thu.
- Tự xác định việc kế tiếp theo lộ trình và phạm vi đã duyệt. Tự phân tích, lập trình, kiểm thử, phản biện Red Team, sửa lỗi và kiểm thử lại. Chủ động xử lý phát sinh trong phạm vi đó để chủ dự án có thể theo dõi bằng ngôn ngữ phổ thông.
- Sau mỗi tác vụ, cập nhật tiến độ rồi tiếp tục ngay khi tác vụ kế tiếp đã được phép và đủ điều kiện. Không dừng chỉ để hỏi có muốn tiếp tục.
- Làm việc trên nhánh riêng. Giữ từng Draft PR nhỏ, có bằng chứng kiểm thử và cách quay lui. Dùng dữ liệu tổng hợp và tích hợp giả lập khi kiểm thử. Giữ cổng an toàn, phạm vi dữ liệu và quy trình phê duyệt của dự án.

## 2. Điều kiện dừng

Chỉ dừng khi có ít nhất một điều kiện sau.

- Cần chủ dự án cấp quyền hoặc xác thực.
- Cần phê duyệt merge PR, chuyển giai đoạn hoặc triển khai production.
- Cần quyết định thay đổi nghiệp vụ hoặc phạm vi đã thống nhất.
- Có nguy cơ mất dữ liệu hoặc ảnh hưởng hệ thống thật.
- Phát sinh chi phí ngoài ngân sách đã duyệt.
- Có blocker thực sự sau khi đã thử các phương án khắc phục hợp lý.
- Đã hoàn thành toàn bộ mục tiêu được giao.

Việc chủ động thực thi tuân theo quyền truy cập, cổng nghiệm thu và yêu cầu phê duyệt của từng bước.

## 3. Báo cáo tiến độ sau mỗi tác vụ

Cuối mỗi lần chạy, báo cáo ngắn gọn bằng tiếng Việt theo mẫu.

```text
Tiến độ toàn dự án: .../100%.
Giai đoạn hiện tại: ...
Hạng mục hiện tại: .../10.
Tiến độ hạng mục hiện tại: ...%.
Công việc vừa hoàn thành: ...
Kết quả kiểm thử: PASS / FAIL / BLOCKED.
Công việc tiếp theo: ...
Chủ dự án cần thực hiện: Không cần thao tác / Cần phê duyệt / Cần cấp quyền.
```

Tính tỷ lệ với tổng trọng số của các tiêu chí đã đạt và có bằng chứng, chia cho tổng trọng số được duyệt của đúng phạm vi, rồi nhân 100. Khi chưa có trọng số tiến độ cho phạm vi đó, ghi **Chưa tính được** và nêu mốc có thể kiểm chứng. Ghi rõ phần đã lập trình, đã kiểm thử, đã merge và đã triển khai production. Chỉ ghi PASS cho kiểm tra đã thực sự đạt.

## 4. Gợi ý hành động tiếp theo

- Khi cần quyết định, nói ngắn gọn điều gì đang chờ, vì sao cần quyết định, và phương án khuyên chọn. Viết một câu lệnh hoàn chỉnh để chủ dự án có thể sao chép và gửi lại ngay.
- Khi đã đủ quyền và điều kiện, tự tiếp tục. Nếu môi trường buộc kết thúc phiên khi việc còn dở, cung cấp câu lệnh tiếp tục chính xác, nêu hạng mục, nhánh hoặc PR và mốc cần tiếp tục.

## 5. Quản lý tiến độ dài hạn

Cập nhật [PROGRESS.md](PROGRESS.md) sau mỗi tác vụ. Ghi hạng mục đã hoàn thành, đang triển khai, chưa thực hiện, việc kế tiếp, blocker, bằng chứng kiểm thử, trạng thái PR và phiên bản production đã xác minh. Nếu chưa xác minh được production, ghi rõ điều đó. Giữ lịch sử mốc đã nghiệm thu để phiên sau tiếp tục đúng vị trí.

## 6. Thực thi ngay

Áp dụng các quy tắc này từ tác vụ đang làm. Đối chiếu nhánh, commit, trạng thái PR và CI, việc đang chờ, quyền hạn và phê duyệt đã cấp. Thực hiện mọi bước còn đủ điều kiện trong phạm vi đã duyệt trước khi dừng.

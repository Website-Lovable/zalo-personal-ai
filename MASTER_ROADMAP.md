# Master Roadmap — Zalo AI V7.0

Lộ trình này ghi lại phạm vi, cổng nghiệm thu và thang điểm trong yêu cầu V7.0 đã thống nhất. Xem [PROGRESS.md](PROGRESS.md) để biết mốc thực tế và phê duyệt còn chờ.

## Mục tiêu và phạm vi

Nâng cấp Zalo AI thành nền tảng SaaS đa doanh nghiệp an toàn, ổn định và dễ bảo trì. Tận dụng kiến trúc hiện có để cải thiện bộ não AI, luồng khách hàng và CRS, tự động hóa có kiểm soát, trải nghiệm mobile-first và chi phí vận hành.

Dùng dữ liệu tổng hợp, mock provider và sandbox cho các bài thử. Mọi thay đổi có tác động tới GitHub cấp kho, dữ liệu thật, production, chính sách giá hoặc phạm vi nghiệp vụ cần đúng quyền và phê duyệt của chủ dự án. Duy trì các quy tắc kỹ thuật của repo. [CLAUDE.md](CLAUDE.md)

## Mười hạng mục

| Hạng mục | Phạm vi và bằng chứng cần chuẩn bị |
| --- | --- |
| 01. Môi trường phát triển an toàn | Dựng staging độc lập, CI/CD, bảo vệ nhánh, quản lý secret và kiểm thử tự động. Diễn tập sao lưu, khôi phục và rollback bằng dữ liệu tổng hợp. |
| 02. Bảo mật và quản trị dữ liệu | Rà soát xác thực, phân quyền, RBAC, cách ly tenant, phiên, mã hóa, consent, audit log và webhook. Đối chiếu các kiểm soát phù hợp với OWASP ASVS và xác minh trong logic ứng dụng. |
| 03. Ổn định hệ thống Zalo | Kiểm tra riêng OA, Bot và Zalo cá nhân. Xác minh nhận tin, chống trùng, xử lý sai thứ tự, khôi phục kết nối hợp lệ, retry, cảnh báo, bàn giao người thật và công tắc dừng AI. |
| 04. Kiến trúc dữ liệu và nghiệp vụ | Chuẩn hóa định danh, nguồn khách, hội thoại, bộ nhớ, consent, lead, lịch hẹn, bàn giao và nguồn gốc demo/thật. CRS là nguồn dữ liệu nghiệp vụ chính. Diễn tập migration tương thích ngược và phục hồi. |
| 05. Bộ não Zalo AI | Quản lý phiên bản và khả năng phục hồi bộ não. Cải thiện ngữ cảnh, tín hiệu mua, cá nhân hóa, bộ nhớ, định tuyến kỹ năng, tư vấn theo nguồn và chuyển người thật. Dùng bộ hội thoại chuẩn và đồng bộ quy tắc với tài liệu bộ não. |
| 06. Khách hàng, CRS và Sales | Hoàn thiện luồng từ hội thoại có consent đến thu lead, ghi và đọc lại CRS, xác nhận lịch hoặc bàn giao Sales. Kiểm thử lead trùng, bổ sung/rút consent, timeout, ghi không thành công, thiếu mã bàn giao, yêu cầu lặp và tin còn chờ khi Sales tiếp quản. |
| 07. UX/UI | Hoàn thiện hệ thống thiết kế, menu theo vai trò, hội thoại, hồ sơ khách, điều khiển AI, chăm sóc và bàn giao lead, cảnh báo và dashboard. Kiểm thử mobile-first ở 360, 390, 768 và 1440 px, cùng kích thước phù hợp khác. |
| 08. AI Automation | Workflow có điều kiện kích hoạt, đầu vào, quyền, giới hạn tần suất, phê duyệt, khóa chống thực thi trùng, retry, xử lý lỗi, audit và công tắc dừng. Tuân thủ consent và giới hạn kênh. |
| 09. Hiệu suất, chi phí và báo cáo | Đo thời gian AI, độ trễ API, tỷ lệ thành công, hàng đợi/retry, tỷ lệ lead/bàn giao, token, chi phí trên hội thoại và lead, và tải. Dùng baseline để đặt ngân sách, tận dụng định tuyến model và cache hiện có. |
| 10. Thương mại hóa SaaS | Hoàn thiện onboarding, tổ chức và người dùng, phân quyền theo gói, hạn mức, thanh toán sandbox, đối soát, vòng đời gói, chi phí theo khách và dữ liệu khi hủy dịch vụ. Chủ dự án phê duyệt giá, quyền lợi và việc bật thanh toán thật. |

## Cổng nghiệm thu

| Cổng | Yêu cầu |
| --- | --- |
| G0. Baseline | Xác định mã nguồn, kiến trúc, quyền truy cập, môi trường, kiểm thử và giới hạn xác minh. |
| G1. Nền tảng an toàn | Hạng mục 01–03 đạt tiêu chí hoàn thành. Có diễn tập phục hồi và xử lý hết các lỗi nghiêm trọng thuộc phạm vi. |
| G2. Nghiệp vụ đầu cuối | Hạng mục 04–07 hoàn thành. Kiểm thử luồng hội thoại, AI, khách hàng, CRS, lịch và Sales với dữ liệu thử. |
| G3. Automation và khả năng mở rộng | Hạng mục 08–09 hoàn thành. Kiểm thử tự động hóa, giới hạn, công tắc dừng, tải và chi phí. |
| G4. Thương mại hóa | Hạng mục 10 hoàn thành. Kiểm thử đa doanh nghiệp, phân gói và thanh toán trong sandbox. |

Chỉ chuyển giai đoạn khi cổng trước đạt tiêu chí và đã được duyệt theo quy chế dự án.

## Kiểm thử và điểm nghiệm thu

Từng hạng mục xác định tiêu chí hoàn thành và ma trận kiểm thử trước khi sửa. Chọn các ca unit, integration, contract, end-to-end, hồi quy, bảo mật, cách ly tenant, chống trùng, lỗi/phục hồi, migration/rollback, tải và UI theo phạm vi. Báo cáo PASS, FAIL và SKIP riêng, kèm bằng chứng và ảnh hưởng tới nghiệm thu.

| Tiêu chí nghiệm thu | Điểm tối đa |
| --- | ---: |
| Nghiệp vụ | 25 |
| Bảo mật và dữ liệu | 20 |
| Ổn định và phục hồi | 15 |
| Kiến trúc và chất lượng code | 10 |
| Kiểm thử và hồi quy | 10 |
| UX/UI | 10 |
| Hiệu suất và chi phí | 5 |
| Tài liệu và bảo trì | 5 |
| **Tổng** | **100** |

Mục tiêu nghiệm thu là từ 95/100 điểm, có bằng chứng cho từng tiêu chí. Lỗi nghiêm trọng, rò rỉ dữ liệu, lỗi hồi quy, thiếu rollback khả thi, thiếu kiểm thử luồng chính hoặc thiếu tiêu chí bắt buộc làm cổng liên quan ở trạng thái BLOCKED.

Bảng trên là trọng số chấm chất lượng nghiệm thu. Bản lộ trình đã duyệt chưa phân bổ trọng số tính tiến độ cho từng hạng mục hoặc mốc. Cho tới khi có phân bổ được duyệt, báo tỷ lệ là **Chưa tính được** và ghi bằng chứng của các mốc đã lập trình, kiểm thử, hợp nhất và triển khai.

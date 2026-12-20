# Zalo Personal AI Assistant

## Mục tiêu
Trợ lý AI trả lời tin nhắn Zalo thay chủ tài khoản, trên nhiều loại tài khoản (Zalo OA, Zalo Bot, Zalo cá nhân). Ứng dụng độc lập (multi-tenant SaaS), có cổng tích hợp vào AIVA Sales & Marketing System.

## Stack (đã phê duyệt)
Python 3.12+, Django 5.2 LTS, PostgreSQL 16+, Redis, Celery, Django Channels, DRF.
LLM: Anthropic Claude API qua LLMProvider (có MockProvider). KHÔNG dùng OpenAI.

## Tài liệu gốc (bắt buộc đọc trước khi code)
- docs/ZALO_AI_CLAUDE_CODE_BLUEPRINT.md (kiến trúc, models, API, phase)
- docs/ZALO_AI_CLAUDE_CODE_KICKOFF.md (quyết định đã chốt, hợp đồng tích hợp AIVA, lớp LLM)

- docs/BO_NAO_ZALO_AI.md ("bộ não": mọi quy tắc trả lời đã chốt). Mọi thay đổi cách AI trả lời phải thêm một dòng vào đây; test `test_brain_doc.py` giữ file khớp với prompt.

## Quy tắc bắt buộc
1. Mọi truy vấn dữ liệu phải scope theo tenant; có test chống rò rỉ chéo tenant.
2. Hệ thống đa tài khoản: zalo_oa và zalo_bot dùng API chính thức. zalo_personal dùng đăng nhập không chính thức theo quyết định của GĐ nhưng PHẢI cô lập trong apps/channels/providers/personal_unofficial/, mặc định tắt (flag), chỉ tài khoản của chính chủ tenant, tenant xác nhận rủi ro bằng văn bản, chỉ trả lời người nhắn trước, không gửi hàng loạt, có giới hạn tốc độ + công tắc dừng + tự dừng khi bị hạn chế. Chi tiết: Blueprint B2, Kickoff mục 3.
3. AI chỉ đề xuất; báo giá/chính sách giá/hợp đồng/nội dung gửi ngoài cần người duyệt. Tin chăm sóc do Sales AI soạn do nhân viên Sales phụ trách khách duyệt (owner_staff_ref).
4. Chỉ liên hệ khách có consent; lưu consent + nguồn + thời điểm.
5. CRS là nguồn sự thật về khách hàng; Zalo AI chỉ giữ bản sao hội thoại và đề xuất cập nhật.
6. data_origin = demo|real trên mọi bản ghi; dữ liệu demo không lẫn dữ liệu thật.
7. Audit log mọi thao tác quan trọng và mọi trao đổi với AIVA.
8. Token Zalo/khóa API mã hóa trong DB; không commit secrets; .env.example đầy đủ.
9. Tích hợp AIVA chỉ qua apps/integrations/aiva/, AIVA_INTEGRATION_MODE mặc định off; sandbox chỉ dữ liệu demo; live cần GĐ duyệt.
10. Mobile-first UI; tiếng Việt cho giao diện, tiếng Anh cho code/comment.
11. Mỗi Phase: kế hoạch → phạm vi → tiêu chí nghiệm thu → test → báo cáo. Không sang phase mới khi chưa được duyệt. Không merge vào main khi chưa được duyệt.

## Lệnh
- Test: `pytest -q` (coverage ≥ 80%)
- Chạy dev: `docker compose up`
- Lint: `ruff check . && ruff format --check .`
- Test sidecar Zalo cá nhân: `cd sidecar/zalo-personal && npm ci --ignore-scripts && npm test`

## Báo cáo cuối mỗi lần chạy (bắt buộc, ngắn gọn)
1. Tiến độ  2. Việc chưa hoàn thành (lý do, có cần xử lý ngay không)  3. Bước tiếp theo (nêu rõ việc + lý do để chủ dự án xác nhận; không hỏi chung chung)
(Mẫu báo cáo chi tiết hơn theo phase/cổng nghiệm thu: xem AGENTS.md mục 3 — đây là nguồn sự thật cho báo cáo, không tạo mẫu thứ hai.)

## Quy tắc tối ưu Token & Sổ nhịp tim (bổ sung, không thay thế AGENTS.md/PROGRESS.md)
- 1 đầu việc độc lập = 1 luồng mới sạch. Không nhét việc mới vào luồng cũ đã xong việc trước hoặc đã vượt ~15–20 triệu token.
- Tối đa 1–2 luồng song song, chỉ khi hoàn toàn độc lập về file/dữ liệu trên repo này.
- Luồng thực thi mặc định dùng Sonnet 5; chỉ bật Opus 4.6 thủ công, tạm thời, cho đúng 1 luồng khi thiết kế kiến trúc phức tạp (ví dụ thiết kế lại bộ não Zalo AI) hoặc Sonnet đã sửa lỗi 2 lần chưa dứt điểm.
- `HANDOFF.md` ở đây là bản tóm tắt siêu ngắn cho việc đổi luồng giữa phiên; `PROGRESS.md` + `MASTER_ROADMAP.md` vẫn là nguồn sự thật chính thức về tiến độ dự án — không ghi trùng, chỉ trỏ sang.
- `scripts/pre_check.py` đọc `SESSION_QUEUE.md` (0 token) trước khi kích hoạt bất kỳ nhịp chạy AI nền nào; không có việc PENDING thì dừng ngay.

## Ghi chú triển khai (Phase 1)
- Multi-tenancy: row-level (mọi model nghiệp vụ có FK `tenant`), cô lập qua `TenantMiddleware` + `TenantScopedViewSet` (`common/tenancy.py`). Không dùng schema-based.
- App `apps/channels` có app label `zalo_channels` để tránh trùng với thư viện Django Channels.
- Test chạy trên PostgreSQL khi có `DATABASE_URL`, ngược lại dùng SQLite (chỉ cho máy dev).

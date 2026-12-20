# BẢN BÀN GIAO DỰ ÁN — ZALO PERSONAL AI ASSISTANT (ZALO AI V7.0)
Cập nhật: 2026-12-20 15:10 | Luồng nguồn: Điều tra & sửa `pytest -q` treo + chuẩn hóa Tầng 4 (Phương án tối ưu Token) | Trạng thái: Đã mở Draft PR #90, chờ anh Sơn xem CI rồi duyệt

## 1. Mục tiêu & Quy tắc bất biến
- Trợ lý AI trả lời tin nhắn Zalo thay chủ tài khoản (Zalo OA / Zalo Bot / Zalo cá nhân), multi-tenant SaaS, có cổng tích hợp AIVA Sales & Marketing System.
- Stack đã phê duyệt: Python 3.12+, Django 5.2 LTS, PostgreSQL 16+, Redis, Celery, Django Channels, DRF. LLM qua `LLMProvider` (Anthropic Claude, có MockProvider) — KHÔNG dùng OpenAI.
- Mọi truy vấn dữ liệu phải scope theo tenant; kênh `zalo_personal` (đăng nhập không chính thức) mặc định tắt, cô lập trong `apps/channels/providers/personal_unofficial/`.
- Mỗi Phase: kế hoạch → phạm vi → tiêu chí nghiệm thu → test → báo cáo. **Không merge vào main khi chưa được duyệt** (quy tắc riêng của repo này, khác các repo anh em).
- Luồng thực thi mặc định dùng Sonnet 5; Opus chỉ bật thủ công tạm thời (xem `CLAUDE.md`).
- **File này KHÔNG thay thế `PROGRESS.md`/`MASTER_ROADMAP.md`** — đó vẫn là nguồn sự thật chính thức về tiến độ 10 hạng mục/cổng G1-G10. `HANDOFF.md` chỉ là bản tóm tắt siêu ngắn cho việc đổi luồng Claude Code/Cowork giữa các phiên tối ưu token.

## 2. Tài liệu, File, Repo & Link quan trọng
- `PROGRESS.md` — tiến độ thật (cập nhật 17/12/2026): Giai đoạn G1, hạng mục 01/10, chưa qua cổng G1.
- `MASTER_ROADMAP.md` — 10 hạng mục + cổng nghiệm thu.
- `AGENTS.md` — quy tắc chủ động thực thi, điều kiện dừng, mẫu báo cáo (nguồn sự thật cho báo cáo, không trùng với mẫu chung của HANDOFF.md này).
- `CLAUDE.md` — luật bất biến của repo, lệnh test/lint, stack đã duyệt, quy tắc Git riêng (PR trước, không tự merge). Vừa bổ sung mục "Quy tắc điều phối, Sổ nhịp tim & tối ưu Token".
- `docs/ZALO_AI_CLAUDE_CODE_BLUEPRINT.md`, `docs/ZALO_AI_CLAUDE_CODE_KICKOFF.md`, `docs/BO_NAO_ZALO_AI.md` — tài liệu gốc bắt buộc đọc trước khi sửa cách AI trả lời.
- `SESSION_QUEUE.md` — hàng đợi nhịp tim giữa các Agent (vừa khởi tạo, hiện đang rỗng).
- `scripts/pre_check.py` — script 0-token kiểm tra hàng đợi trước khi gọi AI (copy logic từ `aiva-marketing-ai`, đã chỉnh đường dẫn, đã test chạy đúng).
- `archive/SESSION_ARCHIVE.md` — nơi lưu log DONE cũ bị đẩy khỏi `SESSION_QUEUE.md` (không được agent nào đọc khi chạy nền).
- PR đang mở: https://github.com/Website-Lovable/zalo-personal-ai/pull/90 (Draft, nhánh `fix/test-timeout-tang4` → `main`).

## 3. Đã hoàn thành (Xong tới đâu)

### Theo PROGRESS.md (nguồn sự thật nghiệp vụ)
- Baseline G0 trong phạm vi Cloud, dựng staging, diễn tập sao lưu/phục hồi/rollback, kiểm chứng mất kết nối Redis với dữ liệu demo đã xong. Hạng mục 01/10 (Môi trường phát triển an toàn): 2 PR kỹ thuật đã merge, bảo vệ nhánh còn chờ phê duyệt.

### Phần A — Điều tra & sửa `pytest -q` treo ~88%
- **Nguyên nhân gốc đã xác nhận bằng `py-spy dump`** (không phải thiếu mock `httpx`/`requests` như giả định ban đầu): `tests/ui/*` dùng Playwright + `live_server` của pytest-django — fixture này là **session-scoped** (một máy chủ WSGI đa luồng dùng chung cho suốt phiên), còn hàng trăm test khác trước đó dùng `transaction=True` (flush DB thật mỗi test). Khi chạy **toàn bộ** `pytest -q` mà *không* set `DATABASE_URL` (rơi về SQLite — đúng thiết kế "chỉ cho máy dev" đã ghi trong `conftest.py`), SQLite chỉ cho 1 writer tại một thời điểm: các thread xử lý request của `live_server` và thread chính (đang flush DB cho test kế tiếp) giành khóa ghi của cùng 1 file `.sqlite3`. Dưới tải (~1300 test đã chạy trước đó), nhiều thread cùng kẹt trong extension C của `sqlite3` một lúc — kể cả đúng lúc thread giám sát của `pytest-timeout` cần chạy — nên có lúc treo nhiều phút mà cả `pytest-timeout` lẫn `timeout` của shell đều không chắc ngắt được. Kết nối mạng thật bị proxy từ chối tới `appzalo.aitangtoc.com`/`a.zdn.vn`/`v.zdn.vn`/`f1.photo.talk.zdn.vn` xuất hiện trong lúc chạy nhưng là trùng hợp (host tham chiếu có sẵn trong settings/test code, có timeout + try/except đầy đủ, không gây treo).
- **Đã sửa đúng gốc** (`tests/ui/conftest.py`): thêm `collect_ignore_glob = ["*"]` khi DB là SQLite — tests/ui chỉ chạy khi có Postgres thật (đúng với cách job CI "ui" vẫn chạy). Không sửa bất kỳ assertion/dữ liệu test nào.
- **Đã thêm `pytest-timeout`** (60s/test, `timeout_method = "thread"`) vào `pyproject.toml`/`requirements-dev.txt` làm lưới an toàn lâu dài, không phải vá tạm.
- **Đã chạy lại TOÀN BỘ `pytest -q` thật, xác nhận không treo:**
  - Không set `DATABASE_URL` (SQLite): xong trong ~56s, exit code 0, coverage 95.47% (28 test `tests/ui` bị skip đúng thiết kế mới).
  - Có `DATABASE_URL` trỏ Postgres (đúng như CI thật): **1458/1458 test PASS** trong ~230s, coverage 95.52%, bao gồm 30 test `tests/ui` chạy thật qua Playwright.
  - Lưu ý: gặp 1 lần fail lẻ `test_switched_off_kind_and_daily_cap` (apps/ops) khi chạy toàn bộ trên SQLite — chạy riêng/chạy lại đều PASS; nghi flake thứ tự/cache-key có sẵn từ trước, **chưa sửa** vì ngoài phạm vi được giao.

### Phần B — Tầng 4
- Đã tạo `HANDOFF.md` (file này), `SESSION_QUEUE.md`, `archive/SESSION_ARCHIVE.md`, `scripts/pre_check.py` (đã `py_compile` + chạy thử thật).
- Đã thêm mục "Quy tắc điều phối, Sổ nhịp tim & tối ưu Token" vào cuối `CLAUDE.md`, không xóa nội dung cũ; `scripts/pre_check.py` không đọc `PROGRESS.md`/`MASTER_ROADMAP.md`/`archive/` — các file đó là nguồn sự thật nghiệp vụ, tách biệt cơ chế heartbeat 0-token này.

## 4. Đang làm dở & Lỗi cần tránh
- PR #90 hiện là **Draft**, nhánh `fix/test-timeout-tang4`, chưa merge (đúng quy tắc riêng của repo này). CI thật (job "test" + "ui" trên GitHub Actions, dùng Postgres) chưa xác nhận xong trong phiên này — anh Sơn cần tự xem kết quả CI trên PR trước khi quyết định merge.
- Flake `test_switched_off_kind_and_daily_cap` (apps/ops) nêu ở mục 3 — chưa điều tra sâu, có thể là cache/counter dùng chung giữa 2 test không liên quan.
- Hạng mục 01/10 (PROGRESS.md): bảo vệ nhánh còn chờ phê duyệt; chưa xác minh phiên bản production đang chạy; chưa script hóa thao tác Zalo cá nhân lặp lại nào (ngoài phạm vi Tầng 4 — cần quyền truy cập thật, để phiên sau).
- Chưa đụng tới `zalo-personal`/sidecar hay bất kỳ logic nghiệp vụ nào — đúng phạm vi được giao.

## 5. Kế hoạch bước tiếp theo (Ưu tiên 1 → 2 → 3)
1. Anh Sơn xem CI trên PR #90, xác nhận cả 2 job "test" và "ui" xanh trên Postgres, rồi tự quyết định Ready-for-review/merge.
2. Nếu muốn, mở luồng riêng điều tra flake `test_switched_off_kind_and_daily_cap`.
3. Tiếp tục đúng theo `MASTER_ROADMAP.md`/`PROGRESS.md` cho phần nghiệp vụ — không đổi phạm vi qua file tối ưu token này.
4. Dán khối "Quy tắc điều phối..." vào Thiết lập → Hướng dẫn trên UI Claude.ai cho dự án này nếu muốn đồng bộ với các repo anh em (anh Sơn tự bấm).

## 6. Lệnh kích hoạt luồng mới
> "Đọc `AGENTS.md`, `PROGRESS.md`, `MASTER_ROADMAP.md`, `CLAUDE.md` và `HANDOFF.md` này, xác nhận đã nắm bối cảnh trong 3 dòng rồi bắt tay làm ngay Bước 1."

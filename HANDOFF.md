# BẢN BÀN GIAO DỰ ÁN — ZALO PERSONAL AI ASSISTANT
Cập nhật: 2026-12-20 15:10 | Luồng nguồn: Điều tra test treo + chuẩn hóa Tầng 4 (Phương án tối ưu Token) | Trạng thái: Đã mở Draft PR, chờ anh Sơn duyệt CI

## 1. Mục tiêu & Quy tắc bất biến
- Trợ lý AI trả lời tin nhắn Zalo thay chủ tài khoản (Zalo OA / Zalo Bot / Zalo cá nhân), multi-tenant SaaS, có cổng tích hợp AIVA Sales & Marketing System.
- Stack đã phê duyệt: Python 3.12+, Django 5.2 LTS, PostgreSQL 16+, Redis, Celery, Django Channels, DRF. LLM qua `LLMProvider` (Anthropic Claude, có MockProvider) — KHÔNG dùng OpenAI.
- Mọi truy vấn dữ liệu phải scope theo tenant; kênh `zalo_personal` (đăng nhập không chính thức) mặc định tắt, cô lập trong `apps/channels/providers/personal_unofficial/`.
- Mỗi Phase: kế hoạch → phạm vi → tiêu chí nghiệm thu → test → báo cáo. **Không merge vào main khi chưa được duyệt** (quy tắc riêng của repo này, khác các repo anh em).
- Luồng thực thi mặc định dùng Sonnet 5; Opus chỉ bật thủ công tạm thời (xem `CLAUDE.md`).

## 2. Tài liệu, File, Repo & Link quan trọng
- `CLAUDE.md` — luật bất biến của repo, lệnh test/lint, stack đã duyệt, quy tắc Git riêng (PR trước, không tự merge). Vừa bổ sung mục "Quy tắc điều phối, Sổ nhịp tim & tối ưu Token" (vừa thêm hôm nay).
- `docs/ZALO_AI_CLAUDE_CODE_BLUEPRINT.md`, `docs/ZALO_AI_CLAUDE_CODE_KICKOFF.md`, `docs/BO_NAO_ZALO_AI.md` — tài liệu gốc bắt buộc đọc trước khi sửa cách AI trả lời.
- `SESSION_QUEUE.md` — hàng đợi nhịp tim giữa các Agent (vừa khởi tạo, hiện đang rỗng).
- `scripts/pre_check.py` — script 0-token kiểm tra hàng đợi trước khi gọi AI (vừa tạo, copy logic từ `aiva-marketing-ai`, đã chỉnh đường dẫn và test chạy đúng).
- `archive/SESSION_ARCHIVE.md` — nơi lưu log DONE cũ bị đẩy khỏi `SESSION_QUEUE.md` (không được agent nào đọc khi chạy nền).
- PR đang mở: nhánh `fix/test-timeout-tang4` → `main` (xem mục 6 để lấy link).

## 3. Đã hoàn thành (Xong tới đâu)

### Phần A — Điều tra & sửa `pytest -q` treo ~88%
- **Nguyên nhân gốc đã xác nhận** (không phải thiếu mock `httpx`/`requests`): `tests/ui/*` dùng Playwright + `live_server` của pytest-django — fixture này là **session-scoped** (một máy chủ WSGI đa luồng dùng chung cho suốt phiên), còn hàng trăm test khác trước đó dùng `transaction=True` (flush DB thật mỗi test). Khi chạy **toàn bộ** `pytest -q` mà *không* set `DATABASE_URL` (rơi về SQLite — theo đúng thiết kế "SQLite chỉ cho máy dev" đã ghi trong `conftest.py`), SQLite chỉ cho 1 writer tại một thời điểm: các thread xử lý request của `live_server` và thread chính (đang flush DB cho test kế tiếp) giành khóa ghi của cùng 1 file `.sqlite3`. Dưới tải (~1300 test đã chạy trước đó), nhiều thread cùng kẹt trong extension C của `sqlite3` một lúc — kể cả đúng lúc thread giám sát của `pytest-timeout` cần chạy — nên có lúc treo nhiều phút mà **cả `pytest-timeout` lẫn `timeout` của shell đều không chắc ngắt được** (đã tái hiện và xác nhận bằng `py-spy dump`: nhiều thread `process_request_thread` kẹt trong `JWTAuthentication.get_user` → SQLite cursor, không phải mạng).
  Chạy đúng `tests/ui` **cùng với Postgres** (đúng như job CI "ui" thật đã làm) thì xong trong ~50s, không treo: đã tái hiện và xác nhận trực tiếp trong phiên này. Kết nối mạng thật bị proxy từ chối tới `appzalo.aitangtoc.com`, `a.zdn.vn`, `v.zdn.vn`, `f1.photo.talk.zdn.vn` xuất hiện trong lúc chạy nhưng **không phải nguyên nhân treo** — đó là các tham chiếu host Zalo thật có sẵn trong settings/test code (vd. `CLUSTER_PUBLIC_STATUS_URL`), bị proxy của môi trường audit chặn tức thì (403, không phải treo DNS/TCP), đã rà soát từng chỗ dùng và xác nhận đều có timeout + try/except hợp lý, không phải lỗi thiếu mock.
- **Đã sửa đúng gốc** (`tests/ui/conftest.py`): thêm `collect_ignore_glob = ["*"]` khi `settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"` — tests/ui chỉ chạy khi có Postgres thật (đúng với cách job CI "ui" vẫn chạy: cài Playwright + `pytest tests/ui` trên service Postgres riêng). Trên SQLite, các test này được bỏ qua tức thì thay vì có nguy cơ treo. Không sửa bất kỳ assertion/dữ liệu test nào.
- **Đã thêm `pytest-timeout`** (yêu cầu bắt buộc, không phải vá tạm): `requirements-dev.txt` thêm `pytest-timeout>=2.3`; `pyproject.toml` thêm `timeout = 60`, `timeout_method = "thread"` vào `[tool.pytest.ini_options]` (phương thức "thread" được chọn vì đã kiểm chứng nó hoạt động ổn định hơn "signal" khi có nhiều luồng/socket; khi test vượt 60s, mọi thread được dump stack rồi tiến trình bị buộc thoát — không còn treo vô hạn trong CI dù xảy ra kiểu kẹt nào khác trong tương lai).
- **Đã chạy lại TOÀN BỘ `pytest -q` thật, xác nhận không treo:**
  - Không set `DATABASE_URL` (SQLite, đúng lệnh anh Sơn/audit trước đã chạy): xong trong **~56s**, exit code 0, 0 lỗi (28 test `tests/ui` được bỏ qua đúng như thiết kế mới, coverage 95.47%).
  - Có `DATABASE_URL` trỏ Postgres (đúng như CI thật): **1458/1458 test PASS**, xong trong ~230s, coverage 95.52%, bao gồm cả 30 test `tests/ui` chạy thật qua Playwright.
  - Lưu ý: khi chạy lại SQLite lần đầu gặp 1 lần fail lẻ `test_switched_off_kind_and_daily_cap` (apps/ops) — chạy riêng file này PASS, chạy lại toàn bộ lần 2 cũng PASS. Đây là flake thứ tự/cache-key có sẵn từ trước (không liên quan tới thay đổi của phần A/B), **chưa sửa** vì ngoài phạm vi việc được giao — nêu để anh Sơn biết, có thể giao riêng một luồng khác nếu muốn điều tra.

### Phần B — Tầng 4
- Đã tạo `HANDOFF.md` (file này), `SESSION_QUEUE.md`, `archive/SESSION_ARCHIVE.md`, `scripts/pre_check.py` (đã chạy `python3 -m py_compile` và chạy thử thật, in đúng "Không có việc PENDING. Dừng, không gọi AI." khi hàng đợi rỗng).
- Đã thêm mục "Quy tắc điều phối, Sổ nhịp tim & tối ưu Token" vào cuối `CLAUDE.md` của chính repo, không xóa nội dung cũ.

## 4. Đang làm dở & Lỗi cần tránh
- PR hiện là **Draft**, đang ở nhánh `fix/test-timeout-tang4`, chưa merge (đúng quy tắc riêng của repo này). CI thật (job "test" + "ui" trên GitHub Actions, dùng Postgres) chưa chạy xong trong phiên này — anh Sơn cần tự xem kết quả CI trên PR trước khi quyết định merge.
- Flake `test_switched_off_kind_and_daily_cap` (apps/ops, liên quan cảnh báo/daily cap) nêu ở mục 3 — chưa điều tra sâu, có thể là cache/counter dùng chung giữa 2 test không liên quan.
- Chưa đụng tới `zalo-personal`/sidecar hay bất kỳ logic nghiệp vụ nào — đúng phạm vi được giao (chỉ sửa cấu hình test + tạo file điều phối Tầng 4).

## 5. Kế hoạch bước tiếp theo (Ưu tiên 1 → 2 → 3)
1. Anh Sơn xem CI trên Draft PR (link ở mục 6), xác nhận cả 2 job "test" và "ui" xanh trên Postgres, rồi tự quyết định chuyển Ready-for-review / merge (agent không tự làm theo đúng quy tắc riêng của repo).
2. Nếu anh Sơn muốn, mở luồng riêng điều tra flake `test_switched_off_kind_and_daily_cap`.
3. Dán khối "Quy tắc điều phối..." vào mục Thiết lập → Hướng dẫn của dự án trên UI Claude.ai nếu muốn đồng bộ với các repo anh em (việc này anh Sơn tự bấm).

## 6. Lệnh kích hoạt luồng mới
> "Đọc file `HANDOFF.md` và `CLAUDE.md` này, xác nhận đã nắm bối cảnh trong 3 dòng và bắt tay làm ngay Bước 1."

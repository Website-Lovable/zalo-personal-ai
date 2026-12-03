# Vận hành Zalo AI trên hai máy (một máy chạy, một máy dự phòng)

Quyết định của chủ dự án ngày 03/12/2026: **không thuê cơ sở dữ liệu chung**. SONNGUYEN là máy
chính, PC-02 là máy dự phòng. Hai máy cùng bật, nhưng **tại mỗi thời điểm chỉ một máy phục vụ**.

## Cách hoạt động

| | Máy đang hoạt động | Máy dự phòng |
|---|---|---|
| Trang web qua Cloudflare (tunnel) | Chạy | Tắt |
| Phiên đăng nhập Zalo (sidecar) | Giữ phiên, nhận và gửi tin | Không giữ phiên, từ chối mọi lệnh gửi |
| Celery worker + beat (AI trả lời, việc định kỳ) | Chạy | Tắt |
| Sao lưu cơ sở dữ liệu | 10 phút/lần vào thư mục chung | Không |
| Cơ sở dữ liệu | Của riêng máy này | Của riêng máy này (nạp bản sao lưu khi lên thay) |

Dịch vụ `cluster` (lệnh `manage.py cluster_guard`) ở mỗi máy hỏi trang công khai
`https://appzalo.aitangtoc.com/cluster/status/` mỗi 5 giây:

- **Cloudflare báo 530 (lỗi 1033, không máy nào phục vụ)** liên tục 30 giây (máy chính) hoặc
  5 phút (máy phụ) → máy đó lên thay. Trước khi lên, nếu thư mục sao lưu có bản của máy kia mới hơn
  bản của chính nó, nó nạp bản đó (dữ liệu cũ của nó được giữ lại trong file `pre_restore_*.sql.gz`).
- **Máy kia đang trả lời** → máy dự phòng cứ đứng yên. Nếu một máy đang hoạt động thấy máy kia
  cũng trả lời (hai máy cùng chạy), nó nhường ngay.
- **Máy đang hoạt động không thấy chính mình trên trang công khai quá 2 phút** (mạng nhà mất) →
  nó tự nhường, đóng phiên Zalo, để máy kia lên thay mà không giành phiên Zalo.
- **Không đọc được trang (mạng của chính máy đó mất)** → không bao giờ là lý do để lên thay.

Máy dự phòng chưa có dữ liệu và chưa có bản sao lưu nào thì **không** lên thay (để không phục vụ
một ứng dụng trống).

## Đánh đổi (đã nêu với chủ dự án)

- Khi máy chính chết, trang và Zalo AI tắt khoảng **5–6 phút** rồi máy phụ mới lên.
- Máy phụ chạy bằng bản sao lưu gần nhất: **có thể mất tối đa ~10–15 phút dữ liệu** gần nhất
  (tin nhắn khách vẫn còn trên Zalo, chỉ thiếu trong ứng dụng).
- Tin trả lời AI đang chờ gửi (5 giây–5 phút) trên máy chết sẽ mất; máy mới tự gửi lại những tin
  còn trong dữ liệu đã nạp và mỗi lượt gửi chỉ chạy một lần.
- Phiên Zalo chuyển sang máy kia không cần quét lại QR, nhưng nếu máy phụ ở mạng khác (IP khác),
  Zalo có thể hỏi xác minh; khi đó kênh tự dừng như mọi dấu hiệu hạn chế khác.
- Muốn không mất dữ liệu và chuyển trong ~1 phút thì cần cơ sở dữ liệu chung (VPS/đám mây) — phần
  khóa trong code đã sẵn cho hướng đó.

## Yêu cầu trên mỗi máy

1. Docker Desktop, Git, thư mục ứng dụng (ví dụ `C:\Users\<tên>\zalo-personal-ai`) cùng phiên bản code.
2. **File `.env` chép từ SONNGUYEN** (giống hệt `ENCRYPTION_KEY`, `ZALO_PERSONAL_SIDECAR_SECRET`,
   `ANTHROPIC_API_KEY`...). Khác `ENCRYPTION_KEY` thì máy phụ không mở được phiên Zalo.
3. Google Drive for desktop đăng nhập **cùng một tài khoản** trên cả hai máy (thư mục chung mặc định
   `G:\My Drive\zalo-backups`), hoặc một thư mục chia sẻ khác truyền vào `-SyncFolder`.

## Bật chế độ hai máy

Mở PowerShell **Run as Administrator** trong thư mục ứng dụng:

```powershell
# SONNGUYEN (máy chính) — script hỏi trước khi tắt dịch vụ Windows "Cloudflared"
.\deploy\windows\bat-che-do-2-may.ps1 -NodeName SONNGUYEN -Main
# PC-02 (máy phụ)
.\deploy\windows\bat-che-do-2-may.ps1 -NodeName PC-02
```

Script ghi cấu hình vào `.env` (`COMPOSE_FILE` thêm `docker-compose.cluster.yml`, nên lệnh deploy
quen thuộc `docker compose up -d --build` vẫn dùng được), lấy token tunnel (`cloudflared tunnel token`
trên SONNGUYEN), tắt dịch vụ Windows Cloudflared (tunnel giờ chạy trong Docker, service `tunnel`),
tạo tác vụ đồng bộ sao lưu mỗi 2 phút rồi khởi động.

Kiểm tra: `http://localhost:8000/cluster/status/` trên từng máy (`leader: true` = máy đang hoạt
động) hoặc `https://appzalo.aitangtoc.com/cluster/status/` (`node` = máy đang phục vụ).

## Khi máy chính sống lại: chuyển về

Máy chính bật lại sẽ **tự đứng dự phòng** vì thấy PC-02 đang phục vụ (không tự giành lại, để dữ
liệu không lệch). Khi muốn chuyển về, trên PC-02:

```powershell
.\deploy\windows\chuyen-ve-may-chinh.ps1
```

Script sao lưu lần cuối, chờ 3 phút cho bản sao lưu sang máy chính, rồi PC-02 nhường. Máy chính
thấy trang không ai phục vụ, nạp bản sao lưu của PC-02 rồi lên thay (tổng cộng ~4 phút).

## Cập nhật phiên bản (deploy)

Hai máy phải chạy cùng phiên bản code (cấu trúc dữ liệu trong bản sao lưu phải khớp). Cập nhật
máy dự phòng trước, máy đang hoạt động sau, cách nhau vài phút. Deploy máy đang hoạt động dưới
30 giây không gây đổi máy (máy phụ chờ 5 phút).

## Tắt chế độ hai máy

```powershell
.\deploy\windows\tat-che-do-2-may.ps1   # trên máy muốn giữ lại (Run as Administrator)
```

## Sự cố

- `docker compose logs cluster` — vì sao máy lên/nhường (cũng ghi audit `cluster.promoted`,
  `cluster.demoted`, `cluster.restored`).
- `docker compose logs backup` — sao lưu / nạp dữ liệu.
- `docker compose logs tunnel` — tunnel bật/tắt.
- Máy phụ không lên thay: kiểm tra thư mục `zalo-backups` của nó có file `zalo_ai_SONNGUYEN_*.sql.gz`
  mới không (tác vụ "ZaloAI-DongBoSaoLuu" chỉ chạy khi đã đăng nhập Windows).

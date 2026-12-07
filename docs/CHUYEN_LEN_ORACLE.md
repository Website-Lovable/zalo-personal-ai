# Chuyển Zalo AI lên Oracle Cloud (miễn phí)

Quyết định của anh Sơn (07/12/2026): chạy trên **Oracle Cloud Always Free, vùng Singapore**,
thử bằng **tài khoản Zalo phụ** 3-5 ngày trước khi chuyển tài khoản chính.

## Gói miễn phí (tra ngày 07/12/2026)
- Máy ARM Ampere A1: 2 nhân, 12 GB RAM (Oracle giảm từ 4 nhân/24 GB vào 10/2026), 200 GB ổ, 10 TB băng thông ra/tháng.
- Máy "nhàn" 7 ngày liền (CPU, mạng, RAM đều dưới 20%) có thể bị Oracle thu hồi.
  Cách tránh: nâng tài khoản lên **Pay As You Go**, vẫn 0đ nếu không vượt giới hạn miễn phí.
- Nguồn: https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm

## Rủi ro
1. **IP máy chủ (Singapore) thay cho IP nhà**: Zalo có thể đá phiên, bắt quét lại QR, hoặc hạn chế tài khoản.
   Vì thế thử bằng tài khoản phụ trước. Nếu Zalo chặn, dùng VPS Việt Nam (có phí) hoặc giữ máy nhà.
2. Oracle hay báo "Out of capacity" cho máy ARM ở Singapore: thử tạo lại vào giờ khác.
3. Chỉ có một máy chủ: SONNGUYEN nên được giữ làm máy dự phòng (docs/VAN_HANH_2_MAY.md).

## Bước 1 — Anh tự làm (khoảng 15 phút)
1. Vào https://cloud.oracle.com/free → Start for free. Cần email, số điện thoại, thẻ Visa/Master để xác minh
   (Oracle tạm giữ một khoản nhỏ rồi hoàn lại).
2. **Home Region: chọn "Singapore"**. Chọn xong không đổi được.
3. Sau khi vào được bảng điều khiển: Billing → Upgrade to Pay As You Go (tránh bị thu hồi máy; vẫn 0đ).
4. Báo em để em hướng dẫn tạo máy, hoặc anh tạo theo Bước 2.

## Bước 2 — Tạo máy
Compute → Instances → Create instance:
- Image: **Canonical Ubuntu 24.04** (bản aarch64).
- Shape: **Ampere → VM.Standard.A1.Flex, 2 OCPU, 12 GB**.
- Boot volume: 100 GB.
- SSH key: tải khoá về máy anh (giữ kỹ, không gửi qua chat).
- Mạng: không cần mở cổng nào ngoài SSH (22). Web đi qua Cloudflare Tunnel, chỉ kết nối ra ngoài.

## Bước 3 — Cài đặt (em làm qua SSH hoặc anh dán một lệnh)
```bash
curl -fsSL https://raw.githubusercontent.com/website-lovable/zalo-personal-ai/main/deploy/oracle/cai-dat.sh -o cai-dat.sh
bash cai-dat.sh
```
Script cài Docker, thêm 4 GB swap, đặt giờ Việt Nam, tải code về `~/zalo-personal-ai`.

## Bước 4 — Chạy thử bằng tài khoản phụ (song song, khách không bị ảnh hưởng)
- Cơ sở dữ liệu **mới, trống** trên đám mây (không chép DB thật), để không có hai máy cùng giữ một phiên Zalo.
- Tạo tunnel thử (ví dụ `appzalo-thu.aitangtoc.com`) và đặt trong `.env`:
  ```
  COMPOSE_FILE=docker-compose.yml:docker-compose.override.yml:docker-compose.cloud.yml
  PUBLIC_HOST=appzalo-thu.aitangtoc.com
  CLOUDFLARE_TUNNEL_TOKEN=<token tunnel thử>
  BACKUP_DIR=/home/ubuntu/zalo-backups
  ANTHROPIC_API_KEY=... (và các khoá khác như trên SONNGUYEN)
  ```
- `docker compose up -d --build`, đăng nhập, tạo kênh Zalo cá nhân, quét QR bằng tài khoản phụ.
  Nếu tài khoản phụ đang chạy trên SONNGUYEN thì ngắt kênh đó trên SONNGUYEN trước.
- Theo dõi 3-5 ngày: có bị đá phiên, bắt xác minh, hạn chế gửi tin không; trợ lý trả lời đủ không.

## Bước 5 — Chuyển hẳn (khi thử ổn, khách gián đoạn khoảng 5-10 phút)
1. Trên SONNGUYEN (PowerShell, thư mục `C:\Users\Dell\zalo-personal-ai`), sao lưu DB:
   ```
   docker compose exec db sh -c "pg_dump -U zalo zalo_ai | gzip > /tmp/zalo_ai_chuyen.sql.gz"
   docker compose cp db:/tmp/zalo_ai_chuyen.sql.gz .
   ```
   rồi chép file `zalo_ai_chuyen.sql.gz` sang máy chủ (scp).
2. Chép `.env` của SONNGUYEN sang máy chủ. **Giữ nguyên `ENCRYPTION_KEY`**, nếu không sẽ không giải mã được token Zalo.
   Đổi `PUBLIC_HOST=appzalo.aitangtoc.com`, `CLOUDFLARE_TUNNEL_TOKEN=<token tunnel appzalo>`.
3. Trên máy chủ: `docker compose up -d --build`, rồi `bash deploy/scripts/restore_db.sh zalo_ai_chuyen.sql.gz`.
4. Trên SONNGUYEN: `docker compose stop` (để hai nơi không cùng giữ phiên Zalo) và dừng dịch vụ Windows "Cloudflared".
5. Trên máy chủ, container `tunnel` nhận tên miền appzalo.aitangtoc.com. Kiểm tra trang web và gửi thử tin Zalo.
6. Nếu Zalo đòi, vào Kênh Zalo → "Quét lại mã QR".

## Quay lại máy nhà (nếu cần)
Trên máy chủ `docker compose stop`; trên SONNGUYEN khôi phục bản sao lưu mới nhất từ máy chủ, `docker compose up -d`,
bật lại dịch vụ Windows "Cloudflared".

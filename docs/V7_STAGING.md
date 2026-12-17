# Staging Zalo AI V7.0

Staging chạy trên một máy có Docker Engine, Compose v2 hỗ trợ `up --wait` và Python 3. Máy build cần truy cập registry và kho gói. Sau khi build, các container Django, PostgreSQL và Redis chỉ kết nối qua mạng nội bộ của project `zalo-ai-staging`. Sidecar có loopback riêng và ở trạng thái standby. Stack này không công bố cổng máy chủ và chỉ dùng dữ liệu tổng hợp.

## Dựng và kiểm tra

Chạy tại thư mục gốc repo.

```bash
bash deploy/scripts/staging.sh check
bash deploy/scripts/staging.sh up
bash deploy/scripts/staging.sh smoke
bash deploy/scripts/staging.sh ps
```

Lệnh `up` dùng riêng `docker-compose.staging.yml`. Preflight kiểm tra cấu hình thực tế trước khi build hoặc khởi động, bao gồm provider giả lập, đích PostgreSQL/Redis, network, volume, và trạng thái Sidecar. Mặc định `docker compose up` nạp `docker-compose.override.yml`, trong đó bật Zalo thật và Anthropic. Hãy dùng launcher trên để dựng staging.

Web chạy migration rồi tạo tenant `AIVA Demo` nếu chưa có. Lệnh `smoke` kiểm tra Django, PostgreSQL, Redis, trang quản trị, đăng nhập demo, đọc dữ liệu demo và một heartbeat đi từ beat qua worker tới Redis. Lệnh có thể chờ tới 80 giây cho heartbeat đầu tiên. Nó cũng xác nhận Sidecar trả 409 standby cho yêu cầu gửi thử có chữ ký trong loopback riêng.

Dùng lệnh sau để lấy log khi container báo lỗi. Chỉ chia sẻ phần liên quan sau khi rà soát thông tin nhạy cảm.

```bash
docker compose -p zalo-ai-staging --env-file .env.staging -f docker-compose.staging.yml logs --tail 100
```

## Khóa và dữ liệu

Launcher tạo `.env.staging` với quyền 600. File này lưu khóa Django/JWT/Fernet, mật khẩu PostgreSQL, khóa ký Sidecar và mật khẩu tài khoản demo. Git và Docker build context bỏ qua file này. Cấu hình staging lấy các giá trị từ file riêng này để tránh việc shell hoặc file `.env` của dự án chèn cấu hình môi trường khác. Giữ file cùng vòng đời volume PostgreSQL staging, không thay giá trị bằng khóa production và không in nội dung vào CI hoặc báo cáo.

PostgreSQL có volume staging riêng. Redis dùng bộ nhớ tạm nên hàng đợi có thể mất khi container được tạo lại. Các ứng dụng dùng cùng một checkout để build. PostgreSQL và Redis được ghim theo digest. Image app và Sidecar dùng Dockerfile và khai báo phụ thuộc của repo. Với Codex Cloud, launcher có thể chuyển CA qua BuildKit secret để xác minh TLS trong bước build. CA không được ghi vào image.

## Dừng và thay đổi phiên bản

```bash
bash deploy/scripts/staging.sh down
```

Lệnh dừng gỡ các container và mạng staging, giữ lại volume PostgreSQL để lần chạy sau dùng tiếp. Trước khi thử một phiên bản có migration, chuẩn bị bản sao staging có thể khôi phục. Quay về commit và image trước chỉ phù hợp nếu schema tương thích. Diễn tập phục hồi dữ liệu và rollback có lỗi smoke thuộc PR kế tiếp của hạng mục 01.

CI chạy cùng lệnh `up` và `smoke`. Nhánh triển khai hoặc quy tắc duyệt GitHub thuộc quyền của chủ dự án.

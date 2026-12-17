# Sao lưu, khôi phục và rollback Zalo AI V7.0

## Diễn tập cách ly

Chạy từ thư mục gốc repo. CI sử dụng cùng lệnh với Docker và dữ liệu demo.

```bash
bash deploy/scripts/staging.sh up
bash deploy/scripts/recovery_drill.sh
```

Bài diễn tập tạo project Docker tạm, database và volume riêng. Nó chạy script deploy, backup và restore với probe HTTP nội bộ. Probe từ chối một candidate đã qua readiness để kiểm tra rollback. Bài thử còn kiểm tra dump lỗi gzip, dump lỗi SQL, migration áp dụng một bước rồi thất bại, và chuyển sang bản khôi phục sau khi đối chiếu dữ liệu. Project tạm và các tag thử được dọn khi kết thúc. Dữ liệu staging có vòng đời riêng.

## Xác nhận bản phát hành

1. Đặt lịch bảo trì. Deploy tạm dừng web, Celery worker/beat và Sidecar để sao lưu trước khi migrate. Script giữ khóa `flock` trên thư mục triển khai để ngăn hai lượt deploy chạy đồng thời.
2. Chạy quy trình Deploy đã được phê duyệt với gói phát hành có bản cập nhật này. Sau khi PostgreSQL và Redis sẵn sàng và Django qua kiểm tra cấu hình, script dừng các dịch vụ ghi và tạo dump. File được công bố dưới tên `.sql.gz` sau khi kiểm tra luồng gzip và dấu kết thúc `pg_dump`.
3. Script chạy readiness và smoke trên tag mới. `.deployed-tag` ghi tag xác nhận gần nhất và chỉ được thay thế khi cả hai kiểm tra đạt. Nếu ứng viên lỗi trước khi thử migration, script khởi động tag cũ và kiểm tra lại. Lệnh vẫn trả mã lỗi để GitHub Actions đánh dấu lượt phát hành thất bại.
4. Khi đã thử migration, `.deploy-migration-pending` giữ tag đang cần kiểm tra và chặn deploy tiếp theo. Nếu migration hoặc smoke thất bại, script dừng các dịch vụ ứng dụng để người vận hành đối chiếu schema và dữ liệu. Rollback tự động áp dụng cho image trong cùng cấu hình Compose hiện hành. Hãy kiểm tra cả thay đổi cấu hình hoặc stack trước khi quay về một gói phát hành cũ.

## Khôi phục và kiểm tra trước khi chuyển database

Dùng dump PostgreSQL đáng tin cậy từ `backup.sh` hoặc `backup_loop.sh` của dự án. Chọn bản sao lưu trước sự cố và xác nhận `ENCRYPTION_KEY` khớp với dữ liệu đã mã hóa. Giữ PostgreSQL chạy trong lúc các dịch vụ ghi được tạm dừng.

```bash
backup_path=backups/zalo_ai-YYYYMMDDTHHMMSSZ.RANDOM.sql.gz
bash deploy/scripts/restore_db.sh --production "$backup_path"
```

Với stack staging, dùng `--staging`. Gọi script với chỉ đường dẫn file dùng dịch vụ `db` của `docker-compose.yml` dành cho môi trường phát triển. Script kiểm tra gzip, nạp SQL với `ON_ERROR_STOP` trong một transaction vào database mới có tiền tố `restore_`, kiểm tra lịch sử migration và đếm dữ liệu chính. Nếu nạp hoặc kiểm tra thất bại, script dọn database vừa tạo. Lệnh khôi phục giữ database gốc và cấu hình kết nối hiện tại của ứng dụng.

1. Ghi lại tên database mới. Đối chiếu số bản ghi và dữ liệu nghiệp vụ với bản sao lưu đã chọn. Xác minh migration trên bản khôi phục tương thích với tag cần chạy. Kiểm tra ứng dụng với bản sao phục hồi trong môi trường cách ly trước khi yêu cầu chuyển database production.
2. Sau khi người có thẩm quyền duyệt việc chuyển, lưu tên database gốc và cấu hình hiện hành. Đổi `POSTGRES_DB` trong cấu hình triển khai sang database đã xác minh. Đặt `IMAGE_TAG` là tag đã chọn. Chạy `docker compose -f docker-compose.prod.yml --env-file .env.production run --rm --no-deps web python manage.py migrate --check` trước khi bật lại các dịch vụ ghi. Sau khi chúng khởi động, kiểm tra database mà web đang dùng, readiness, smoke HTTP và thao tác đọc dữ liệu. Giữ database gốc để đối chiếu.
3. Sau khi hoàn tất kiểm tra, người vận hành cập nhật tag được xác nhận và gỡ `.deploy-migration-pending`. Nếu kiểm tra cuối thất bại, giữ dịch vụ ghi ở trạng thái dừng để quyết định hướng phục hồi tiếp theo.

Ghi lại thời gian gián đoạn và thời điểm bản sao lưu trong mỗi lần diễn tập. Số đo của stack demo phản ánh môi trường thử. Ngưỡng RPO/RTO cho production cần được chốt dựa trên dữ liệu vận hành.

<#
Trả việc về MÁY CHÍNH sau khi máy phụ đã thay (xem docs/VAN_HANH_2_MAY.md, mục "Chuyển về").
Chạy trên MÁY PHỤ đang hoạt động, khi máy chính đã bật lại và Docker trên đó đã chạy:
  .\deploy\windows\chuyen-ve-may-chinh.ps1

  1. Sao lưu lần cuối dữ liệu của máy phụ và đẩy lên thư mục chung.
  2. Chờ ~3 phút cho Google Drive tải lên và máy chính kéo về.
  3. Máy phụ nhường; máy chính thấy trang không ai phục vụ, nạp bản sao lưu đó rồi lên thay.
#>
param([int]$WaitSeconds = 180)
$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path (Join-Path $PSScriptRoot "..\.."))

Write-Host "[1/3] Sao lưu lần cuối..."
docker compose exec -T backup sh /scripts/backup_loop.sh once
if ($LASTEXITCODE -ne 0) { throw "Sao lưu lần cuối thất bại: CHƯA chuyển. Xem: docker compose logs backup" }
Start-ScheduledTask -TaskName "ZaloAI-DongBoSaoLuu" -ErrorAction SilentlyContinue

Write-Host "[2/3] Chờ $WaitSeconds giây cho bản sao lưu sang máy chính..."
Start-Sleep -Seconds $WaitSeconds

Write-Host "[3/3] Máy phụ nhường quyền..."
docker compose exec -T cluster python manage.py cluster_guard --standby
Write-Host "Xong. Trong ~1 phút máy chính sẽ nạp dữ liệu mới và phục vụ lại. Kiểm tra: https://appzalo.aitangtoc.com/cluster/status/"

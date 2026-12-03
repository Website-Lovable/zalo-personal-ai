<#
Tắt chế độ hai máy, quay về MỘT máy như trước (chạy "Run as Administrator" trên máy muốn giữ lại):
  .\deploy\windows\tat-che-do-2-may.ps1
Gỡ cấu hình hai máy khỏi .env, bật lại dịch vụ Windows "Cloudflared" nếu có, xóa tác vụ đồng bộ,
dừng hai dịch vụ cluster/tunnel trong Docker rồi khởi động lại ứng dụng.
LƯU Ý: nếu máy kia đang là máy hoạt động, dữ liệu mới nằm ở máy kia: chuyển về trước.
#>
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Repo
$EnvFile = Join-Path $Repo ".env"
docker compose rm -sf cluster tunnel 2>$null
$keys = "CLUSTER_NODE_NAME", "CLUSTER_PREFERRED", "COMPOSE_FILE"
$lines = Get-Content $EnvFile -Encoding UTF8 | Where-Object { $line = $_; -not ($keys | Where-Object { $line -match "^\s*$_\s*=" }) }
[IO.File]::WriteAllLines($EnvFile, $lines, (New-Object Text.UTF8Encoding($false)))
Unregister-ScheduledTask -TaskName "ZaloAI-DongBoSaoLuu" -Confirm:$false -ErrorAction SilentlyContinue
$svc = Get-Service -Name Cloudflared -ErrorAction SilentlyContinue
if ($svc) {
    Set-Service Cloudflared -StartupType Automatic
    Start-Service Cloudflared
    Write-Host "Đã bật lại dịch vụ Cloudflared."
}
docker compose up -d --build
Write-Host "Đã quay về chế độ một máy."

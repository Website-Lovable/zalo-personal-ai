<#
Bật chế độ HAI MÁY (một máy chạy, một máy dự phòng) — xem docs/VAN_HANH_2_MAY.md.

Chạy bằng PowerShell "Run as Administrator", trong thư mục ứng dụng:
  Máy chính :  .\deploy\windows\bat-che-do-2-may.ps1 -NodeName SONNGUYEN -Main
  Máy phụ   :  .\deploy\windows\bat-che-do-2-may.ps1 -NodeName PC-02

Script làm:
  1. Kiểm tra .env (máy phụ phải chép .env từ máy chính: cùng ENCRYPTION_KEY, khóa API...).
  2. Ghi vào .env: tên máy, máy chính/phụ, COMPOSE_FILE, token tunnel, thư mục sao lưu.
  3. Nếu máy có dịch vụ Windows "Cloudflared": hỏi rồi dừng + tắt tự khởi động
     (tunnel giờ chạy trong Docker và CHỈ chạy ở máy đang hoạt động).
  4. Tạo tác vụ đồng bộ bản sao lưu với thư mục chung (mặc định Google Drive) mỗi 2 phút.
  5. docker compose up -d --build và in trạng thái.
#>
param(
    [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9-]{1,40}$')][string]$NodeName,
    [switch]$Main,
    [string]$TunnelToken = "",
    [string]$SyncFolder = "G:\My Drive\zalo-backups",
    [string]$TunnelId = "e995b056-4920-4eca-a60d-3d4c68334e8c"
)
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Repo
$EnvFile = Join-Path $Repo ".env"
$LocalBackups = Join-Path (Split-Path $Repo -Parent) "zalo-backups"

function Set-EnvLine([string]$Key, [string]$Value) {
    $lines = @()
    if (Test-Path $EnvFile) { $lines = Get-Content $EnvFile -Encoding UTF8 }
    $lines = @($lines | Where-Object { $_ -notmatch "^\s*$([regex]::Escape($Key))\s*=" })
    $lines += "$Key=$Value"
    [IO.File]::WriteAllLines($EnvFile, $lines, (New-Object Text.UTF8Encoding($false)))
}
function Get-EnvValue([string]$Key) {
    if (-not (Test-Path $EnvFile)) { return "" }
    $line = Get-Content $EnvFile -Encoding UTF8 | Where-Object { $_ -match "^\s*$([regex]::Escape($Key))\s*=" } | Select-Object -Last 1
    if ($line) { return ($line -split "=", 2)[1].Trim() } else { return "" }
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Hãy mở PowerShell bằng 'Run as Administrator' rồi chạy lại." }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Chưa có Docker Desktop trên máy này." }

# 1. .env
if (-not (Test-Path $EnvFile)) {
    throw "Chưa có file .env. Chép .env từ máy chính sang $EnvFile (phải giống hệt: ENCRYPTION_KEY, ZALO_PERSONAL_SIDECAR_SECRET, ANTHROPIC_API_KEY...)."
}
if (-not (Get-EnvValue "ENCRYPTION_KEY")) { Write-Warning ".env không có ENCRYPTION_KEY: máy phụ sẽ không giải mã được phiên Zalo của máy chính." }

# 2. Settings
if (-not $TunnelToken) { $TunnelToken = Get-EnvValue "CLOUDFLARE_TUNNEL_TOKEN" }
if (-not $TunnelToken -and (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    try { $TunnelToken = (& cloudflared tunnel token $TunnelId 2>$null | Select-Object -Last 1).Trim() } catch { }
}
if (-not $TunnelToken) { $TunnelToken = Read-Host "Dán token của tunnel appzalo (Cloudflare Zero Trust > Networks > Tunnels)" }
if (-not $TunnelToken) { throw "Thiếu token tunnel." }

New-Item -ItemType Directory -Force -Path $LocalBackups | Out-Null
Set-EnvLine "CLUSTER_NODE_NAME" $NodeName
Set-EnvLine "CLUSTER_PREFERRED" ($(if ($Main) { "true" } else { "false" }))
Set-EnvLine "CLOUDFLARE_TUNNEL_TOKEN" $TunnelToken
Set-EnvLine "COMPOSE_FILE" "docker-compose.yml;docker-compose.override.yml;docker-compose.cluster.yml"
Set-EnvLine "COMPOSE_PROFILES" "personal"
Set-EnvLine "BACKUP_DIR" $LocalBackups
Write-Host "Đã ghi cấu hình hai máy vào .env (máy: $NodeName, chính: $([bool]$Main))."

# 3. Windows Cloudflared service -> replaced by the Docker tunnel
$svc = Get-Service -Name Cloudflared -ErrorAction SilentlyContinue
if ($svc) {
    Write-Host ""
    Write-Host "Máy này có dịch vụ Windows 'Cloudflared' (trạng thái: $($svc.Status))."
    Write-Host "Ở chế độ hai máy, tunnel chạy trong Docker và chỉ ở máy đang hoạt động; dịch vụ này phải tắt,"
    Write-Host "nếu không nó sẽ luôn nhận khách kể cả khi máy này đang dự phòng."
    $ok = Read-Host "Dừng và tắt tự khởi động dịch vụ Cloudflared? (y/N)"
    if ($ok -eq "y") {
        Stop-Service Cloudflared -ErrorAction SilentlyContinue
        Set-Service Cloudflared -StartupType Disabled
        Write-Host "Đã tắt dịch vụ Cloudflared (bật lại: .\deploy\windows\tat-che-do-2-may.ps1)."
    } else {
        Write-Warning "Dịch vụ Cloudflared vẫn chạy: chế độ hai máy sẽ KHÔNG an toàn cho tới khi tắt nó."
    }
}

# 4. Backup sync with the shared folder
$syncScript = Join-Path $PSScriptRoot "dong-bo-sao-luu.ps1"
if (Test-Path (Split-Path $SyncFolder -Qualifier)) {
    New-Item -ItemType Directory -Force -Path $SyncFolder | Out-Null
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$syncScript`" -Local `"$LocalBackups`" -Shared `"$SyncFolder`""
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 2)
    Register-ScheduledTask -TaskName "ZaloAI-DongBoSaoLuu" -Action $action -Trigger $trigger -User $env:USERNAME -RunLevel Limited -Force | Out-Null
    Start-ScheduledTask -TaskName "ZaloAI-DongBoSaoLuu"
    Write-Host "Đã tạo tác vụ đồng bộ sao lưu mỗi 2 phút: $LocalBackups <-> $SyncFolder"
} else {
    Write-Warning "Không thấy ổ của $SyncFolder (Google Drive chưa cài/đăng nhập?). Bản sao lưu sẽ không sang được máy kia."
}

# 5. Start
docker compose up -d --build
Start-Sleep -Seconds 20
try {
    $status = Invoke-RestMethod -Uri "http://localhost:8000/cluster/status/" -TimeoutSec 10
    Write-Host ("Trạng thái: máy {0}, đang hoạt động = {1}" -f $status.node, $status.leader)
} catch {
    Write-Warning "Chưa đọc được http://localhost:8000/cluster/status/ (web có thể đang khởi động). Xem: docker compose ps"
}
Write-Host "Xong. Máy chính lên thay sau ~30 giây khi trang web không ai phục vụ; máy phụ sau ~5 phút."

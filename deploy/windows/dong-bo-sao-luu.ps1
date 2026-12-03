<# Đồng bộ hai chiều bản sao lưu Zalo AI giữa thư mục máy và thư mục chung (Google Drive).
   Tác vụ "ZaloAI-DongBoSaoLuu" chạy mỗi 2 phút (do bat-che-do-2-may.ps1 tạo).
   Chỉ chép file hoàn chỉnh zalo_ai_*.sql.gz; xóa file quá 3 ngày ở cả hai nơi. #>
param([Parameter(Mandatory = $true)][string]$Local, [Parameter(Mandatory = $true)][string]$Shared)
$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Force -Path $Local, $Shared | Out-Null
robocopy $Local $Shared "zalo_ai_*.sql.gz" /XO /R:1 /W:2 /NP /NJH /NJS | Out-Null
robocopy $Shared $Local "zalo_ai_*.sql.gz" /XO /R:1 /W:2 /NP /NJH /NJS | Out-Null
$limit = (Get-Date).AddDays(-3)
foreach ($dir in @($Local, $Shared)) {
    Get-ChildItem -Path $dir -Filter "zalo_ai_*.sql.gz" -File -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -lt $limit } | Remove-Item -Force -ErrorAction SilentlyContinue
}
exit 0

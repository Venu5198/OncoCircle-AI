# Automated MongoDB + AES-256-GCM Storage Snapshot Backup for OncoCircle AI
# Schedule via Windows Task Scheduler (e.g. nightly 02:00 AM)
param(
    [string]$BackupRoot = ".\backups",
    [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$dest = Join-Path $BackupRoot $stamp
New-Item -ItemType Directory -Force -Path $dest | Out-Null

Write-Host "[1/3] Dumping MongoDB database (lan_messenger)..."
docker --context default exec lan-messenger-mongo mongodump --db lan_messenger --archive=/tmp/mongo.archive.gz --gzip
if ($LASTEXITCODE -ne 0) { throw "mongodump failed" }
docker --context default cp "lan-messenger-mongo:/tmp/mongo.archive.gz" (Join-Path $dest "mongo.archive.gz")
docker --context default exec lan-messenger-mongo rm -f /tmp/mongo.archive.gz

Write-Host "[2/3] Archiving encrypted ./storage vault..."
if (Test-Path ".\storage") {
    Compress-Archive -Path ".\storage\*" -DestinationPath (Join-Path $dest "encrypted_storage.zip") -Force
}

Write-Host "[3/3] Pruning backups older than $KeepDays days..."
Get-ChildItem $BackupRoot -Directory | Where-Object { $_.CreationTime -lt (Get-Date).AddDays(-$KeepDays) } | Remove-Item -Recurse -Force

Write-Host "Backup complete: $dest"

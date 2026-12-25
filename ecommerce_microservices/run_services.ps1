param(
    [int]$ProductPort = 8001,
    [int]$OrderPort = 8002,
    [string]$MongoUrl = "mongodb://127.0.0.1:27017"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $Root
$PyExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PyExe)) {
    $PyExe = "python"
}

Write-Host "Starting Product Service on port $ProductPort and Order Service on port $OrderPort..."
$env:MONGODB_URL = $MongoUrl
$env:PRODUCT_PORT = "$ProductPort"
$env:ORDER_PORT = "$OrderPort"
$env:PRODUCT_SERVICE_URL = "http://127.0.0.1:$ProductPort"

$p1 = Start-Process -FilePath $PyExe -ArgumentList "-m", "uvicorn", "product_service.main:app", "--host", "0.0.0.0", "--port", "$ProductPort" -WorkingDirectory $Root -PassThru
$p2 = Start-Process -FilePath $PyExe -ArgumentList "-m", "uvicorn", "order_service.main:app", "--host", "0.0.0.0", "--port", "$OrderPort" -WorkingDirectory $Root -PassThru

Write-Host "Product Service Swagger: http://127.0.0.1:$ProductPort/docs (PID $($p1.Id))"
Write-Host "Order Service Swagger:   http://127.0.0.1:$OrderPort/docs (PID $($p2.Id))"

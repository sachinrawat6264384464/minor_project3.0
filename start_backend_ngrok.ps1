# Exhibition Startup Script: Starts FastAPI Backend (port 8000) and Ngrok Tunnel
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RepoRoot "backend"

Write-Host "Starting ResearchLens.ai FastAPI Backend on http://0.0.0.0:8000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$BackendDir'; & 'C:\Python314\python.exe' -m uvicorn app.main:app --host 0.0.0.0 --port 8000"

Start-Sleep -Seconds 3

Write-Host "Starting Ngrok HTTP Tunnel forwarding port 8000 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "ngrok http 8000"

Start-Sleep -Seconds 4
try {
    $tunnels = Invoke-RestMethod -Uri "http://127.0.0.1:4040/api/tunnels"
    $publicUrl = ($tunnels.tunnels | Where-Object { $_.proto -eq "https" } | Select-Object -First 1).public_url
    if ($publicUrl) {
        Write-Host ""
        Write-Host "Ngrok Public Backend URL: $publicUrl" -ForegroundColor Yellow
        Write-Host "API Base URL for Vercel (NEXT_PUBLIC_API_URL): $publicUrl/api/v1" -ForegroundColor Yellow
    }
} catch {
    Write-Host "Ngrok inspector starting at http://127.0.0.1:4040 - check the ngrok window for your HTTPS URL." -ForegroundColor Gray
}

# Starts the internal LPPM recommendation sidecar on http://127.0.0.1:8100
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "No .venv found. Run .\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $python -m uvicorn app.main:app --host 127.0.0.1 --port 8100

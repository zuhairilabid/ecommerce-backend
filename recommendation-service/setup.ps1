# Creates the virtual environment, installs dependencies, and downloads the
# local ONNX model into .\models. No Hugging Face token is needed.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment..."
    python -m venv .venv
}

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
Write-Host "Installing dependencies..."
& $python -m pip install --upgrade pip --quiet
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed."
}

Write-Host ""
Write-Host "Preparing local embedding model (~120 MB, downloaded once)..."
& $python download_model.py
if ($LASTEXITCODE -ne 0) {
    throw "Model download failed. Fix the error above, then run .\setup.ps1 again."
}

Write-Host ""
Write-Host "Done. Start the sidecar with:  .\run.ps1" -ForegroundColor Green

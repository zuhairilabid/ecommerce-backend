# Creates the virtual environment and installs dependencies.
# No Hugging Face token is needed: the model runs locally from ONNX.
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

Write-Host ""
Write-Host "Done. Start the sidecar with:  .\run.ps1" -ForegroundColor Green
Write-Host "The first start downloads the quantized model (~120 MB) into .\models."

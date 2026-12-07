$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

Write-Host "=== Building WO4U_ID_Patcher_v1.0.0.exe ===" -ForegroundColor Cyan

if (-not (Test-Path "data\translations_id.json")) {
    throw "Missing data\translations_id.json. Export dictionary first."
}

# Clean old build artifacts
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
if (Test-Path "WO4U_ID_Patcher_v1.0.0.spec") { Remove-Item -Force "WO4U_ID_Patcher_v1.0.0.spec" }

python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "WO4U_ID_Patcher_v1.0.0" `
    --add-data "data\translations_id.json;data" `
    --exclude-module "pythonnet" `
    --exclude-module "clr" `
    "patcher\main.py"

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$ExePath = Join-Path $RepoRoot "dist\WO4U_ID_Patcher_v1.0.0.exe"
$SizeMB = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
Write-Host "Build SUCCEEDED: $ExePath ($SizeMB MB)" -ForegroundColor Green

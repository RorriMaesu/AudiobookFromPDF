<#
.SYNOPSIS
    First-time Windows setup for AudiobookFromPDF on a non-system drive.
.DESCRIPTION
    Creates an isolated .venv with all caches redirected off C:, installs desktop
    dependencies, optionally links a local ComfyUI portable folder (Qwen3-TTS,
    ACE-Step 1.5, Whisper), and runs a headless startup check.
#>
param(
    [string]$PortableAI = ""
)

$ErrorActionPreference = "Stop"
$root = (Get-Location).Path
if ([IO.Path]::GetPathRoot($root).TrimEnd('\') -in @('C:', $env:SystemDrive)) {
    throw "Open this repository on a non-system drive (not C:) before running setup."
}

$env:TMP = $env:TEMP = Join-Path $root ".local\temp"
$env:PIP_CACHE_DIR = Join-Path $root ".local\cache\pip"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONUTF8 = "1"
New-Item -ItemType Directory -Force -Path $env:TEMP, $env:PIP_CACHE_DIR | Out-Null

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "Creating virtual environment in .venv..." -ForegroundColor Cyan
    python -B -m venv .venv
}

Write-Host "Installing Windows desktop dependencies..." -ForegroundColor Cyan
& $venvPy -B -m pip install --upgrade pip
& $venvPy -B -m pip install -r (Join-Path $root "requirements-desktop.txt")

if ($PortableAI) {
    $resolved = (Resolve-Path $PortableAI).Path
    $cfg = @{ portable = $resolved } | ConvertTo-Json -Compress
    Set-Content -Path (Join-Path $root ".local\qwen.json") -Value $cfg -Encoding utf8
    Set-Content -Path (Join-Path $root ".local\music.json") -Value $cfg -Encoding utf8
    Write-Host "Linked local AI portable folder: $resolved" -ForegroundColor Green
}

Write-Host "Verifying Listening Studio startup..." -ForegroundColor Cyan
& $venvPy -B (Join-Path $root "studio\main.py") --check
Write-Host "Setup complete. Launch the app anytime with Start-Studio.cmd." -ForegroundColor Green

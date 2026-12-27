<#
.SYNOPSIS
    Build a portable, self-contained Windows folder release of AudiobookFromPDF.
.DESCRIPTION
    Keeps all build caches off C:, generates a crisp Windows .ico from theme.app_icon(),
    builds dist\AudiobookFromPDF\AudiobookFromPDF.exe with PyInstaller (onedir portable
    layout), and verifies startup with --check.
#>
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ([IO.Path]::GetPathRoot($root).TrimEnd('\') -in @('C:', $env:SystemDrive)) {
    throw "Build from a non-system drive (not C:)."
}

$work = Join-Path $root ".work\build"
$dist = Join-Path $root "dist"
New-Item -ItemType Directory -Force -Path $work, $dist | Out-Null

$env:TMP = $env:TEMP = $work
$env:PYINSTALLER_CONFIG_DIR = Join-Path $work "pyinstaller-cache"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONUTF8 = "1"

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "Generating application icon..." -ForegroundColor Cyan
$icoPath = Join-Path $work "studio.ico"
& $py -B -c "import sys; sys.path.insert(0, r'$root\studio'); from PySide6.QtWidgets import QApplication; from theme import app_icon; app = QApplication([]); icon = app_icon(); pix = icon.pixmap(128, 128); pix.save(r'$icoPath', 'ICO')"

Write-Host "Building portable Windows folder..." -ForegroundColor Cyan
$specPath = Join-Path $root "packaging\AudiobookFromPDF.spec"
& $py -B -c "import os, sys
def ok(p):
    if not p: return True
    try:
        for name in os.listdir(p):
            if name.endswith('.egg-info'):
                open(os.path.join(p, name, 'PKG-INFO'), 'rb').close()
        return True
    except OSError:
        return False
sys.path = [p for p in sys.path if ok(p)]
import PyInstaller.__main__ as m
m.run(['--noconfirm','--clean','--workpath', r'$work', '--distpath', r'$dist', r'$specPath'])"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

# Keep studio scripts directly under dist\AudiobookFromPDF\studio so external portable Python workers
# (Qwen3-TTS, ACE-Step 1.5, Whisper) can invoke studio\jobs.py and studio\music.py cleanly.
$bundledStudio = Join-Path $dist "AudiobookFromPDF\studio"
New-Item -ItemType Directory -Force -Path $bundledStudio | Out-Null
Copy-Item -Path (Join-Path $root "studio\*.py") -Destination $bundledStudio -Force

$exe = Join-Path $dist "AudiobookFromPDF\AudiobookFromPDF.exe"
if (-not (Test-Path $exe)) { throw "Build finished without producing $exe" }

Write-Host "Verifying packaged executable..." -ForegroundColor Cyan
$env:AUDIOBOOK_DATA = Join-Path $work "pkg-check-data"
& $exe --check
if ($LASTEXITCODE -ne 0) { throw "Packaged executable failed --check ($LASTEXITCODE)" }
Write-Host "Portable Windows build ready: $exe" -ForegroundColor Green

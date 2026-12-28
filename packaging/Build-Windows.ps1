<#
.SYNOPSIS
    Build the lean Windows desktop bundle, Portable ZIP, and native Setup Wizard (.exe).
.DESCRIPTION
    Keeps all build caches off C:, generates a crisp Windows .ico from theme.app_icon(),
    builds dist\AudiobookFromPDF\AudiobookFromPDF.exe with PyInstaller, verifies BOTH
    --check and frozen --worker startup cleanly, packages dist\AudiobookFromPDF-Portable-win-x64.zip,
    and compiles the native Windows Setup Wizard dist\AudiobookFromPDF-Setup.exe.
#>
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ([IO.Path]::GetPathRoot($root).TrimEnd('\') -in @('C:', $env:SystemDrive)) {
    throw "Build from a non-system drive (not C:)."
}

$work = Join-Path $root ".work\build"
$dist = Join-Path $root "dist"
$dotnetHome = Join-Path $work "dotnet-home"
New-Item -ItemType Directory -Force -Path $work, $dist, $dotnetHome | Out-Null

$env:TMP = $env:TEMP = $work
$env:PYINSTALLER_CONFIG_DIR = Join-Path $work "pyinstaller-cache"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONUTF8 = "1"
$env:DOTNET_CLI_HOME = $dotnetHome
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = "1"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
$env:NUGET_PACKAGES = Join-Path $work "nuget-packages"

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "1/5 Generating application icon..." -ForegroundColor Cyan
$icoPath = Join-Path $work "studio.ico"
& $py -B -c "import sys; sys.path.insert(0, r'$root\studio'); from PySide6.QtWidgets import QApplication; from theme import app_icon; app = QApplication([]); icon = app_icon(); pix = icon.pixmap(128, 128); pix.save(r'$icoPath', 'ICO')"
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed ($LASTEXITCODE)" }

Write-Host "2/5 Building lean Windows desktop folder (PyInstaller)..." -ForegroundColor Cyan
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

# Keep studio scripts directly under dist\AudiobookFromPDF\studio so optional external
# GPU Python runtimes (Qwen3-TTS, ACE-Step 1.5, Whisper) can invoke studio\jobs.py cleanly.
$appDir = Join-Path $dist "AudiobookFromPDF"
$bundledStudio = Join-Path $appDir "studio"
New-Item -ItemType Directory -Force -Path $bundledStudio | Out-Null
Copy-Item -Path (Join-Path $root "studio\*.py") -Destination $bundledStudio -Force

$exe = Join-Path $appDir "AudiobookFromPDF.exe"
if (-not (Test-Path $exe)) { throw "Build finished without producing $exe" }

Write-Host "3/5 Verifying packaged executable (--check and frozen --worker)..." -ForegroundColor Cyan
$checkData = Join-Path $work "pkg-check-data"
& $py -B -c "import json, os, subprocess, sys
env = dict(os.environ, AUDIOBOOK_DATA=r'$checkData')
r = subprocess.run([r'$exe', '--check'], env=env, capture_output=True, text=True, timeout=60)
print('  --check rc:', r.returncode, r.stdout.strip(), r.stderr.strip())
if r.returncode != 0:
    sys.exit(r.returncode or 1)
# Verify frozen worker mode handles JSON requests over stdin/stdout even with console=False
p = subprocess.Popen([r'$exe', '--worker'], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
out, err = p.communicate(json.dumps({'action': 'unknown_probe'}) + '\n', timeout=30)
print('  --worker rc:', p.returncode, 'stdout lines:', len(out.splitlines()))
if 'STUDIO ' not in out:
    print('  --worker stderr:', err, file=sys.stderr)
    sys.exit(2)
"
if ($LASTEXITCODE -ne 0) { throw "Packaged executable verification failed ($LASTEXITCODE)" }

Write-Host "4/5 Packaging Portable ZIP and installer payload..." -ForegroundColor Cyan
$payloadZip = Join-Path $work "AudiobookFromPDF-Payload.zip"
$portableZip = Join-Path $dist "AudiobookFromPDF-Portable-win-x64.zip"
Remove-Item -Force -ErrorAction SilentlyContinue $payloadZip, $portableZip

Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($appDir, $payloadZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)

# Portable ZIP includes portable.flag so it saves studio-config.json beside the executable.
$portableStage = Join-Path $work "portable-stage"
if (Test-Path $portableStage) { Remove-Item -Recurse -Force $portableStage }
Copy-Item -Path $appDir -Destination $portableStage -Recurse
Set-Content -Path (Join-Path $portableStage "portable.flag") -Value "portable" -Encoding Ascii
[System.IO.Compression.ZipFile]::CreateFromDirectory($portableStage, $portableZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)
Remove-Item -Recurse -Force $portableStage

Write-Host "5/5 Compiling native Windows Setup Wizard (AudiobookFromPDF-Setup.exe)..." -ForegroundColor Cyan
$installerProj = Join-Path $root "packaging\installer\AudiobookFromPDFSetup.csproj"
$installerObj = Join-Path $work "installer-obj"
$installerOut = Join-Path $work "installer-publish"
$nugetAppData = Join-Path $work "appdata"
New-Item -ItemType Directory -Force -Path (Join-Path $nugetAppData "NuGet") | Out-Null
Copy-Item -Path (Join-Path $root "packaging\installer\NuGet.Config") -Destination (Join-Path $nugetAppData "NuGet\NuGet.Config") -Force
$prevAppData = $env:APPDATA
$prevLocalAppData = $env:LOCALAPPDATA
$env:APPDATA = $nugetAppData
$env:LOCALAPPDATA = Join-Path $work "localappdata"
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $installerObj, $installerOut
& dotnet publish $installerProj -c Release -r win-x64 `
    -p:TargetPlatformDisplayName=Windows `
    -p:BaseIntermediateOutputPath="$installerObj\" `
    -p:OutputPath="$installerOut\" `
    -p:PublishDir="$installerOut\publish\" `
    --no-self-contained
$dotnetRc = $LASTEXITCODE
$env:APPDATA = $prevAppData
$env:LOCALAPPDATA = $prevLocalAppData
if ($dotnetRc -ne 0) { throw "Installer build failed ($dotnetRc)" }

$setupBuilt = Join-Path $installerOut "publish\AudiobookFromPDF-Setup.exe"
$setupDest = Join-Path $dist "AudiobookFromPDF-Setup.exe"
Copy-Item -Path $setupBuilt -Destination $setupDest -Force

$appMb = [Math]::Round(((Get-ChildItem $appDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
$zipMb = [Math]::Round(((Get-Item $portableZip).Length / 1MB), 1)
$setupMb = [Math]::Round(((Get-Item $setupDest).Length / 1MB), 1)
Write-Host ""
Write-Host "Build complete!" -ForegroundColor Green
Write-Host "  Desktop folder : $appDir ($appMb MB)" -ForegroundColor Green
Write-Host "  Portable ZIP   : $portableZip ($zipMb MB)" -ForegroundColor Green
Write-Host "  Setup Wizard   : $setupDest ($setupMb MB)" -ForegroundColor Green

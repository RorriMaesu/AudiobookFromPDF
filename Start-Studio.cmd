@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
if exist "dist\AudiobookFromPDF\AudiobookFromPDF.exe" (
  if /i "%1"=="--packaged" (
    shift
    start "" "dist\AudiobookFromPDF\AudiobookFromPDF.exe" %*
    exit /b 0
  )
)
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -B -c "import importlib.util as u, sys;sys.exit(any(u.find_spec(x) is None for x in ('PySide6','pymupdf','win32com','imageio_ffmpeg','numpy')))" >nul 2>&1
if errorlevel 1 (
  echo Desktop dependencies are missing.
  echo Run powershell -ExecutionPolicy Bypass -File Setup-Windows.ps1 first.
  pause
  exit /b 1
)
"%PY%" -B studio\main.py %*
if errorlevel 1 pause

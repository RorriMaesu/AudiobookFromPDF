@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -B -c "import importlib.util as u, sys;sys.exit(any(u.find_spec(x) is None for x in ('PySide6','pymupdf','win32com','imageio_ffmpeg')))" >nul 2>&1
if errorlevel 1 (
  echo Install the desktop dependencies first. See docs\11-Desktop.md.
  pause
  exit /b 1
)
"%PY%" -B studio\main.py %*
if errorlevel 1 pause

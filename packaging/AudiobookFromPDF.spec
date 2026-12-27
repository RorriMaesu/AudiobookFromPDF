# -*- mode: python ; coding: utf-8 -*-
"""Portable Windows folder build for AudiobookFromPDF (keeps all temp/data off C:)."""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent
STUDIO = ROOT / "studio"

datas = [(str(p), "studio") for p in sorted(STUDIO.glob("*.py"))]
datas += collect_data_files("imageio_ffmpeg")

hiddenimports = [
    "audio", "check_audio", "export_ui", "findings", "jobs", "medical",
    "mixing", "music", "music_ui", "narration", "pacing", "policy",
    "pronunciation_ui", "qwen_fast", "reader", "review", "setup_ui",
    "speaker", "speech_diff", "speech_options", "speech_scan",
    "storage", "terms", "theme", "window", "worker",
    "win32com.client", "win32com.client.dynamic", "pywintypes",
]

icon_file = ROOT / ".work" / "build" / "studio.ico"

a = Analysis(
    [str(STUDIO / "main.py")],
    pathex=[str(STUDIO)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch", "transformers", "diffusers", "whisper", "matplotlib", "tkinter",
        "scipy", "numba", "llvmlite", "pandas", "pyarrow", "pygame", "pythonnet",
        "clr", "pygments", "cryptography", "bcrypt", "fsspec", "PIL", "IPython",
        "jupyter", "pytest", "sympy", "cv2",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AudiobookFromPDF",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(icon_file) if icon_file.is_file() else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AudiobookFromPDF",
)

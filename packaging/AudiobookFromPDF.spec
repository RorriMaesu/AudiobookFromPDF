# -*- mode: python ; coding: utf-8 -*-
"""Lean portable Windows folder build for AudiobookFromPDF (keeps all temp/data off C:)."""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent
STUDIO = ROOT / "studio"

datas = [(str(p), "studio") for p in sorted(STUDIO.glob("*.py"))]
datas += collect_data_files("imageio_ffmpeg")

hiddenimports = [
    "audio", "check_audio", "diagnostics", "director", "export_ui", "findings", "jobs",
    "medical", "mixing", "model_manager", "music", "music_ui", "narration",
    "onboarding_ui", "pacing", "policy", "power", "pronunciation_ui",
    "queue_engine", "qwen_fast", "reader", "review", "setup_ui", "speaker", "speech_diff",
    "speech_options", "speech_scan", "storage", "tables", "terms", "theme", "thumbnail_lab",
    "tutorial_ui", "video", "video_ui", "window", "worker", "youtube_ai", "youtube_auth",
    "youtube_publish", "youtube_ui", "win32com.client", "win32com.client.dynamic", "pywintypes",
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
        "jupyter", "pytest", "sympy", "cv2", "onnxruntime", "misaki", "spacy",
        "Pythonwin", "pywin", "lxml", "Cython", "cython", "fontTools", "soundfile",
        "_soundfile_data", "brotli", "_brotli", "yaml",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
        "PySide6.QtPdf", "PySide6.QtNetwork", "PySide6.QtSql", "PySide6.QtSvg",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
        "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtOpenGL",
        "PySide6.QtOpenGLWidgets", "PySide6.QtPositioning", "PySide6.QtSensors",
    ],
    noarchive=False,
)

# Trim unused Qt6 modules and unrelated transitive binaries that PySide6 hooks sometimes pull in.
_DROP_PREFIXES = (
    "qt6quick", "qt6qml", "qt6pdf", "qt6network", "qt6sql", "qt6svg",
    "qt6opengl", "qt6virtualkeyboard", "qt6web", "qt6multimedia",
    "qt6dbus", "qt6bluetooth", "qt6nfc", "qt6positioning", "qt6sensors",
    "d3dcompiler",
)


def _keep_entry(entry):
    name = entry[0].replace("\\", "/").lower()
    base = name.rsplit("/", 1)[-1]
    if any(base.startswith(p) for p in _DROP_PREFIXES):
        return False
    if "/qml/" in name or "/translations/" in name or "_soundfile_data" in name:
        return False
    return True


a.binaries = [b for b in a.binaries if _keep_entry(b)]
a.datas = [d for d in a.datas if _keep_entry(d)]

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

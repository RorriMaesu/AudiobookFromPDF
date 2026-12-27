"""Local AI runtime configuration, GPU/model discovery, and private storage management."""
from pathlib import Path
import shutil

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QGridLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

import check_audio
import music
import speaker
from storage import DATA, ROOT, StudioError, read, safe, write
from window import button, label, line, paper


def _folder_bytes(path):
    total = 0
    if not path.exists():
        return 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            pass
    return total


def _fmt_size(num_bytes):
    gb = num_bytes / (2**30)
    if gb >= 1.0:
        return f"{gb:.2f} GiB"
    mb = num_bytes / (2**20)
    return f"{mb:.1f} MiB"


class SetupDialog(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.updated_runtime = False
        self.setWindowTitle("Local AI & storage")
        self.resize(720, 560)
        self.setMinimumWidth(640)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)
        outer.addLayout(line(label("Local AI & storage", "Large"), None, label("OFFLINE WORKSTATION", "Tag")))

        # Card 1: Portable AI Runtime Folder (Qwen3-TTS, ACE-Step 1.5, Whisper)
        ai_card, ai = paper(14)
        ai.addWidget(label("Local AI models folder (ComfyUI portable)", "Title"))
        ai.addWidget(label(
            "Point to an existing local ComfyUI portable folder to enable Qwen3-TTS GPU voices, "
            "ACE-Step 1.5 local music generation, and Whisper audio checking. The studio reads models "
            "without downloading weights or modifying your installation."
        ))
        current = read(DATA / "qwen.json", {}).get("portable") or read(DATA / "music.json", {}).get("portable") or ""
        self.portable = QLineEdit(current)
        self.portable.setPlaceholderText(r"e.g. M:\ComfyUI")
        self.portable.setClearButtonEnabled(True)
        self.portable.setAccessibleName("Local AI portable folder")
        browse = button("Browse…", self.browse_portable, "Quiet")
        apply_path = button("Save and check", self.save_portable, "Primary")
        ai.addLayout(line((self.portable, 1), browse, apply_path))

        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(6)
        self.rows = {}
        for r, (key, title) in enumerate((
            ("windows", "Windows Voices"),
            ("qwen", "Qwen3-TTS GPU Narrators"),
            ("acestep", "ACE-Step 1.5 Local Music"),
            ("ambient", "Ambient Synth Music (CPU)"),
            ("whisper", "Whisper Local Audio Check"),
            ("ffmpeg", "FFmpeg Audio Mastering"),
        )):
            name_lbl = label(title, "Title")
            name_lbl.setStyleSheet("font-size:14px; font-weight:600;")
            state_lbl = label("", "Hint")
            state_lbl.setWordWrap(True)
            self.grid.addWidget(name_lbl, r, 0)
            self.grid.addWidget(state_lbl, r, 1)
            self.grid.setColumnStretch(1, 1)
            self.rows[key] = state_lbl
        ai.addLayout(self.grid)
        outer.addWidget(ai_card)

        # Card 2: Private Storage & Safe Cache Cleanup
        store_card, store = paper(14)
        store.addWidget(label("Private studio storage", "Title"))
        self.location = label(f"Data root   ·   {DATA}", "Hint")
        self.location.setWordWrap(True)
        store.addWidget(self.location)
        self.storage_stats = label("", "Mint")
        self.storage_stats.setWordWrap(True)
        store.addWidget(self.storage_stats)
        self.clean_btn = button("Clean temporary and preview files", self.clean_temp, "Quiet")
        self.clean_btn.setToolTip("Removes temporary files and preview WAVs. Saved speech takes, music beds, and exports stay untouched.")
        open_data = button("Open data folder", self.open_data_folder)
        store.addLayout(line(self.clean_btn, open_data, None))
        outer.addWidget(store_card)

        outer.addStretch()
        close = button("Done", self.accept, "Primary")
        outer.addLayout(line(None, close))
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        close.setDefault(True)
        self.refresh_status()

    def _set_status(self, key, ok, text):
        lbl = self.rows[key]
        lbl.setObjectName("Mint" if ok else "Hint")
        lbl.style().polish(lbl)
        lbl.setText(("●  " if ok else "○  ") + text)

    def refresh_status(self):
        all_voices = speaker.voices()
        win_count = sum(1 for k in all_voices if k.startswith("windows:"))
        qwen_names = [k.split(":")[1] for k in all_voices if k.startswith("qwen:")]
        self._set_status("windows", win_count > 0, f"{win_count} installed Windows voice(s)")
        if qwen_names:
            self._set_status("qwen", True, f"Ready ({', '.join(qwen_names)} · Qwen3-TTS 1.7B)")
        else:
            self._set_status("qwen", False, "Not configured (needs ComfyUI portable + Qwen3-TTS 1.7B + voice anchors)")
        ace = music.discover_acestep()
        if ace:
            lm = ace["clip2"].name if ace["clip2"] else "0.6B only"
            self._set_status("acestep", True, f"Ready ({ace['variant']} · {ace['unet'].name} + {lm})")
        else:
            self._set_status("acestep", False, "Not detected (needs ACE-Step 1.5 weights in ComfyUI/models/)")
        self._set_status("ambient", True, "Always ready (offline 48 kHz stereo harmonic bed, 0 MB VRAM)")
        wh = check_audio.runtime()
        self._set_status("whisper", bool(wh), f"Ready ({wh[1].name})" if wh else "Not detected (needs whisper/small.en.pt)")
        try:
            import imageio_ffmpeg
            exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
            self._set_status("ffmpeg", exe.is_file(), f"Ready ({exe.name})")
        except Exception:
            self._set_status("ffmpeg", False, "FFmpeg missing")

        free_gb = shutil.disk_usage(DATA).free / (2**30)
        books_sz = _folder_bytes(DATA / "books")
        music_sz = _folder_bytes(DATA / "music")
        temp_sz = _folder_bytes(DATA / "temp")
        preview_sz = sum(p.stat().st_size for p in (DATA / "books").glob("*/preview-*.wav") if p.is_file()) if (DATA / "books").exists() else 0
        self.storage_stats.setText(
            f"Free on {DATA.drive or 'volume'}: {free_gb:.1f} GiB   ·   "
            f"Books & exports: {_fmt_size(books_sz)}   ·   "
            f"Music cache: {_fmt_size(music_sz)}   ·   "
            f"Cleanable temp/previews: {_fmt_size(temp_sz + preview_sz)}"
        )
        self.clean_btn.setEnabled((temp_sz + preview_sz) > 0)

    def browse_portable(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose ComfyUI portable folder",
                                                  self.portable.text() or str(ROOT.parent))
        if folder:
            self.portable.setText(folder)

    def save_portable(self):
        val = self.portable.text().strip()
        if val and not Path(val).is_dir():
            QMessageBox.warning(self, "Folder not found", "Choose an existing folder containing python_embeded and ComfyUI.")
            return
        try:
            payload = {"portable": str(Path(val).resolve())} if val else {}
            write(DATA / "qwen.json", payload)
            write(DATA / "music.json", payload)
        except (OSError, StudioError) as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
            return
        self.updated_runtime = True
        self.refresh_status()

    def clean_temp(self):
        removed = 0
        temp_dir = safe(DATA / "temp")
        if temp_dir.exists():
            for child in list(temp_dir.iterdir()):
                try:
                    if child.is_dir():
                        shutil.rmtree(child)
                    else:
                        child.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
        books_dir = DATA / "books"
        if books_dir.exists():
            for wav in books_dir.glob("*/preview-*.wav"):
                try:
                    safe(wav).unlink(missing_ok=True)
                    removed += 1
                except (OSError, StudioError):
                    pass
        self.refresh_status()
        QMessageBox.information(self, "Cleanup complete",
                                f"Removed {removed} temporary file(s). Saved recordings, music beds, and exports are intact.")

    def open_data_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA)))

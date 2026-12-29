"""In-app AI Model Downloader, local runtime status, drive migration, and diagnostics."""
from pathlib import Path
import shutil

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
    QTabWidget, QVBoxLayout, QWidget,
)

import check_audio
import diagnostics
import director
import model_manager
import music
from power import AwakeGuard
import speaker
import storage
import video
from storage import ROOT, StudioError, read, safe, write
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
    return f"{num_bytes / (2**20):.1f} MiB"


class _DownloadThread(QThread):
    progress = Signal(int, int, str)
    finished_pack = Signal(bool, str)

    def __init__(self, pack_id, models_root):
        super().__init__()
        self.pack_id = pack_id
        self.models_root = Path(models_root)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            def report(done, total, msg):
                # Scale bytes to MiB integers so 32-bit Qt progress bars never overflow on >2 GB models!
                d_mb = int(done // (1024 * 1024))
                t_mb = max(d_mb, int(total // (1024 * 1024)))
                self.progress.emit(d_mb, t_mb, msg)

            model_manager.download_pack(
                self.pack_id, self.models_root, progress=report,
                cancelled=lambda: self._cancelled,
            )
            self.finished_pack.emit(True, f"{model_manager.PACKS[self.pack_id].name} is ready.")
        except Exception as exc:
            diagnostics.error(f"Model download error ({self.pack_id}): {exc}")
            self.finished_pack.emit(False, str(exc))


class _MoveThread(QThread):
    progress = Signal(int, int, str)
    finished_move = Signal(bool, str, object)

    def __init__(self, src, dst):
        super().__init__()
        self.src = Path(src)
        self.dst = Path(dst)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            res = storage.move_folder_verified(
                self.src, self.dst,
                progress=lambda d, t, m: self.progress.emit(d, t, m),
                cancelled=lambda: self._cancelled,
            )
            self.finished_move.emit(True, f"Copied and verified {res['files']:,} files.", res)
        except Exception as exc:
            diagnostics.error(f"Storage migration error: {exc}")
            self.finished_move.emit(False, str(exc), None)


class SetupDialog(QDialog):
    def __init__(self, studio, select_pack=None):
        super().__init__(studio)
        self.studio = studio
        self.updated_runtime = False
        self.download_thread = None
        self.move_thread = None
        self.awake = AwakeGuard()
        self._initial_pack = select_pack

        self.setWindowTitle("Models, Local AI & Storage")
        self.resize(880, 700)
        self.setMinimumSize(780, 640)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(10)
        outer.addLayout(line(label("Models & storage", "Large"), None, label("100% LOCAL · USER-CONTROLLED", "Tag")))

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_models_tab(), "Download AI Models")
        self.tabs.addTab(self._build_runtime_tab(), "Local AI Status")
        self.tabs.addTab(self._build_storage_tab(), "Storage and Diagnostics")
        outer.addWidget(self.tabs, 1)

        self.close_btn = button("Done", self.accept, "Primary")
        outer.addLayout(line(None, self.close_btn))
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.close_btn.setDefault(True)
        self.refresh_status()
        self.refresh_catalog()
        if self._initial_pack:
            for idx in range(self.pack_list.count()):
                if self.pack_list.item(idx).data(Qt.UserRole) == self._initial_pack:
                    self.pack_list.setCurrentRow(idx)
                    break

    # ── Tab 1: Easy In-App Model Downloader ─────────────────────────────────────
    def _build_models_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        loc_card, loc = paper(12)
        loc.addWidget(label("Where downloaded AI models are installed", "Title"))
        self.models_path_edit = QLineEdit(str(storage.MODELS_DIR))
        self.models_path_edit.setReadOnly(True)
        self.models_path_edit.setAccessibleName("AI models install folder")
        self.change_models_btn = button("Choose folder…", self.change_models_folder, "Quiet")
        self.open_models_btn = button("Open folder", lambda: self._open_folder(storage.MODELS_DIR))
        loc.addLayout(line((self.models_path_edit, 1), self.change_models_btn, self.open_models_btn))
        self.models_space_lbl = label("", "Mint")
        loc.addWidget(self.models_space_lbl)
        models_note = label(
            "Windows voices, Ambient Synth music, and FFmpeg mastering are built-in and ready immediately. "
            "Optional GPU AI packs below download straight into your chosen folder with pause/resume support."
        )
        models_note.setWordWrap(True)
        loc.addWidget(models_note)
        layout.addWidget(loc_card)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.pack_list = QListWidget()
        self.pack_list.setMinimumWidth(300)
        self.pack_list.setAccessibleName("Downloadable local AI models")
        self.pack_list.currentRowChanged.connect(self._show_pack_details)
        body.addWidget(self.pack_list, 45)

        detail_card, detail = paper(14)
        self.pack_category = label("", "Tag")
        self.pack_title = label("", "Title")
        self.pack_title.setWordWrap(True)
        self.pack_hw = label("", "Mint")
        self.pack_hw.setWordWrap(True)
        self.pack_summary = label("", "Hint")
        self.pack_summary.setWordWrap(True)
        self.pack_summary.setMinimumHeight(54)
        self.pack_meta = label("", "Hint")
        self.pack_meta.setWordWrap(True)
        self.pack_meta.setMinimumHeight(38)
        self.pack_state_lbl = label("", "Mint")
        self.pack_state_lbl.setWordWrap(True)
        detail.addWidget(self.pack_category)
        detail.addWidget(self.pack_title)
        detail.addWidget(self.pack_hw)
        detail.addWidget(self.pack_summary)
        detail.addWidget(self.pack_meta)
        detail.addWidget(self.pack_state_lbl)
        detail.addStretch()

        self.dl_bar = QProgressBar()
        self.dl_bar.setFixedHeight(8)
        self.dl_bar.setTextVisible(False)
        self.dl_bar.hide()
        self.dl_status = label("Select any pack to download directly to your chosen folder.")
        self.dl_status.setWordWrap(True)
        detail.addWidget(self.dl_bar)
        detail.addWidget(self.dl_status)

        self.dl_btn = button("Download pack", self.start_download, "Primary")
        self.dl_cancel = button("Pause", self.cancel_download)
        self.dl_cancel.hide()
        self.dl_remove = button("Remove", self.remove_selected_pack)
        detail.addLayout(line(self.dl_btn, self.dl_cancel, None, self.dl_remove))
        body.addWidget(detail_card, 55)
        layout.addLayout(body, 1)
        return tab

    # ── Tab 2: Local AI Runtime & Status ────────────────────────────────────────
    def _build_runtime_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        ai_card, ai = paper(14)
        ai.addWidget(label("Detected local engines", "Title"))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(7)
        self.rows = {}
        for r, (key, title) in enumerate((
            ("windows", "Windows Voices"),
            ("qwen", "Qwen3-TTS GPU Narrators"),
            ("acestep", "ACE-Step 1.5 Local Music"),
            ("qwen_image", "Local Video Image Models"),
            ("director_llm", "LLM Director & Vision QA"),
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
        layout.addWidget(ai_card)

        link_card, link = paper(14)
        link.addWidget(label("Optional: link an existing local ComfyUI portable folder", "Title"))
        link_note = label(
            "Already have ComfyUI portable on this PC? Point here to reuse its GPU Python runtime "
            "and existing weights read-only without downloading duplicates."
        )
        link_note.setWordWrap(True)
        link.addWidget(link_note)
        current = read(storage.DATA / "qwen.json", {}).get("portable") or read(storage.DATA / "music.json", {}).get("portable") or ""
        self.portable = QLineEdit(current)
        self.portable.setPlaceholderText(r"e.g. M:\ComfyUI")
        self.portable.setClearButtonEnabled(True)
        self.portable.setAccessibleName("Local AI portable folder")
        browse = button("Browse…", self.browse_portable, "Quiet")
        apply_path = button("Save and check", self.save_portable, "Primary")
        link.addLayout(line((self.portable, 1), browse, apply_path))
        layout.addWidget(link_card)
        layout.addStretch()
        return tab

    # ── Tab 3: Storage, Library Migration & Diagnostics ─────────────────────────
    def _build_storage_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)

        store_card, store = paper(14)
        store.addWidget(label("Library and storage locations", "Title"))
        self.location = label("", "Hint")
        self.location.setWordWrap(True)
        self.storage_stats = label("", "Mint")
        self.storage_stats.setWordWrap(True)
        store.addWidget(self.location)
        store.addWidget(self.storage_stats)

        self.move_data_btn = button("Move books library to another drive…", self.move_data_library, "Quiet")
        self.move_models_btn = button("Move AI models to another drive…", self.move_models_library, "Quiet")
        store.addLayout(line(self.move_data_btn, self.move_models_btn, None))

        self.move_bar = QProgressBar()
        self.move_bar.setFixedHeight(7)
        self.move_bar.setTextVisible(False)
        self.move_bar.hide()
        self.move_status = label("", "Hint")
        self.move_status.setWordWrap(True)
        store.addWidget(self.move_bar)
        store.addWidget(self.move_status)

        self.clean_btn = button("Clean temporary and preview files", self.clean_temp, "Quiet")
        self.clean_btn.setToolTip("Removes temporary files and preview WAVs. Saved takes, music beds, and exports stay untouched.")
        open_data = button("Open data folder", lambda: self._open_folder(storage.DATA))
        store.addLayout(line(self.clean_btn, open_data, None))
        layout.addWidget(store_card)

        diag_card, diag = paper(14)
        diag.addWidget(label("Tutorial, troubleshooting and diagnostics", "Title"))
        import tutorial_ui
        self.tutorial_startup_chk = QCheckBox("Show animated interactive tutorial automatically for first-time startup")
        self.tutorial_startup_chk.setChecked(not tutorial_ui.is_disabled())
        self.tutorial_startup_chk.toggled.connect(lambda checked: tutorial_ui.set_disabled(not checked))
        replay_tut = button("Replay animated tutorial", self._replay_tutorial, "Quiet")
        diag.addLayout(line(self.tutorial_startup_chk, None, replay_tut))

        diag_note = label(
            "Worker logs are saved locally with usernames redacted. Copy a summary if you ever need to report an issue."
        )
        diag_note.setWordWrap(True)
        diag.addWidget(diag_note)
        copy_diag = button("Copy diagnostic report", self.copy_diagnostics, "Quiet")
        open_logs = button("Open logs folder", lambda: self._open_folder(storage.DATA / "logs"))
        diag.addLayout(line(copy_diag, open_logs, None))
        layout.addWidget(diag_card)
        layout.addStretch()
        return tab

    def _replay_tutorial(self):
        self.accept()
        if hasattr(self.studio, "show_tutorial"):
            self.studio.show_tutorial()

    # ── Model Manager Logic ─────────────────────────────────────────────────────
    def _update_models_space(self):
        p = storage.MODELS_DIR
        probe = p
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        free_gb = shutil.disk_usage(probe).free / (2**30)
        self.models_path_edit.setText(str(p))
        self.models_space_lbl.setText(f"Free space on {probe.drive or probe} — {free_gb:.1f} GiB")

    def change_models_folder(self):
        if self.download_thread is not None:
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Choose where to download and install AI models", str(storage.MODELS_DIR)
        )
        if not folder:
            return
        chosen = Path(folder).resolve()
        if not storage._is_writable_dir(chosen):
            QMessageBox.warning(self, "Folder not writable", f"Cannot write to {chosen}. Pick another folder.")
            return
        storage.set_roots(storage.DATA, chosen)
        portable = read(storage.DATA / "qwen.json", {}).get("portable")
        storage.save_bootstrap(storage.DATA, chosen, portable_ai=portable)
        self.updated_runtime = True
        self.refresh_catalog()
        self.refresh_status()

    def refresh_catalog(self):
        self._update_models_space()
        row = max(0, self.pack_list.currentRow())
        self.pack_list.blockSignals(True)
        self.pack_list.clear()
        for pack in model_manager.CATALOG:
            st = model_manager.pack_status(pack.id, storage.MODELS_DIR)
            badge = {
                "installed": "● Installed",
                "linked": "● Linked (ComfyUI)",
                "partial": "◐ Partial",
                "available": "○ Available",
            }[st["state"]]
            item = QListWidgetItem(f"{pack.name}\n{pack.size_label}   ·   {badge}")
            item.setData(Qt.UserRole, pack.id)
            self.pack_list.addItem(item)
        self.pack_list.blockSignals(False)
        if self.pack_list.count():
            self.pack_list.setCurrentRow(min(row, self.pack_list.count() - 1))
            self._show_pack_details(self.pack_list.currentRow())

    def _selected_pack_id(self):
        item = self.pack_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _show_pack_details(self, row):
        pack_id = self._selected_pack_id()
        if not pack_id:
            return
        pack = model_manager.PACKS[pack_id]
        st = model_manager.pack_status(pack_id, storage.MODELS_DIR)
        self.pack_category.setText(pack.category.upper())
        self.pack_title.setText(pack.name)
        self.pack_hw.setText(f"{pack.hardware}   ·   Download size: {pack.size_label}")
        self.pack_summary.setText(pack.summary)
        self.pack_meta.setText(f"License: {pack.license}   ·   Files: {len(pack.files)}   ·   Folder: {st['location']}")
        busy = self.download_thread is not None
        if st["state"] == "installed":
            self.pack_state_lbl.setText(f"●  Installed locally ({_fmt_size(st['installed_bytes'])})")
            self.dl_btn.setText("Re-verify")
            self.dl_btn.setEnabled(not busy)
            self.dl_remove.setEnabled(not busy)
        elif st["state"] == "linked":
            self.pack_state_lbl.setText("●  Ready via linked ComfyUI folder (no download needed)")
            self.dl_btn.setText("Download local copy")
            self.dl_btn.setEnabled(not busy)
            self.dl_remove.setEnabled(False)
        elif st["state"] == "partial":
            self.pack_state_lbl.setText(f"◐  Partially downloaded ({_fmt_size(st['partial_bytes'])} saved — resumes automatically)")
            self.dl_btn.setText("Resume download")
            self.dl_btn.setEnabled(not busy)
            self.dl_remove.setEnabled(not busy)
        else:
            self.pack_state_lbl.setText("○  Not installed yet")
            self.dl_btn.setText(f"Download ({pack.size_label})")
            self.dl_btn.setEnabled(not busy)
            self.dl_remove.setEnabled(False)

    def start_download(self):
        pack_id = self._selected_pack_id()
        if not pack_id or self.download_thread is not None:
            return
        self.awake.acquire()
        self.dl_bar.show()
        self.dl_bar.setRange(0, 0)
        self.dl_btn.setEnabled(False)
        self.dl_remove.setEnabled(False)
        self.change_models_btn.setEnabled(False)
        self.pack_list.setEnabled(False)
        self.close_btn.setEnabled(False)
        self.dl_cancel.show()
        self.dl_cancel.setEnabled(True)
        self.dl_status.setText(f"Preparing download for {model_manager.PACKS[pack_id].name}…")
        thread = self.download_thread = _DownloadThread(pack_id, storage.MODELS_DIR)
        thread.progress.connect(self._on_download_progress)
        thread.finished_pack.connect(self._on_download_done)
        thread.start()

    def _on_download_progress(self, done_mb, total_mb, msg):
        self.dl_status.setText(msg)
        self.dl_bar.setRange(0, max(1, total_mb) if total_mb else 0)
        self.dl_bar.setValue(done_mb)

    def cancel_download(self):
        if self.download_thread is not None:
            self.dl_cancel.setEnabled(False)
            self.dl_status.setText("Pausing download safely…")
            self.download_thread.cancel()

    def _on_download_done(self, ok, message):
        self.awake.release()
        if self.download_thread is not None:
            self.download_thread.wait(2000)
            self.download_thread.deleteLater()
            self.download_thread = None
        self.dl_bar.hide()
        self.dl_cancel.hide()
        self.change_models_btn.setEnabled(True)
        self.pack_list.setEnabled(True)
        self.close_btn.setEnabled(True)
        self.dl_status.setText(message)
        if ok:
            self.updated_runtime = True
        self.refresh_catalog()
        self.refresh_status()

    def remove_selected_pack(self):
        pack_id = self._selected_pack_id()
        if not pack_id or self.download_thread is not None:
            return
        pack = model_manager.PACKS[pack_id]
        reply = QMessageBox.question(
            self, "Remove downloaded model?",
            f"Delete local files for {pack.name} from {storage.MODELS_DIR}?\n"
            "Your audiobooks and recordings will stay untouched.",
        )
        if reply != QMessageBox.Yes:
            return
        removed = model_manager.remove_pack(pack_id, storage.MODELS_DIR)
        self.updated_runtime = True
        self.dl_status.setText(f"Removed {removed} file(s) for {pack.name}.")
        self.refresh_catalog()
        self.refresh_status()

    # ── Runtime Status Logic ────────────────────────────────────────────────────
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
            self._set_status("qwen", False, "Not configured (download in tab 1 or link ComfyUI)")
        ace = music.discover_acestep()
        if ace:
            lm = ace["clip2"].name if ace["clip2"] else "0.6B only"
            self._set_status("acestep", True, f"Ready ({ace['variant']} · {ace['unet'].name} + {lm})")
        else:
            self._set_status("acestep", False, "Not installed (download ACE-Step 1.5 in tab 1 or link ComfyUI)")
        imgs = video.discover_image_models()
        if imgs:
            names = ", ".join(m["label"].split(" (")[0].split("   ·")[0] for m in imgs.values())
            self._set_status("qwen_image", True, f"Ready ({names})")
        else:
            self._set_status("qwen_image", False, "Optional (download Z-Image-Turbo / FLUX.2 Klein in tab 1, or use CPU Canvas)")
        llm = director.discover_director_llm()
        if llm:
            self._set_status("director_llm", True, f"Ready ({llm['label']})")
        else:
            self._set_status("director_llm", False, "Optional (download Qwen3-VL 4B in tab 1 for LLM storyboarding & Vision QA)")
        self._set_status("ambient", True, "Always ready (offline 48 kHz stereo harmonic bed, 0 MB VRAM)")
        wh = check_audio.runtime()
        self._set_status("whisper", bool(wh), f"Ready ({wh[1].name})" if wh else "Not installed (download Whisper small.en in tab 1)")
        try:
            import imageio_ffmpeg
            exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
            self._set_status("ffmpeg", exe.is_file(), f"Ready ({exe.name})")
        except Exception:
            self._set_status("ffmpeg", False, "FFmpeg missing")

        free_gb = shutil.disk_usage(storage.DATA).free / (2**30)
        books_sz = _folder_bytes(storage.DATA / "books")
        music_sz = _folder_bytes(storage.DATA / "music")
        models_sz = _folder_bytes(storage.MODELS_DIR)
        temp_sz = _folder_bytes(storage.DATA / "temp")
        preview_sz = sum(p.stat().st_size for p in (storage.DATA / "books").glob("*/preview-*.wav")
                         if p.is_file()) if (storage.DATA / "books").exists() else 0
        self.location.setText(f"Books & exports: {storage.DATA}\nDownloaded AI models: {storage.MODELS_DIR}")
        self.storage_stats.setText(
            f"Free on {storage.DATA.drive or 'volume'} — {free_gb:.1f} GiB   ·   "
            f"Books: {_fmt_size(books_sz)}   ·   Music: {_fmt_size(music_sz)}   ·   "
            f"Models: {_fmt_size(models_sz)}   ·   Cleanable temp: {_fmt_size(temp_sz + preview_sz)}"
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
            write(storage.DATA / "qwen.json", payload)
            write(storage.DATA / "music.json", payload)
            storage.save_bootstrap(storage.DATA, storage.MODELS_DIR, portable_ai=(Path(val).resolve() if val else None))
        except (OSError, StudioError) as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
            return
        self.updated_runtime = True
        self.refresh_status()
        self.refresh_catalog()
        if self._initial_pack:
            for idx in range(self.pack_list.count()):
                if self.pack_list.item(idx).data(Qt.UserRole) == self._initial_pack:
                    self.pack_list.setCurrentRow(idx)
                    break

    # ── Library & Models Migration ──────────────────────────────────────────────
    def move_data_library(self):
        self._start_move(kind="data")

    def move_models_library(self):
        self._start_move(kind="models")

    def _start_move(self, kind):
        if self.move_thread is not None or self.download_thread is not None:
            return
        src = storage.DATA if kind == "data" else storage.MODELS_DIR
        title = "Choose new folder for books & projects" if kind == "data" else "Choose new folder for AI models"
        dst = QFileDialog.getExistingDirectory(self, title, str(src.parent))
        if not dst or Path(dst).resolve() == src.resolve():
            return
        self._move_kind = kind
        self._move_dst = Path(dst).resolve()
        self.awake.acquire()
        self.move_bar.show()
        self.move_bar.setRange(0, 0)
        self.move_data_btn.setEnabled(False)
        self.move_models_btn.setEnabled(False)
        self.close_btn.setEnabled(False)
        self.move_status.setText(f"Copying to {self._move_dst}…")
        t = self.move_thread = _MoveThread(src, self._move_dst)
        t.progress.connect(lambda d, tot, m: (self.move_bar.setRange(0, tot), self.move_bar.setValue(d), self.move_status.setText(m)))
        t.finished_move.connect(self._on_move_done)
        t.start()

    def _on_move_done(self, ok, message, result):
        self.awake.release()
        if self.move_thread is not None:
            self.move_thread.wait(2000)
            self.move_thread.deleteLater()
            self.move_thread = None
        self.move_bar.hide()
        self.move_data_btn.setEnabled(True)
        self.move_models_btn.setEnabled(True)
        self.close_btn.setEnabled(True)
        if not ok:
            self.move_status.setText(message)
            QMessageBox.warning(self, "Could not move folder", message)
            return
        portable = read(storage.DATA / "qwen.json", {}).get("portable")
        if self._move_kind == "models":
            storage.set_roots(storage.DATA, self._move_dst)
            storage.save_bootstrap(storage.DATA, self._move_dst, portable_ai=portable)
            self.updated_runtime = True
            self.move_status.setText(f"{message} Models folder updated to {self._move_dst}. Original kept as backup.")
            self.refresh_catalog()
            self.refresh_status()
        else:
            new_models = (self._move_dst / "models") if storage.MODELS_DIR.is_relative_to(storage.DATA) else storage.MODELS_DIR
            storage.save_bootstrap(self._move_dst, new_models, portable_ai=portable)
            self.move_status.setText(f"{message} Restart AudiobookFromPDF to open from {self._move_dst}.")
            QMessageBox.information(
                self, "Library moved",
                f"{message}\n\nRestart AudiobookFromPDF to use the new folder:\n{self._move_dst}\n\n"
                "Your previous folder was left untouched as a backup.",
            )

    def clean_temp(self):
        removed = 0
        temp_dir = safe(storage.DATA / "temp")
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
        books_dir = storage.DATA / "books"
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

    def copy_diagnostics(self):
        text = diagnostics.diagnostic_summary()
        cb = QGuiApplication.clipboard()
        if cb:
            cb.setText(text)
        QMessageBox.information(self, "Diagnostics copied",
                                "A privacy-redacted diagnostic summary has been copied to your clipboard.")

    def _open_folder(self, path):
        Path(path).mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def done(self, result):
        if self.download_thread is not None or self.move_thread is not None:
            QMessageBox.information(self, "Operation in progress",
                                    "Wait for the current download or copy to finish (or click Pause first).")
            return
        self.awake.release()
        super().done(result)

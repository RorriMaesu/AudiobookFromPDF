"""One-click YouTube study-video studio dialog (PDF figures, Qwen-Image 2.1 art, live captions)."""
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout,
)

import director
import storage
import video
from window import button, label, line, paper


class VideoDialog(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.changes = None
        self.running = False
        self.cfg = video.defaults(studio.prefs)
        self.edition = studio.latest_edition()
        self.setWindowTitle("YouTube study video")
        self.resize(780, 710)
        self.setMinimumWidth(700)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(10)
        outer.addLayout(line(label("YouTube video studio", "Large"), None, label("100% LOCAL  ·  ONE-CLICK", "Tag")))
        intro = label(
            "Automatically builds a 1080p YouTube study video (MP4), matching 1280×720 thumbnail, "
            "and ready-to-paste chapter timestamps & Creative Commons attribution from your audiobook."
        )
        intro.setWordWrap(True)
        outer.addWidget(intro)

        # Card 1: Automation & Visual Style
        style_card, sc = paper(14)
        self.enabled = QCheckBox("Automatically create a YouTube video right after every audiobook export")
        self.enabled.setChecked(self.cfg["enabled"])
        sc.addWidget(self.enabled)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        self.theme = QComboBox()
        for tid, meta in video.THEMES.items():
            self.theme.addItem(meta["title"], tid)
        self.theme.setCurrentIndex(max(0, self.theme.findData(self.cfg["theme"])))

        self.art_engine = QComboBox()
        self._populate_art_engines(self.cfg["art_engine"])
        self.download_models_btn = button("Download / choose folder…", self._open_model_downloader, "Quiet")
        self.download_models_btn.setToolTip(
            "Download fast local image models (Z-Image-Turbo, FLUX.2 Klein 4B) and choose which drive/folder to install them in."
        )

        self.resolution = QComboBox()
        self.resolution.addItem("1080p Full HD (1920 × 1080 · Recommended)", "1080p")
        self.resolution.addItem("720p HD (1280 × 720 · Faster encode)", "720p")
        self.resolution.setCurrentIndex(max(0, self.resolution.findData(self.cfg["resolution"])))

        grid.addWidget(label("Visual theme"), 0, 0)
        grid.addWidget(self.theme, 0, 1)
        grid.addWidget(label("Image model"), 1, 0)
        grid.addLayout(line((self.art_engine, 1), self.download_models_btn), 1, 1)
        grid.addWidget(label("Resolution"), 2, 0)
        grid.addWidget(self.resolution, 2, 1)
        grid.setColumnStretch(1, 1)
        sc.addLayout(grid)

        self.llm_director = QCheckBox("Use Local LLM Visual Director (plan prompts + study bullets from transcript)")
        self.llm_director.setChecked(self.cfg.get("llm_director", True))
        self.auto_qa = QCheckBox("Run automatic Visual + Audio + YouTube QA checks (auto-regenerate flawed images)")
        self.auto_qa.setChecked(self.cfg.get("auto_qa", True))
        self.director_badge = label("", "Mint")
        self.dl_llm_btn = button("Download LLM Director…", lambda: self._open_model_downloader("qwen3_vl_4b"), "Quiet")
        sc.addWidget(self.llm_director)
        sc.addWidget(self.auto_qa)
        sc.addLayout(line((self.director_badge, 1), self.dl_llm_btn))
        self._refresh_director_badge()

        self.sync_figures = QCheckBox("Auto-sync real labeled diagrams from the source PDF (Figure X.Y)")
        self.sync_figures.setChecked(self.cfg["sync_figures"])
        self.live_captions = QCheckBox("Show live synced captions in the bottom reading bar")
        self.live_captions.setChecked(self.cfg["live_captions"])
        self.show_waveform = QCheckBox("Show subtle live audio waveform in the footer")
        self.show_waveform.setChecked(self.cfg["show_waveform"])
        sc.addWidget(self.sync_figures)
        sc.addWidget(self.live_captions)
        sc.addWidget(self.show_waveform)
        outer.addWidget(style_card)

        # Card 2: Companion Link, Attribution & Source PDF
        meta_card, mc = paper(14)
        mc.addWidget(label("Companion study link and attribution", "Title"))
        mgrid = QGridLayout()
        mgrid.setHorizontalSpacing(12)
        mgrid.setVerticalSpacing(8)

        self.companion_label = QLineEdit(self.cfg.get("companion_label", ""))
        self.companion_label.setPlaceholderText("e.g. Osteon — Anatomy in dimension")
        self.companion_label.setClearButtonEnabled(True)
        self.companion_url = QLineEdit(self.cfg.get("companion_url", ""))
        self.companion_url.setPlaceholderText("e.g. https://rorrimaesu.github.io/osteon-study/#courses")
        self.companion_url.setClearButtonEnabled(True)

        attr_val = "" if self.cfg.get("attribution", "auto") == "auto" else str(self.cfg.get("attribution", ""))
        self.attribution = QLineEdit(attr_val)
        self.attribution.setPlaceholderText("Leave blank to auto-detect OpenStax / Creative Commons license from PDF")
        self.attribution.setClearButtonEnabled(True)

        src_pdf = storage.read(studio.root / "source.json", {}).get("pdf", "") or self.cfg.get("source_pdf", "")
        self.source_pdf = QLineEdit(src_pdf)
        self.source_pdf.setPlaceholderText("Auto-linked on PDF import (optional for older books)")
        browse_pdf = button("Browse…", self._browse_pdf, "Quiet")

        mgrid.addWidget(label("Study app label"), 0, 0)
        mgrid.addWidget(self.companion_label, 0, 1)
        mgrid.addWidget(label("Study app URL"), 1, 0)
        mgrid.addWidget(self.companion_url, 1, 1)
        mgrid.addWidget(label("Attribution notice"), 2, 0)
        mgrid.addWidget(self.attribution, 2, 1)
        mgrid.addWidget(label("Source PDF"), 3, 0)
        mgrid.addLayout(line((self.source_pdf, 1), browse_pdf), 3, 1)
        mgrid.setColumnStretch(1, 1)
        mc.addLayout(mgrid)
        outer.addWidget(meta_card)

        # Card 3: Instant One-Click Video Generation on Existing Export
        gen_card, gc = paper(14)
        self.status = label(
            "Ready to generate a YouTube video from your finished audiobook export."
            if self.edition else
            "Create an audiobook export first, or turn on Auto-create above to build both in one click."
        )
        self.status.setWordWrap(True)
        gc.addWidget(self.status)
        self.preview_btn = button("▶  Preview 2-min video", lambda: self._run_video(preview_seconds=120), "Quiet")
        self.build_btn = button("Create full YouTube video now", lambda: self._run_video(preview_seconds=None), "Primary")
        self.stop_btn = button("Stop", self.studio.cancel)
        self.stop_btn.hide()
        self.open_btn = button("Show files", self._open_output)
        self.open_btn.hide()
        self.preview_btn.setEnabled(bool(self.edition))
        self.build_btn.setEnabled(bool(self.edition))
        gc.addLayout(line(self.preview_btn, self.build_btn, self.stop_btn, self.open_btn, None))
        outer.addWidget(gen_card)

        cancel_btn = button("Cancel", self.reject)
        self.save_btn = button("Save settings", self.save_and_close, "Primary")
        outer.addLayout(line(None, cancel_btn, self.save_btn))

        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.save_btn.setDefault(True)
        self._last_folder = None

    def _populate_art_engines(self, selected=None):
        current = selected if selected is not None else self.art_engine.currentData()
        self.art_engine.blockSignals(True)
        self.art_engine.clear()
        for eid, title in video.art_engines().items():
            self.art_engine.addItem(title, eid)
        idx = self.art_engine.findData(current)
        self.art_engine.setCurrentIndex(max(0, idx))
        self.art_engine.blockSignals(False)

    def _refresh_director_badge(self):
        llm = director.discover_director_llm()
        if llm:
            self.director_badge.setObjectName("Mint")
            self.director_badge.setText(f"●  {llm['label']} ready (Vision QA active)")
            self.dl_llm_btn.hide()
        else:
            self.director_badge.setObjectName("Hint")
            self.director_badge.setText("○  Qwen3-VL 4B not downloaded yet (rule-based notes + technical QA still active)")
            self.dl_llm_btn.show()
        self.director_badge.style().polish(self.director_badge)

    def _open_model_downloader(self, pack_override=None):
        if self.running:
            return
        from setup_ui import SetupDialog
        chosen = self.art_engine.currentData()
        target_pack = pack_override or (chosen if chosen in {"z_image_turbo", "flux2_klein_4b"} else "z_image_turbo")
        dlg = SetupDialog(self.studio, select_pack=target_pack)
        dlg.exec()
        dlg.deleteLater()
        self._populate_art_engines()
        self._refresh_director_badge()
        models = video.discover_image_models()
        if target_pack in models:
            self.status.setText(f"{models[target_pack]['label']} is installed in {storage.MODELS_DIR} and ready to use.")
        elif target_pack == "qwen3_vl_4b" and director.discover_director_llm():
            self.status.setText(f"Qwen3-VL 4B Director & Vision QA installed in {storage.MODELS_DIR} and ready.")

    def _browse_pdf(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose source PDF for textbook figures",
                                              self.source_pdf.text(), "PDF files (*.pdf)")
        if path:
            self.source_pdf.setText(path)

    def _collect(self):
        cfg = dict(self.cfg)
        cfg.update(
            enabled=self.enabled.isChecked(),
            theme=self.theme.currentData() or "dark",
            art_engine=self.art_engine.currentData() or "auto",
            llm_director=self.llm_director.isChecked(),
            auto_qa=self.auto_qa.isChecked(),
            resolution=self.resolution.currentData() or "1080p",
            sync_figures=self.sync_figures.isChecked(),
            live_captions=self.live_captions.isChecked(),
            show_waveform=self.show_waveform.isChecked(),
            companion_label=self.companion_label.text().strip(),
            companion_url=self.companion_url.text().strip(),
            attribution=(self.attribution.text().strip() or "auto"),
        )
        pdf = self.source_pdf.text().strip()
        if pdf:
            cfg["source_pdf"] = pdf
        return cfg

    def _persist(self):
        cfg = self._collect()
        video.save_global_defaults(cfg["companion_label"], cfg["companion_url"])
        if cfg.get("source_pdf") and Path(cfg["source_pdf"]).is_file():
            storage.write(self.studio.root / "source.json", dict(pdf=str(Path(cfg["source_pdf"]).resolve())))
        self.studio.prefs["video"] = cfg
        self.studio.save()
        self.studio.update_video_ui()
        return cfg

    def _run_video(self, preview_seconds=None):
        if self.running or not self.edition:
            return
        cfg = self._collect()
        if cfg["art_engine"] in {"z_image_turbo", "flux2_klein_4b", "qwen_image"}:
            if cfg["art_engine"] not in video.discover_image_models():
                reply = QMessageBox.question(
                    self, "Image model not installed yet",
                    "The selected local image generator is not downloaded yet.\n\n"
                    "Open the Model Downloader now to choose a folder and download it?",
                )
                if reply == QMessageBox.Yes:
                    self._open_model_downloader()
                return
        cfg = self._persist()
        self.running = True
        self.preview_btn.setEnabled(False)
        self.build_btn.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.stop_btn.show()
        self.open_btn.hide()
        self.status.setText("Starting 2-minute YouTube preview…" if preview_seconds else "Starting full YouTube video build…")
        self.studio.start_youtube_video(self.edition, preview_seconds=preview_seconds, dialog=self)

    def complete(self, result, message):
        self.running = False
        self.stop_btn.hide()
        self.preview_btn.setEnabled(bool(self.edition))
        self.build_btn.setEnabled(bool(self.edition))
        self.save_btn.setEnabled(True)
        self.status.setText(message)
        if result and result.get("path"):
            self._last_folder = Path(result["folder"])
            self.open_btn.show()
            if result.get("preview"):
                QDesktopServices.openUrl(QUrl.fromLocalFile(result["path"]))

    def _open_output(self):
        if self._last_folder and self._last_folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_folder)))

    def save_and_close(self):
        cfg = self._persist()
        self.changes = {"video": cfg}
        self.accept()

    def done(self, result):
        if self.running:
            QMessageBox.information(self, "Video build in progress", "Wait for the video to finish or click Stop first.")
            return
        super().done(result)

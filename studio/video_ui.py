"""One-click YouTube study-video & channel auto-publisher studio dialog."""
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

import director
import storage
import video
import youtube_publish
from youtube_ui import ChannelPublishTab
from window import button, label, line, paper


class VideoDialog(QDialog):
    def __init__(self, studio, initial_tab=0):
        super().__init__(studio)
        self.studio = studio
        self.changes = None
        self.running = False
        self.cfg = video.defaults(studio.prefs)
        self.edition = studio.latest_edition()
        self.setWindowTitle("YouTube study video & channel publisher")
        self.resize(860, 790)
        self.setMinimumSize(780, 680)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(10)
        outer.addLayout(line(label("YouTube video studio", "Large"), None, label("100% LOCAL AI  ·  AUTO PUBLISH", "Tag")))

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_video_tab(), "1. Video && AI Director")
        self.publish_tab = ChannelPublishTab(self, studio)
        self.tabs.addTab(self.publish_tab, "2. Channel && Auto-Publish")
        self.tabs.setCurrentIndex(initial_tab)
        outer.addWidget(self.tabs, 1)

        cancel_btn = button("Cancel", self.reject)
        self.save_btn = button("Save settings", self.save_and_close, "Primary")
        outer.addLayout(line(None, cancel_btn, self.save_btn))

        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.save_btn.setDefault(True)
        self._last_folder = None

    def _build_video_tab(self):
        tab = QWidget()
        tab_outer = QVBoxLayout(tab)
        tab_outer.setContentsMargins(4, 6, 4, 4)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("ScrollBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(2, 2, 8, 4)
        lay.setSpacing(10)

        intro = label(
            "Automatically builds a 1080p YouTube study video (MP4), AI-ranked 1280×720 thumbnails, "
            "and ready-to-publish chapter timestamps & Creative Commons attribution from your audiobook."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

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
            "Download fast local image & LLM models (Qwen3-VL 4B, Z-Image-Turbo, FLUX.2 Klein 4B) into any folder."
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

        self.sync_figures = QCheckBox("Auto-sync all textbook figures & reference tables (220 DPI)")
        self.sync_figures.setChecked(self.cfg["sync_figures"])
        self.page_sync_visuals = QCheckBox("Auto-show every page's figures & tables while reading that page (100% coverage)")
        self.page_sync_visuals.setChecked(self.cfg.get("page_sync_visuals", True))
        self.include_uncaptioned = QCheckBox("Include uncaptioned textbook photos & illustrations (skip tiny icons)")
        self.include_uncaptioned.setChecked(self.cfg.get("include_uncaptioned", True))
        self.live_captions = QCheckBox("Show live synced captions in the bottom reading bar")
        self.live_captions.setChecked(self.cfg["live_captions"])
        self.show_waveform = QCheckBox("Show subtle live audio waveform in the footer")
        self.show_waveform.setChecked(self.cfg["show_waveform"])
        sc.addWidget(self.sync_figures)
        sc.addWidget(self.page_sync_visuals)
        sc.addWidget(self.include_uncaptioned)
        sc.addWidget(self.live_captions)
        sc.addWidget(self.show_waveform)
        lay.addWidget(style_card)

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

        src_pdf = storage.read(self.studio.root / "source.json", {}).get("pdf", "") or self.cfg.get("source_pdf", "")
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
        lay.addWidget(meta_card)

        # Card 3: Instant One-Click Video Generation on Existing Export
        gen_card, gc = paper(12)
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
        lay.addWidget(gen_card)
        lay.addStretch()
        scroll.setWidget(body)
        tab_outer.addWidget(scroll)
        return tab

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
            self.director_badge.setText(f"●  {llm['label']} ready (Vision QA & AI Copywriter active)")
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
            page_sync_visuals=self.page_sync_visuals.isChecked(),
            include_uncaptioned=self.include_uncaptioned.isChecked(),
            live_captions=self.live_captions.isChecked(),
            show_waveform=self.show_waveform.isChecked(),
            companion_label=self.companion_label.text().strip(),
            companion_url=self.companion_url.text().strip(),
            attribution=self.attribution.text().strip() or "auto",
            source_pdf=self.source_pdf.text().strip(),
        )
        return cfg

    def apply_to_studio(self):
        cfg = self._collect()
        pub = self.publish_tab.collect_cfg()
        video.save_global_defaults(cfg["companion_label"], cfg["companion_url"])
        youtube_publish.save_global_defaults(pub)
        self.studio.prefs["video"] = cfg
        self.studio.prefs["youtube_publish"] = pub
        self.studio.save()
        self.studio.update_video_ui()
        return cfg, pub

    def set_running(self, active):
        self.running = active
        self.preview_btn.setEnabled((not active) and bool(self.edition))
        self.build_btn.setEnabled((not active) and bool(self.edition))
        self.save_btn.setEnabled(not active)
        self.stop_btn.setVisible(active)
        self.publish_tab.set_busy(active)

    def set_progress_text(self, text):
        self.status.setText(text)
        self.publish_tab.pub_status.setText(text)

    def _run_video(self, preview_seconds=None):
        if self.running or not self.edition:
            return
        self.apply_to_studio()
        self.set_running(True)
        self.open_btn.hide()
        self.status.setText("Preparing YouTube video generation…")
        self.studio.start_youtube_video(self.edition, preview_seconds=preview_seconds, dialog=self)

    def complete(self, result, message, action="youtube_video"):
        self.set_running(False)
        if action in ("youtube_prepare", "youtube_publish"):
            self.publish_tab.on_job_done(action, result, message)
            return
        self.status.setText(message)
        if result and result.get("folder"):
            self._last_folder = Path(result["folder"])
            self.open_btn.show()
            self.publish_tab._load_existing_package()

    def _open_output(self):
        if self._last_folder and self._last_folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_folder)))

    def save_and_close(self):
        if self.running:
            return
        cfg, pub = self.apply_to_studio()
        self.changes = {"video": cfg, "youtube_publish": pub}
        self.accept()

    def closeEvent(self, event):
        if self.running:
            QMessageBox.information(self, "YouTube job running", "Click Stop or wait for the current YouTube job to finish.")
            event.ignore()
            return
        super().closeEvent(event)

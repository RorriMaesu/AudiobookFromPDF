"""Book metadata, cover artwork, mastering quality, and extra deliverable formats."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout,
)

import audio
import mixing
from storage import ROOT
from window import button, label, line, paper


class ExportOptionsDialog(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.book = studio.book
        self.prefs = studio.prefs
        self.opts = audio.export_options(self.prefs, self.book)
        self.changes = None

        self.setWindowTitle("Book metadata & export options")
        self.resize(680, 620)
        self.setMinimumWidth(610)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)
        outer.addLayout(line(label("Book & export options", "Large"), None, label("THIS BOOK", "Tag")))

        # Card 1: Metadata & Cover Art
        meta_card, meta = paper(14)
        meta.addWidget(label("Audiobook metadata & cover", "Title"))
        top = QHBoxLayout()
        top.setSpacing(14)

        fields = QVBoxLayout()
        fields.setSpacing(8)
        self.title = QLineEdit(self.opts["title"])
        self.title.setAccessibleName("Audiobook title")
        self.author = QLineEdit(self.opts["author"])
        self.author.setPlaceholderText("Author name (optional)")
        self.author.setAccessibleName("Author")
        self.narrator = QLineEdit(self.opts["narrator"])
        default_narrator = studio.voice.currentText().split("·")[0].strip() if studio.voice.currentText() else ""
        self.narrator.setPlaceholderText(f"e.g. {default_narrator}" if default_narrator else "Narrator credit")
        self.narrator.setAccessibleName("Narrator credit")
        self.year = QLineEdit(self.opts["year"])
        self.year.setMaxLength(10)
        self.year.setPlaceholderText("e.g. 2026")
        self.year.setAccessibleName("Release year")

        for name, widget in (("Title", self.title), ("Author", self.author),
                             ("Narrator", self.narrator), ("Year", self.year)):
            lbl = label(name)
            lbl.setMinimumWidth(68)
            fields.addLayout(line(lbl, (widget, 1)))
        top.addLayout(fields, 1)

        # Cover thumbnail box
        cover_col = QVBoxLayout()
        cover_col.setSpacing(6)
        self.cover_path = self.opts["cover"]
        self.thumb = QLabel("No cover")
        self.thumb.setFixedSize(116, 116)
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setStyleSheet(
            "background:#f3f5fc; border:1px dashed #c2cbe2; border-radius:10px; color:#6b7c9a; font-size:12px;"
        )
        cover_col.addWidget(self.thumb, 0, Qt.AlignCenter)
        cover_btns = QHBoxLayout()
        cover_btns.setSpacing(6)
        choose_cover = button("Cover…", self.pick_cover, "Quiet")
        self.clear_cover_btn = button("Clear", self.clear_cover)
        cover_btns.addWidget(choose_cover)
        cover_btns.addWidget(self.clear_cover_btn)
        cover_col.addLayout(cover_btns)
        top.addLayout(cover_col)
        meta.addLayout(top)
        outer.addWidget(meta_card)

        # Card 2: Encoding, Loudness & Deliverables
        fmt_card, fmt = paper(14)
        fmt.addWidget(label("Audio quality & deliverables", "Title"))

        self.mp3_br = QComboBox()
        self.mp3_br.setAccessibleName("MP3 bitrate")
        for br, desc in (("96k", "96 kbps (compact)"), ("128k", "128 kbps (standard)"), ("192k", "192 kbps (high)")):
            self.mp3_br.addItem(desc, br)
        self.mp3_br.setCurrentIndex(max(0, self.mp3_br.findData(self.opts["mp3_bitrate"])))

        self.aac_br = QComboBox()
        self.aac_br.setAccessibleName("M4B AAC bitrate")
        for br, desc in (("80k", "80 kbps (compact)"), ("96k", "96 kbps (standard)"),
                         ("128k", "128 kbps (music-rich)"), ("160k", "160 kbps (studio)")):
            self.aac_br.addItem(desc, br)
        self.aac_br.setCurrentIndex(max(0, self.aac_br.findData(self.opts["aac_bitrate"])))
        fmt.addLayout(line(label("MP3 quality"), (self.mp3_br, 1), label("M4B quality"), (self.aac_br, 1)))

        self.normalize = QCheckBox("Normalize narration loudness even when background music is off")
        self.normalize.setChecked(bool(self.opts["normalize"]))
        self.lufs = QComboBox()
        self.lufs.setAccessibleName("Narration loudness target")
        for val, text in mixing.LOUDNESS_TARGETS.items():
            self.lufs.addItem(text, val)
        lufs_idx = self.lufs.findData(self.opts["target_lufs"])
        self.lufs.setCurrentIndex(lufs_idx if lufs_idx >= 0 else 0)
        self.normalize.toggled.connect(self.lufs.setEnabled)
        self.lufs.setEnabled(self.normalize.isChecked())
        fmt.addWidget(self.normalize)
        fmt.addLayout(line(label("Loudness target"), (self.lufs, 1)))

        self.flac = QCheckBox("Also export lossless FLAC chapter masters")
        self.flac.setChecked(bool(self.opts["flac"]))
        self.transcript = QCheckBox("Also export sample-accurate WebVTT and SRT reading transcripts")
        self.transcript.setChecked(bool(self.opts["transcript"]))
        fmt.addWidget(self.flac)
        fmt.addWidget(self.transcript)
        outer.addWidget(fmt_card)

        # Card 3: Optional Copy Destination
        dest_card, dest = paper(14)
        dest.addWidget(label("Additional export folder (optional)", "Title"))
        self.copy_to = QLineEdit(self.opts["copy_to"])
        self.copy_to.setPlaceholderText("Leave blank to keep exports only in the private studio folder")
        self.copy_to.setClearButtonEnabled(True)
        self.copy_to.setAccessibleName("Additional export folder")
        browse_dest = button("Choose folder…", self.pick_dest, "Quiet")
        dest.addLayout(line((self.copy_to, 1), browse_dest))
        dest.addWidget(label("When set, finished M4B, MP3, FLAC, and transcript files are also copied into a book subfolder there."))
        outer.addWidget(dest_card)

        outer.addStretch()
        cancel = button("Cancel", self.reject)
        save = button("Apply to book", self.save_settings, "Primary")
        outer.addLayout(line(None, cancel, save))

        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        save.setDefault(True)
        self._refresh_cover()

    def _refresh_cover(self):
        path = Path(self.cover_path) if self.cover_path else None
        if path and path.is_file():
            pix = QPixmap(str(path))
            if not pix.isNull():
                self.thumb.setPixmap(pix.scaled(112, 112, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.thumb.setToolTip(str(path))
                self.clear_cover_btn.setEnabled(True)
                return
        self.thumb.setPixmap(QPixmap())
        self.thumb.setText("No cover")
        self.thumb.setToolTip("")
        self.clear_cover_btn.setEnabled(False)

    def pick_cover(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose audiobook cover art", str(ROOT),
            "Images (*.jpg *.jpeg *.png *.webp);;All files (*.*)",
        )
        if path:
            self.cover_path = path
            self._refresh_cover()

    def clear_cover(self):
        self.cover_path = ""
        self._refresh_cover()

    def pick_dest(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose export destination folder",
                                                  self.copy_to.text() or str(ROOT))
        if folder:
            self.copy_to.setText(folder)

    def save_settings(self):
        self.changes = {
            "export": dict(
                title=self.title.text().strip() or self.book["title"],
                author=self.author.text().strip(),
                narrator=self.narrator.text().strip(),
                year=self.year.text().strip(),
                cover=self.cover_path,
                normalize=self.normalize.isChecked(),
                target_lufs=float(self.lufs.currentData() or -19.0),
                mp3_bitrate=self.mp3_br.currentData() or "128k",
                aac_bitrate=self.aac_br.currentData() or "96k",
                flac=self.flac.isChecked(),
                transcript=self.transcript.isChecked(),
                copy_to=self.copy_to.text().strip(),
            )
        }
        self.accept()

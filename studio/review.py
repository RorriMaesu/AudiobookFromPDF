"""Local comparison of exported recordings with their original spoken script."""
from hashlib import sha256
import json
import subprocess
import wave
import winsound

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QTextDocument
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QPlainTextEdit, QPushButton, QTextEdit, QVBoxLayout, QWidget)

from check_audio import clip_pcm, report_path, runtime
from findings import load_review, recurring, same_difference
from speech_diff import LABELS, category
from terms import focus_term
from storage import DATA, StudioError, read, safe, write


class CheckScope(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Check audio")
        self.setMinimumWidth(470)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel("How much should we check?", objectName="Large"))
        layout.addWidget(QLabel("Compare your exported MP3s with the script on this computer.", objectName="Hint"))
        self.full = False
        for full, title, hint in (
            (False, "Quick check", "Listen for differences in up to eight selected recordings."),
            (True, "Check every recording", "Cover the entire export. Stop anytime and resume with the same option."),
        ):
            button = QPushButton(title, objectName="Primary" if not full else "Quiet")
            button.clicked.connect(lambda _, value=full: self.choose(value))
            layout.addWidget(button)
            layout.addWidget(QLabel(hint, objectName="Hint"))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel, 0, Qt.AlignRight)

    def choose(self, full):
        self.full = full
        self.accept()


class AudioReview(QDialog):
    def __init__(self, parent, folder):
        super().__init__(parent)
        self.folder = folder
        self.samples, self.total, recorded_voice = load_review(folder, report_path(folder))
        self.groups = recurring(self.samples)
        self.visible = []
        self.current_ids = []
        self.batch = []
        self.run_full = False
        self.item = None
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.stop)
        self.mark_file = folder / "speech-review.json"
        self.revision = (folder / "index.json").stat().st_mtime_ns
        state = read(self.mark_file, {})
        self.reviewed = set(state["reviewed"]) if state.get("revision") == self.revision else set()
        self.keys = [sha256(json.dumps([s["file"], s["start"], s.get("spoken", s["expected"]),
                                        s["heard"]]).encode()).hexdigest() for s in self.samples]
        self.labels = [category(s) for s in self.samples]
        self.setWindowTitle("Audio report")
        self.resize(974, 632)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(QLabel("Audio report", objectName="Large"))
        if recorded_voice:
            ix = parent.voice.findData(recorded_voice)
            narrator = parent.voice.itemText(ix).split("·")[0].strip() if ix >= 0 else "an unavailable voice"
            text = f"Recorded with {narrator}"
            if parent.voice.currentData() and parent.voice.currentData() != recorded_voice:
                text += "   ·   Preview with " + parent.voice.currentText().split("·")[0].strip()
            header.addSpacing(8)
            header.addWidget(QLabel(text, objectName="Hint"))
        header.addStretch()
        self.by_term = QPushButton(f"Recurring terms  ·  {len(self.groups)}")
        self.by_term.setCheckable(True)
        self.by_term.setVisible(bool(self.groups))
        self.by_term.clicked.connect(self.toggle_terms)
        header.addWidget(self.by_term)
        self.all_button = QPushButton("Check every recording", objectName="Quiet")
        self.all_button.setVisible(bool(runtime()) and len(self.samples) < self.total)
        self.all_button.clicked.connect(self.check_all)
        header.addWidget(self.all_button)
        layout.addLayout(header)
        self.summary = QLabel(objectName="Tag")
        layout.addWidget(self.summary)
        self.tip = QLabel(objectName="Hint")
        self.tip.setWordWrap(True)
        layout.addWidget(self.tip)
        filters = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.setAccessibleName("Filter audio comparisons")
        self.filter.addItems(["Needs review", "All checked", "Reviewed"] +
                             [label for label in LABELS if label in self.labels])
        if self.groups:
            self.filter.addItem("Recurring terms")
        if not self.pending():
            self.filter.setCurrentIndex(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a term, chapter or PDF page")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search audio report")
        filters.addWidget(self.filter)
        filters.addWidget(self.search, 1)
        layout.addLayout(filters)
        self.list = QListWidget()
        self.list.setMinimumWidth(270)
        self.list.setMaximumWidth(330)
        self.list.setAccessibleName("Audio comparisons by page")
        column = QVBoxLayout()
        self.navigator = QWidget()
        nav = QHBoxLayout(self.navigator)
        nav.setContentsMargins(0, 0, 0, 0)
        self.position = QLabel(objectName="Mint")
        self.position.setTextFormat(Qt.PlainText)
        nav.addWidget(self.position, 1)
        self.prev = QPushButton("‹  Prev")
        self.next = QPushButton("Next  ›")
        self.skip = QPushButton("Next to review", objectName="Quiet")
        self.skip.setToolTip("Skip reviewed samples, then continue to the next term in this view.")
        self.skip.clicked.connect(self.next_pending)
        self.prev.clicked.connect(lambda: self.display(self.offset-1))
        self.next.clicked.connect(lambda: self.display(self.offset+1))
        nav.addWidget(self.prev)
        nav.addWidget(self.next)
        nav.addWidget(self.skip)
        column.addWidget(self.navigator)
        self.expected = QPlainTextEdit(readOnly=True)
        self.heard = QPlainTextEdit(readOnly=True)
        self.expected.setAccessibleName("Script at export")
        self.heard.setAccessibleName("Local transcription")
        self.changes = QLabel(objectName="Hint")
        self.changes.setTextFormat(Qt.PlainText)
        self.changes.setWordWrap(True)
        self.script_label = QLabel("Script at export", objectName="Title")
        for heading, field in [(self.script_label, self.expected), (QLabel("Whisper heard", objectName="Title"), self.heard)]:
            column.addWidget(heading)
            column.addWidget(field, 1)
        column.addWidget(self.changes)
        content = QHBoxLayout()
        content.setSpacing(16)
        content.addWidget(self.list)
        content.addLayout(column, 1)
        layout.addLayout(content, 1)
        buttons = QHBoxLayout()
        self.play = QPushButton("▶  Play sample", objectName="Quiet")
        self.play.clicked.connect(self.listen)
        buttons.addWidget(self.play)
        self.mark = QPushButton("Mark reviewed")
        self.mark.clicked.connect(self.toggle_reviewed)
        buttons.addWidget(self.mark)
        self.alike = QPushButton()
        self.alike.clicked.connect(lambda: self.toggle_reviewed(batch=True))
        self.alike.setToolTip("Only the same script and transcript difference in this view. Audio is unchanged.")
        buttons.addWidget(self.alike)
        self.pronounce = QPushButton("Fix pronunciation")
        self.pronounce.clicked.connect(self.fix_term)
        buttons.addWidget(self.pronounce)
        buttons.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        self.go = QPushButton("Show passage", objectName="Primary")
        self.go.clicked.connect(self.accept)
        buttons.addWidget(self.go)
        layout.addLayout(buttons)
        self.list.currentRowChanged.connect(self.show_sample)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.finished.connect(self.stop)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.refresh()

    def check_all(self):
        self.run_full = True
        self.reject()

    def fix_term(self):
        self.stop()
        term = focus_term(self.item)
        if term:
            message = self.parent().pronunciations(term=term, ids=self.item["ids"], samples=self.samples)
            if message:
                self.tip.setText(message)

    def toggle_terms(self, checked):
        self.filter.setCurrentText("Recurring terms" if checked else "Needs review")

    def pending(self):
        return [i for i, label in enumerate(self.labels)
                if label != "Matched" and self.keys[i] not in self.reviewed]

    def matches(self, i, query):
        item = self.samples[i]
        return not query or any(query in text.casefold() for text in
                                (item["expected"], item.get("spoken", ""), item["heard"],
                                 item["file"], str(item["pages"])))

    def refresh(self, *_, position=0, selected=None):
        pending = self.pending()
        self.summary.setText(f"{len(self.samples):,} of {self.total:,} checked    /    "
                             f"{len(pending):,} to review    /    "
                             f"{sum(k in self.reviewed for k in self.keys):,} reviewed")
        query = self.search.text().strip().casefold()
        current = self.filter.currentText()
        self.grouped = current == "Recurring terms"
        self.by_term.setChecked(self.grouped)
        self.tip.setText("Listen before marking a set reviewed. Only matching differences are included. Other findings stay in Needs review."
                         if self.grouped else "Whisper can mishear a word. Play the recording before deciding whether to change it.")
        self.visible = []
        self.list.blockSignals(True)
        self.list.clear()
        if self.grouped:
            for term, group in self.groups:
                ids = [i for i in group if query in term.casefold() or self.matches(i, query)]
                if not ids:
                    continue
                done = sum(self.keys[i] in self.reviewed for i in ids)
                status = "Reviewed" if done == len(ids) else f"{len(ids)-done} of {len(ids)} left"
                self.add_row(ids, f"{term}    ·    {status}", f"{term}  ·  {len(ids)} recordings")
        else:
            order = (sorted(pending, key=lambda i: LABELS.index(self.labels[i]))
                     if current == "Needs review" else range(len(self.samples)))
            for i in order:
                done = self.keys[i] in self.reviewed
                if current == "Reviewed" and not done or current in LABELS and self.labels[i] != current:
                    continue
                if not self.matches(i, query):
                    continue
                title = "Reviewed" if done else self.labels[i]
                self.add_row([i], f"{title}    ·    {self.location(i)}", self.samples[i]["file"])
        self.list.blockSignals(False)
        if self.visible:
            row = min(max(0, position), len(self.visible)-1)
            self.list.blockSignals(True)
            self.list.setCurrentRow(row)
            self.list.blockSignals(False)
            self.show_sample(row, selected)
        else:
            self.show_sample(-1)

    def location(self, i):
        item = self.samples[i]
        mins, secs = divmod(int(item["start"]), 60)
        return f"p. {item['pages'][0]}    ·    {mins:02}:{secs:02}"

    def add_row(self, ids, title, tooltip):
        self.list.addItem(title)
        self.list.item(self.list.count()-1).setToolTip(tooltip)
        self.visible.append(ids)

    def toggle_reviewed(self, _=False, *, batch=False):
        if self.item is None or batch and not self.batch:
            return
        row = self.list.currentRow()
        i = self.current_ids[self.offset]
        ids = self.batch if batch else [i]
        updated = self.reviewed ^ {self.keys[j] for j in ids}
        try:
            if (self.folder / "index.json").stat().st_mtime_ns != self.revision:
                self.changes.setText("The export has changed. Close this report and open the new one.")
                return
            write(self.mark_file, dict(revision=self.revision, reviewed=sorted(updated)))
        except (StudioError, OSError):
            self.changes.setText("Could not save this decision. Check the data drive.")
            return
        self.reviewed = updated
        self.refresh(position=row, selected=i if self.grouped else None)

    def show_sample(self, row, selected=None):
        self.stop()
        self.play.setEnabled(row >= 0)
        self.go.setEnabled(row >= 0)
        self.pronounce.setEnabled(False)
        self.navigator.setVisible(self.grouped and row >= 0)
        self.alike.hide()
        self.batch = []
        if row < 0:
            self.mark.setEnabled(False)
            self.item = None
            self.current_ids = []
            self.expected.clear()
            self.heard.clear()
            self.changes.setText("No recordings in this view. Change the filter to see other comparisons.")
            return
        self.current_ids = self.visible[row]
        if selected in self.current_ids:
            self.display(self.current_ids.index(selected))
        else:
            self.display(next((j for j, i in enumerate(self.current_ids) if self.keys[i] not in self.reviewed), 0))

    def next_pending(self):
        row = self.list.currentRow()
        for step in range(len(self.visible)):
            r = (row + step) % len(self.visible)
            ids = self.visible[r]
            if step:
                if any(self.keys[i] not in self.reviewed for i in ids):
                    self.list.setCurrentRow(r)
                    return
            else:
                for j in range(1, len(ids)):
                    offset = (self.offset + j) % len(ids)
                    if self.keys[ids[offset]] not in self.reviewed:
                        self.display(offset)
                        return

    def display(self, offset):
        self.stop()
        self.offset = offset
        i = self.current_ids[offset]
        self.item = self.samples[i]
        done = self.keys[i] in self.reviewed
        self.position.setText(f"Sample {offset+1} of {len(self.current_ids)}    ·    {self.location(i)}"
                              + ("    ·    Reviewed" if done else ""))
        self.position.setToolTip(self.item["file"])
        self.prev.setEnabled(offset > 0)
        self.next.setEnabled(offset + 1 < len(self.current_ids))
        self.skip.setEnabled(self.grouped and any(j != i and self.keys[j] not in self.reviewed
                                                  for group in self.visible for j in group))
        term = focus_term(self.item)
        self.pronounce.setEnabled(bool(term))
        self.pronounce.setToolTip(f"Try a book-wide correction for {term}." if term else
                                  "Select a wording difference or use Pronunciations in the script.")
        self.mark.setEnabled(bool(self.item["changes"]))
        self.mark.setText("Reopen" if done else "Mark reviewed")
        alike = same_difference(self.samples, self.current_ids, i) if self.grouped else []
        self.batch = [j for j in alike if (self.keys[j] in self.reviewed) == done]
        count = len(self.batch)
        self.alike.setVisible(count > 1)
        if count > 1:
            self.mark.setText("Reopen this one" if done else "Mark this one")
            self.alike.setText(f"Reopen {count} matching" if done else f"Mark {count} reviewed")
        self.script_label.setText("Book spelling" if "spoken" in self.item else "Script at export")
        self.expected.setToolTip(self.item.get("spoken", ""))
        self.highlight(self.expected, "expected", "#e4ddff")
        self.highlight(self.heard, "heard", "#ffe7bc")
        pairs = dict.fromkeys((d["expected"], d["heard"]) for d in self.item["changes"])
        diffs = [f"“{a[:38] or '—'}” → “{b[:38] or '—'}”" for a, b in list(pairs)[:3]]
        if count > 1:
            diffs.append(f"{count} matching recordings")
        if self.item.get("written_match"):
            self.changes.setText("Whisper transcribed the original spelling of a saved pronunciation.")
        else:
            self.changes.setText("    ".join(diffs) or "The words match after basic formatting cleanup.")

    def highlight(self, field, key, color):
        field.setPlainText(self.item[key])
        highlights = []
        for phrase in {d[key] for d in self.item["changes"] if d[key]}:
            start = 0
            while True:
                cursor = field.document().find(phrase, start, QTextDocument.FindWholeWords)
                if cursor.isNull():
                    break
                mark = QTextEdit.ExtraSelection()
                mark.cursor = cursor
                mark.format.setBackground(QColor(color))
                highlights.append(mark)
                start = cursor.selectionEnd()
        field.setExtraSelections(highlights)
        if highlights:
            cursor = min((h.cursor for h in highlights), key=lambda c: c.selectionStart())
            cursor.clearSelection()
            field.setTextCursor(cursor)
            field.centerCursor()

    def stop(self, *_):
        if self.timer.isActive() or self.play.text() == "Stop sample":
            winsound.PlaySound(None, 0)
            self.timer.stop()
            self.play.setText("▶  Play sample")

    def listen(self):
        if self.timer.isActive():
            self.stop()
            return
        try:
            pcm = clip_pcm(self.folder, self.item)
            target = safe(DATA / "temp" / "review.wav")
            with wave.open(str(target), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                wav.writeframes(pcm)
            winsound.PlaySound(str(target), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            self.timer.start(round(len(pcm)/32) + 100)
            self.play.setText("Stop sample")
        except (RuntimeError, OSError, subprocess.SubprocessError, StudioError):
            self.changes.setText("Could not play this sample. Check the chapter file and your audio device.")

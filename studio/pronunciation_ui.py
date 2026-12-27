"""Listen to a short example before committing one book-wide pronunciation."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLineEdit, QListWidget, QPlainTextEdit,
    QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from medical import GUIDED, active, automatic_changes
from narration import Pronunciation, can_fold
from storage import StudioError
from terms import BookTerms, updated
from window import button, label, line, paper


class PronunciationDialog(QDialog):
    def __init__(self, studio, samples=(), initial="", focus_ids=()):
        super().__init__(studio)
        self.studio = studio
        self.prefs = studio.prefs
        self.index = BookTerms(studio.book, self.prefs, samples)
        self.focus_ids = set(focus_ids)
        self.saved = self.prefs.get("replacements", {})
        self.profile = self.prefs.get("medical_profile", {})
        self.automatic = active(self.prefs)
        self.enabled = self.prefs.get("auto_medical", True)
        self.confirmation = ""
        self.term = ""
        self.changes = None
        self.running = False
        self.setWindowTitle("Book pronunciations")
        self.resize(945, 625)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(11)
        outer.addLayout(line(label("Pronunciations", "Large"), None, label("THIS BOOK", "Tag")))
        self.auto_toggle = button("Turn off for book" if self.enabled else "Turn on for book",
                                  self.toggle_auto, "Quiet")
        self.review_auto = button("Review automatic", self.show_auto)
        self.auto_toggle.setVisible(bool(self.profile))
        self.review_auto.setVisible(bool(self.profile))
        if self.profile:
            count = sum(e.name in self.automatic for e in self.index.entries)
            guided = sum(e.name in self.index.hints for e in self.index.entries)
            state = f"{count} automatic" if self.enabled else "Automatic off"
            summary = f"{len(self.index.glossary):,} glossary terms  ·  {guided:,} suggestions  ·  {state} for this voice"
        else:
            summary = "Choose a term or type your own. A transcription difference is a reason to listen."
        outer.addLayout(line(label(summary), None, self.review_auto, self.auto_toggle))
        self.body = QWidget()
        layout = QHBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        left, browser = paper(14)
        self.search = QLineEdit()
        self.search.setAccessibleName("Search or enter a pronunciation term")
        self.search.setPlaceholderText("Search or type a term")
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(64)
        browser.addWidget(self.search)
        self.filter = QComboBox()
        self.filter.setAccessibleName("Term source")
        self.filter.addItems(["All terms", "Audio report", "Pronunciation guide", "Glossary", "My rules"])
        if self.profile:
            self.filter.addItem("Automatic for this voice")
        browser.addWidget(self.filter)
        self.list = QListWidget()
        self.list.setAccessibleName("Book terms and recordings flagged")
        self.list.setUniformItemSizes(True)
        browser.addWidget(self.list, 1)
        self.found = label("")
        browser.addWidget(self.found)
        layout.addWidget(left, 35)
        right, edit = paper(16)
        self.heading = label("", "Title")
        self.impact = label("", "Mint")
        self.impact.setWordWrap(True)
        edit.addWidget(self.heading)
        edit.addWidget(self.impact)
        self.fold = QCheckBox("Include other capitalizations")
        self.fold.setToolTip("Match whole terms. Singulars and plurals stay separate.")
        edit.addWidget(self.fold)
        self.target = QLineEdit()
        self.target.setAccessibleName("Read aloud as")
        self.target.setMaxLength(120)
        self.target.setPlaceholderText("Type how the narrator should say it")
        self.origin = label("", "Tag")
        edit.addLayout(line(label("Read aloud as", "Title"), None, self.origin))
        edit.addWidget(self.target)
        self.location = label("", "Hint")
        self.back = button("‹  Prev", lambda: self.move(-1))
        self.next = button("Next  ›", lambda: self.move(1))
        edit.addLayout(line((self.location, 1), self.back, self.next))
        self.example = QPlainTextEdit(readOnly=True)
        self.example.setAccessibleName("Pronunciation in context")
        self.example.setMinimumHeight(90)
        edit.addWidget(self.example, 1)
        self.before = button("▶  Original", lambda: self.listen(False), "Quiet")
        self.after = button("▶  Correction", lambda: self.listen(True), "Quiet")
        self.voice = label(studio.voice.currentText(), "Hint")
        edit.addLayout(line(self.before, self.after, None, self.voice))
        layout.addWidget(right, 65)
        outer.addWidget(self.body, 1)
        self.status = label("")
        self.status.setWordWrap(True)
        self.stop = button("Stop", self.stop_audio)
        self.stop.hide()
        outer.addLayout(line((self.status, 1), self.stop))
        self.remove = button("Remove rule", self.remove_rule)
        self.keep = button("Keep original", self.toggle_term)
        self.cancel = button("Cancel", self.reject)
        self.apply = button("Apply to book", self.save_rule, "Primary")
        outer.addLayout(line(self.remove, self.keep, None, self.cancel, self.apply))
        self.list.currentRowChanged.connect(self.pick)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.fold.toggled.connect(self.locate)
        self.target.textChanged.connect(self.validate)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.apply.setDefault(True)
        if initial:
            self.search.setText(initial)
        else:
            self.refresh()

    def refresh(self, *_):
        query = self.search.text().strip()
        lower = query.casefold()
        mode = self.filter.currentIndex()
        entries = [e for e in self.index.entries if lower in e.name.casefold() and
                   (not mode or mode == 1 and e.flags or mode == 2 and e.name in self.index.hints
                    or mode == 3 and e.name.casefold() in self.index.glossary
                    or mode == 4 and e.kind == "Saved" or mode == 5 and e.name in self.profile)]
        entries.sort(key=lambda e: (e.name != query, e.name.casefold() != lower, e.kind != "Saved",
                                    not e.flags, e.name not in self.automatic))
        self.names = []
        self.list.blockSignals(True)
        self.list.clear()
        exact = any(e.name.casefold() == lower for e in entries)
        custom = bool(query and not exact and not mode)
        if custom:
            self.list.addItem("Use “" + query + "”")
            self.names.append(query)
        for e in entries:
            suffix = ("Saved" if e.kind == "Saved" else "Auto" if e.name in self.automatic
                      else "Original" if e.name in self.prefs.get("keep_original", ())
                      else f"{e.flags} flagged" if e.flags else f"{e.count:,} written")
            self.list.addItem(e.name + "    ·    " + suffix)
            self.list.item(self.list.count()-1).setToolTip(e.name)
            self.names.append(e.name)
        self.list.blockSignals(False)
        noun = "term" if len(entries) == 1 else "terms"
        self.found.setText(f"{len(entries):,} {noun}  ·  Whole words only")
        if self.names:
            # Avoid scanning every expansion for single letters as the user types.
            suggesting = custom and len(query) < 3 and entries and self.search.hasFocus()
            self.list.setCurrentRow(1 if suggesting else 0)
        else:
            self.pick(-1)

    def pick(self, i):
        self.term = self.names[i] if i >= 0 else ""
        self.heading.setText(self.term or "Search for a word or phrase")
        self.heading.setWordWrap(True)
        saved = self.term in self.saved
        hint = self.profile.get(self.term, self.index.hints.get(self.term, ""))
        on = self.term in self.automatic
        skipped = self.term in self.prefs.get("keep_original", ())
        self.origin.setText("SAVED" if saved else "AUTOMATIC" if on else "ORIGINAL KEPT" if skipped
                            else "PHRASE SUGGESTION" if hint and self.term.casefold() not in GUIDED
                            else "TRY THIS SPELLING" if hint else "CUSTOM")
        self.remove.setVisible(saved)
        self.keep.setVisible(self.enabled and not saved and (on or skipped and self.term in self.profile))
        self.keep.setText("Keep original" if on else "Restore automatic")
        self.fold.blockSignals(True)
        self.fold.setEnabled(can_fold(self.term))
        self.fold.setChecked(self.term in self.prefs.get("folded_terms", []) if saved else can_fold(self.term))
        self.fold.blockSignals(False)
        self.target.blockSignals(True)
        self.target.setText(self.saved.get(self.term, hint))
        self.target.setEnabled(bool(self.term))
        self.target.blockSignals(False)
        self.locate()

    def locate(self):
        self.error = ""
        try:
            self.hits = self.index.find(self.term, self.fold.isChecked())
        except StudioError as exc:
            self.hits = []
            self.error = str(exc)
        self.position = next((i for i, h in enumerate(self.hits) if h.row["id"] in self.focus_ids),
                             next((i for i, h in enumerate(self.hits) if h.selected), 0))
        count = len(self.hits)
        chapters = len({h.chapter for h in self.hits})
        selected = sum(h.selected for h in self.hits)
        matches = "match" if count == 1 else "matches"
        scope = "chapter" if chapters == 1 else "chapters"
        self.impact.setText(f"{count:,} {matches}  ·  {chapters:,} {scope}  ·  {selected:,} in current selection"
                            if count else "No whole terms found in the current reading mode.")
        self.move(0)

    def move(self, step):
        self.position += step
        self.back.setEnabled(self.position > 0)
        self.next.setEnabled(self.position + 1 < len(self.hits))
        self.location.setText("")
        self.original = ""
        if self.hits:
            hit = self.hits[self.position]
            self.location.setText(f"Example {self.position+1:,} of {len(self.hits):,}   ·   PDF page {hit.row['page']}")
            self.chapter = self.index.book["chapters"][hit.chapter]
            self.row = dict(hit.row, text=hit.excerpt())
            self.row["raw"] = self.row["text"]
        self.validate()

    def spoken(self, changes):
        prefs = {**self.prefs, **changes, "edits": {}}
        return Pronunciation(self.chapter, prefs, self.index.book["structured"]).line(self.row, prefs)

    def validate(self, *_):
        if self.running:
            return
        self.stop_audio()
        self.apply.setEnabled(False)
        self.before.setEnabled(False)
        self.after.setEnabled(False)
        self.example.setExtraSelections([])
        self.example.clear()
        self.status.setText(self.error or "Use All terms to search the book or enter a new phrase.")
        if not self.hits:
            return
        try:
            original = updated(self.prefs, self.term, "", False, remove=True)
            original.update(automatic_changes(self.prefs, GUIDED.get(self.term.casefold(), self.term), True))
            self.original = self.spoken(original)
            self.before.setEnabled(bool(self.studio.voice.currentData()))
            self.example.setPlainText(self.original)
            if not self.target.text().strip():
                self.status.setText("Enter a spelling to hear it in context. The original PDF stays unchanged.")
                return
            changes = updated(self.prefs, self.term, self.target.text(), self.fold.isChecked())
            self.proposed = self.spoken(changes)
            if self.proposed == self.original:
                self.status.setText("No change in this example. Check for another rule or a unit expansion.")
                return
        except StudioError as exc:
            self.status.setText(str(exc))
            return
        self.example.setPlainText(self.proposed)
        cursor = self.example.document().find(self.target.text().strip())
        if not cursor.isNull():
            mark = QTextEdit.ExtraSelection()
            mark.cursor = cursor
            mark.format.setBackground(QColor("#ded8ff"))
            mark.format.setForeground(QColor("#352695"))
            self.example.setExtraSelections([mark])
        self.after.setEnabled(bool(self.studio.voice.currentData()))
        already = self.automatic.get(self.term) == self.target.text().strip() and self.fold.isChecked()
        self.apply.setEnabled(not already)
        self.status.setText("Already applied for this voice. Choose Keep original to skip this term throughout the book."
                            if already else "Listen before applying. Unchanged recordings can be reused.")

    def listen(self, corrected):
        self.stop_audio()
        self.running = True
        self.body.setEnabled(False)
        self.apply.setEnabled(False)
        self.remove.setEnabled(False)
        self.keep.setEnabled(False)
        self.auto_toggle.setEnabled(False)
        self.review_auto.setEnabled(False)
        self.cancel.setEnabled(False)
        self.stop.setEnabled(True)
        self.stop.show()
        self.status.setText("Preparing your narrator…")
        self.studio.start(dict(action="render", key=self.studio.key, prefs=self.prefs,
                               only="pronunciation", trial=self.proposed if corrected else self.original,
                               voice=self.studio.voice.currentData()))
        if self.running and not self.studio.busy:
            self.complete(self.studio.status.text())

    def complete(self, message):
        self.running = False
        self.body.setEnabled(True)
        self.cancel.setEnabled(True)
        self.remove.setEnabled(True)
        self.keep.setEnabled(True)
        self.auto_toggle.setEnabled(True)
        self.review_auto.setEnabled(True)
        already = self.automatic.get(self.term) == self.target.text().strip() and self.fold.isChecked()
        self.apply.setEnabled(self.after.isEnabled() and not already)
        self.stop.setVisible(self.studio.player.isActive())
        self.status.setText(message)

    def stop_audio(self):
        if self.running:
            self.studio.cancel()
            self.stop.setEnabled(False)
            self.status.setText("Stopping after this recording…")
        else:
            self.studio.silence()
            self.stop.hide()

    def save_rule(self):
        if self.apply.isEnabled():
            self.changes = updated(self.prefs, self.term, self.target.text(), self.fold.isChecked())
            self.confirmation = f"Saved the pronunciation for “{self.term}” throughout this book."
            self.accept()

    def remove_rule(self):
        self.changes = updated(self.prefs, self.term, "", False, remove=True)
        self.confirmation = f"Removed the personal rule for “{self.term}”."
        if self.term in active({**self.prefs, **self.changes}):
            self.confirmation += " The automatic pronunciation is active again."
        self.accept()

    def show_auto(self):
        self.search.clear()
        self.filter.setCurrentText("Automatic for this voice")

    def toggle_auto(self):
        self.changes = {"auto_medical": not self.enabled}
        self.confirmation = "Automatic pronunciations turned " + ("off." if self.enabled else "on.")
        self.accept()

    def toggle_term(self):
        keep = self.term in self.automatic
        self.changes = automatic_changes(self.prefs, self.term, keep)
        self.confirmation = ("Kept the original" if keep else "Restored automatic pronunciation") + f" for “{self.term}”."
        self.accept()

    def done(self, result):
        if self.running:
            self.stop_audio()
            return
        self.stop_audio()
        super().done(result)

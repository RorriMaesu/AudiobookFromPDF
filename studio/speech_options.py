"""Book-level pronunciation and pacing. Nothing is saved until the user applies it."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from narration import Pronunciation, custom_rules, settings
from pacing import PAUSES
from speaker import voices
from storage import StudioError


class SpeechOptions(QDialog):
    def __init__(self, parent, chapter, row, prefs, structured):
        super().__init__(parent)
        self.setWindowTitle("Speech settings")
        self.setMinimumWidth(565)
        self.resize(630, 640)
        self.chapter, self.row, self.prefs, self.structured = chapter, row, prefs, structured
        config = settings(prefs, structured)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        heading.addWidget(QLabel("Speech settings", objectName="Large"))
        heading.addStretch()
        heading.addWidget(QLabel("THIS BOOK", objectName="Tag"))
        layout.addLayout(heading)
        line = QHBoxLayout()
        line.addWidget(QLabel("Pauses between recordings"))
        self.pace = QComboBox()
        self.pace.addItems(list(PAUSES))
        self.pace.setCurrentText(config["pace"])
        self.pace.setAccessibleName("Pauses between recordings")
        line.addStretch()
        line.addWidget(self.pace)
        layout.addLayout(line)
        self.flags = {}
        for name, text in [
            ("flow", "Join sentences across pages, normalize callouts and pause after headings"),
            ("table_summaries", "Summarize textbook tables naturally with AI (show table image on screen)"),
            ("smooth_refs", "Smooth parenthetical '(see Figure X)' callouts in speech (still syncs diagram)"),
            ("units", "Read measurements, ranges and ion symbols aloud"),
            ("terms", "Expand supported abbreviations defined in this chapter"),
        ]:
            field = QCheckBox(text)
            field.setChecked(config[name])
            self.flags[name] = field
            field.toggled.connect(self.update_sample)
            layout.addWidget(field)
        if any(key.startswith("qwen:") for key in voices()):
            speed = QCheckBox("Speed up Qwen narration on compatible GPUs")
            speed.setChecked(prefs.get("gpu_graphs", True))
            speed.setToolTip("Uses the same voice and quality settings. Qwen runs normally if the GPU check fails. "
                             "Only new recordings are affected.")
            self.flags["gpu_graphs"] = speed
            layout.addWidget(speed)
            keep = QCheckBox("Keep Qwen ready for 2 minutes after previews")
            keep.setChecked(prefs.get("keep_gpu", True))
            keep.setToolTip("Speeds up retakes and switching between Mira and Rowan. "
                            "Use Release GPU to free the model's memory sooner.")
            self.flags["keep_gpu"] = keep
            layout.addWidget(keep)
        self.learned = QLabel(objectName="Hint")
        self.learned.setWordWrap(True)
        layout.addWidget(self.learned)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("My pronunciations", objectName="Title"))
        controls.addStretch()
        add = QPushButton("+  Add term", objectName="Quiet")
        add.clicked.connect(self.add_term)
        controls.addWidget(add)
        self.remove = QPushButton("Remove")
        self.remove.clicked.connect(self.remove_term)
        controls.addWidget(self.remove)
        layout.addLayout(controls)
        layout.addWidget(QLabel("Double-click to edit. Use Any case to include different capitalizations.",
                                objectName="Hint"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Written in the book", "Read aloud as", "Any case"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setAccessibleName("Custom pronunciations")
        self.table.setMinimumHeight(94)
        self.table.setStyleSheet("QTableWidget {background:white; color:#1e304a; gridline-color:#dce3f1;"
                                 "border:1px solid #dce3f1; selection-background-color:#e9e6ff;"
                                 "selection-color:#3424a9;} QHeaderView::section {background:#eff2fb;"
                                 "color:#314561; border:none; padding:6px;}")
        layout.addWidget(self.table, 1)
        for source, target in config["replacements"].items():
            self.insert(source, target)
        if not self.table.rowCount():
            self.insert("", "")
        self.table.cellChanged.connect(self.update_sample)
        self.table.currentCellChanged.connect(self.selection)
        self.selection()
        layout.addWidget(QLabel("What the narrator will say", objectName="Title"))
        self.sample = QPlainTextEdit()
        self.sample.setReadOnly(True)
        self.sample.setAccessibleName("Narration for this passage")
        self.sample.setMinimumHeight(82)
        layout.addWidget(self.sample, 1)
        buttons = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.apply = QPushButton("Apply to book", objectName="Primary")
        self.apply.clicked.connect(self.accept)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.apply)
        layout.addLayout(buttons)
        self.update_sample()

    def insert(self, source, target):
        i = self.table.rowCount()
        self.table.insertRow(i)
        self.table.setItem(i, 0, QTableWidgetItem(source))
        self.table.setItem(i, 1, QTableWidgetItem(target))
        field = QTableWidgetItem()
        field.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
        field.setCheckState(Qt.Checked if source in self.prefs.get("folded_terms", []) else Qt.Unchecked)
        self.table.setItem(i, 2, field)

    def selection(self, *_):
        self.remove.setEnabled(self.table.currentRow() >= 0)

    def add_term(self):
        self.insert("", "")
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)
        self.table.editItem(self.table.currentItem())

    def remove_term(self):
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
        self.update_sample()

    def update_sample(self, *_):
        pairs = []
        folded = []
        for i in range(self.table.rowCount()):
            left, right = self.table.item(i, 0), self.table.item(i, 1)
            if left and right:
                pairs.append((left.text(), right.text()))
                field = self.table.item(i, 2)
                if field and field.checkState() == Qt.Checked and left.text().strip():
                    folded.append(left.text().strip())
        try:
            rules = custom_rules(pairs, folded)
        except StudioError as exc:
            self.sample.setPlainText(str(exc))
            self.apply.setEnabled(False)
            return
        self.apply.setEnabled(True)
        self.changes = {k: w.isChecked() for k, w in self.flags.items()}
        self.changes["replacements"] = rules
        self.changes["folded_terms"] = folded
        prefs = {**self.prefs, **self.changes}
        pron = Pronunciation(self.chapter, prefs, self.structured)
        keys = [k for k in pron.learned if not k.endswith("s") and k not in rules]
        self.learned.setText(("Found in this chapter   ·   " + ", ".join(keys)) if keys
                             else "No automatic abbreviation expansions for this chapter.")
        try:
            text = pron.line(self.row, prefs) if self.row else "Select a passage to see its spoken wording here."
        except StudioError as exc:
            text = str(exc)
        self.sample.setPlainText(text)

    def accept(self):
        self.update_sample()
        if self.apply.isEnabled():
            self.changes["pace"] = self.pace.currentText()
            super().accept()

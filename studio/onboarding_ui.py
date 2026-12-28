"""First-run welcome wizard so non-technical users can choose where books and AI models live."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

import storage
from theme import STYLE, app_icon


def _find_existing_comfyui():
    for drive in storage.list_drives():
        root = Path(drive["root"])
        for name in ("ComfyUI", "ComfyUI_windows_portable"):
            cand = root / name
            if (cand / "python_embeded" / "python.exe").is_file() and (cand / "ComfyUI").is_dir():
                return cand
    return None


class OnboardingDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Welcome to AudiobookFromPDF")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(STYLE)
        self.resize(690, 560)
        self.setMinimumWidth(610)
        self.selected_data = storage.recommend_storage_dir()
        self.selected_models = self.selected_data / "models"
        self.linked_comfy = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(12)

        tag = QLabel("FIRST-TIME SETUP")
        tag.setObjectName("Tag")
        title = QLabel("Choose where to store your audiobooks and AI models")
        title.setObjectName("Large")
        title.setWordWrap(True)
        hint = QLabel(
            "Audiobooks and optional local AI models can use several gigabytes of space. "
            "Pick any drive or folder you prefer — you can change or move it anytime later."
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        outer.addWidget(tag)
        outer.addWidget(title)
        outer.addWidget(hint)

        # Quick drive picker cards
        drv_lbl = QLabel("Available drives on this PC")
        drv_lbl.setObjectName("Title")
        outer.addWidget(drv_lbl)
        self.drives = storage.list_drives()
        self.drive_list = QListWidget()
        self.drive_list.setMaximumHeight(115)
        self.drive_list.setAccessibleName("Available drives")
        for idx, d in enumerate(self.drives):
            rec = "   ·   Recommended" if (not d["is_system"] and d["fixed"] and d["free_gb"] >= 10.0 and idx == 0) else ""
            sys_note = " (Windows drive)" if d["is_system"] else ""
            text = f"{d['letter']}  {d['label']}{sys_note}   —   {d['free_gb']:.1f} GB free of {d['total_gb']:.0f} GB{rec}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, d)
            self.drive_list.addItem(item)
        self.drive_list.currentRowChanged.connect(self._drive_picked)
        outer.addWidget(self.drive_list)

        # Books & library folder
        data_row = QHBoxLayout()
        data_lbl = QLabel("Books & exports")
        data_lbl.setMinimumWidth(115)
        self.data_edit = QLineEdit(str(self.selected_data))
        self.data_edit.setAccessibleName("Books and exports folder")
        browse_data = QPushButton("Browse…")
        browse_data.setObjectName("Quiet")
        browse_data.clicked.connect(self._browse_data)
        data_row.addWidget(data_lbl)
        data_row.addWidget(self.data_edit, 1)
        data_row.addWidget(browse_data)
        outer.addLayout(data_row)

        # Separate AI models folder option
        self.same_folder = QCheckBox("Keep downloaded AI models inside the same folder (simplest)")
        self.same_folder.setChecked(True)
        self.same_folder.toggled.connect(self._toggle_models_row)
        outer.addWidget(self.same_folder)

        self.models_widget = QWidget()
        m_row = QHBoxLayout(self.models_widget)
        m_row.setContentsMargins(0, 0, 0, 0)
        m_lbl = QLabel("AI models folder")
        m_lbl.setMinimumWidth(115)
        self.models_edit = QLineEdit(str(self.selected_models))
        self.models_edit.setAccessibleName("AI models install folder")
        browse_models = QPushButton("Browse…")
        browse_models.setObjectName("Quiet")
        browse_models.clicked.connect(self._browse_models)
        m_row.addWidget(m_lbl)
        m_row.addWidget(self.models_edit, 1)
        m_row.addWidget(browse_models)
        self.models_widget.hide()
        outer.addWidget(self.models_widget)

        # Optional auto-detected existing ComfyUI link
        self.found_comfy = _find_existing_comfyui()
        self.link_comfy = QCheckBox(
            f"Also link existing local AI folder ({self.found_comfy}) read-only"
            if self.found_comfy else ""
        )
        self.link_comfy.setChecked(bool(self.found_comfy))
        self.link_comfy.setVisible(bool(self.found_comfy))
        outer.addWidget(self.link_comfy)

        self.space_note = QLabel()
        self.space_note.setObjectName("Mint")
        self.space_note.setWordWrap(True)
        outer.addWidget(self.space_note)
        self.data_edit.textChanged.connect(self._update_space_note)
        self.models_edit.textChanged.connect(self._update_space_note)
        self._update_space_note()

        outer.addStretch()
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        cont = QPushButton("Save and open studio")
        cont.setObjectName("Primary")
        cont.clicked.connect(self._confirm)
        cont.setDefault(True)
        buttons.addWidget(cancel)
        buttons.addWidget(cont)
        outer.addLayout(buttons)

        if self.drives:
            self.drive_list.setCurrentRow(0)

    def _drive_picked(self, row):
        if row < 0 or row >= len(self.drives):
            return
        d = self.drives[row]
        if d["is_system"]:
            target = Path.home() / "AudiobookFromPDF"
        else:
            target = Path(d["root"]) / "AudiobookFromPDF"
        self.data_edit.setText(str(target))
        if self.same_folder.isChecked():
            self.models_edit.setText(str(target / "models"))

    def _toggle_models_row(self, same):
        self.models_widget.setVisible(not same)
        if same:
            self.models_edit.setText(str(Path(self.data_edit.text().strip() or self.selected_data) / "models"))
        self._update_space_note()

    def _browse_data(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose folder for audiobooks & projects",
                                                  self.data_edit.text() or str(Path.home()))
        if folder:
            self.data_edit.setText(folder)
            if self.same_folder.isChecked():
                self.models_edit.setText(str(Path(folder) / "models"))

    def _browse_models(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose folder for downloaded AI models",
                                                  self.models_edit.text() or str(Path.home()))
        if folder:
            self.models_edit.setText(folder)

    def _update_space_note(self):
        import shutil
        raw = self.data_edit.text().strip()
        if not raw:
            self.space_note.setText("Enter or browse to a folder to continue.")
            return
        p = Path(raw)
        probe = p
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        try:
            free_gb = shutil.disk_usage(probe).free / (2**30)
            if free_gb < 5.0:
                self.space_note.setObjectName("Error")
                self.space_note.setText(f"Low space on {probe.drive or probe}: only {free_gb:.1f} GB free. Consider choosing a larger drive.")
            else:
                self.space_note.setObjectName("Mint")
                self.space_note.setText(f"Ready on {probe.drive or probe} ({free_gb:.1f} GB free). Models can be downloaded anytime inside the app.")
            self.space_note.style().polish(self.space_note)
        except OSError:
            self.space_note.setText("Could not inspect free space on that path.")

    def _confirm(self):
        data_raw = self.data_edit.text().strip()
        if not data_raw:
            QMessageBox.warning(self, "Choose a folder", "Please select a folder for your audiobooks.")
            return
        data_dir = Path(data_raw).resolve()
        models_dir = (data_dir / "models") if self.same_folder.isChecked() else Path(self.models_edit.text().strip() or (data_dir / "models")).resolve()
        if not storage._is_writable_dir(data_dir):
            QMessageBox.warning(self, "Folder not writable", f"Cannot write to {data_dir}. Choose another folder.")
            return
        if not storage._is_writable_dir(models_dir):
            QMessageBox.warning(self, "Models folder not writable", f"Cannot write to {models_dir}. Choose another folder.")
            return
        self.selected_data = data_dir
        self.selected_models = models_dir
        self.linked_comfy = self.found_comfy if (self.found_comfy and self.link_comfy.isChecked()) else None
        storage.save_bootstrap(data_dir, models_dir, portable_ai=self.linked_comfy)
        storage.set_roots(data_dir, models_dir)
        storage.prepare()
        if self.linked_comfy:
            payload = {"portable": str(self.linked_comfy)}
            storage.write(storage.DATA / "qwen.json", payload)
            storage.write(storage.DATA / "music.json", payload)
        self.accept()

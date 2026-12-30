"""Desktop window. The document and synthesis processes never run on the Qt event loop."""
from pathlib import Path
import wave
import winsound

from PySide6.QtCore import Qt, QTimer, QUrl, QAbstractListModel, QModelIndex
from PySide6.QtGui import QDesktopServices, QColor, QKeySequence, QShortcut, QTextDocument
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QLabel, QVBoxLayout, QHBoxLayout, QFrame, QPushButton, QComboBox,
    QSpinBox, QListWidget, QListWidgetItem, QListView, QPlainTextEdit, QStackedWidget,
    QProgressBar, QFileDialog, QMessageBox, QCheckBox, QAbstractItemView, QLineEdit, QDialog,
    QSizePolicy,
)

from storage import ROOT, DATA, StudioError, project, read, write, safe
from policy import PRESETS, KINDS, defaults, selection, wording, includes, speech
from reader import VERSION, read_book
from theme import Banner, STYLE, app_icon
from power import AwakeGuard
from speech_options import SpeechOptions
from worker import Worker
import diagnostics
import speaker
import check_audio
import medical
import music
import queue_engine
import video
import youtube_auth
import youtube_publish


class QueueDialog(QDialog):
    """One-click review dialog for rendering chapters one-by-one with smart auto-skip."""
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.plan = None
        self.setWindowTitle("Render all chapters one-by-one")
        self.setMinimumWidth(560)
        self.resize(610, 470)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addLayout(line(label("One-by-one chapter queue", "Large"), None, label("AUTO-SKIP", "Tag")))
        intro = label(
            "Processes one complete chapter at a time (saving each finished chapter before starting the next), "
            "so you can stop anytime or run overnight without losing progress."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.goal_lbl = label("", "Mint")
        layout.addWidget(self.goal_lbl)

        self.skip_chk = QCheckBox("Automatically skip chapters already rendered / published (and resume mid-stage)")
        self.skip_chk.setChecked(True)
        self.skip_chk.toggled.connect(self._refresh)
        layout.addWidget(self.skip_chk)

        self.checked_only_chk = QCheckBox("Only queue chapters currently checked in the sidebar (off = whole book)")
        self.checked_only_chk.setChecked(False)
        self.checked_only_chk.toggled.connect(self._refresh)
        layout.addWidget(self.checked_only_chk)

        self.quota_keep_chk = QCheckBox("If YouTube daily upload limit is reached, keep rendering local MP4s overnight")
        self.quota_keep_chk.setChecked(True)
        layout.addWidget(self.quota_keep_chk)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(180)
        layout.addWidget(self.preview, 1)

        cancel_btn = button("Cancel", self.reject)
        self.start_btn = button("Start queue", self.accept, "Primary")
        layout.addLayout(line(None, cancel_btn, self.start_btn))
        self._refresh()

    def _refresh(self):
        yt_ok = bool(youtube_auth.connected_channel())
        ch_filter = list(self.studio.prefs.get("chapters", [])) if self.checked_only_chk.isChecked() else None
        self.plan = queue_engine.build_chapter_queue(
            self.studio.root, self.studio.book, self.studio.prefs,
            yt_connected=yt_ok, chapter_indices=ch_filter,
            skip_completed=self.skip_chk.isChecked(),
        )
        goal_text = {
            "youtube": "Active pipeline:  Audio  →  1080p Video + 12-pt QA  →  YouTube Auto-Publish + Playlist Sort",
            "video": "Active pipeline:  Audio  →  1080p YouTube Video + 12-pt QA (local files)",
            "audio": "Active pipeline:  Audiobook MP3 + M4B per chapter (local files)",
        }[self.plan["goal"]]
        self.goal_lbl.setText(goal_text)
        self.quota_keep_chk.setVisible(self.plan["goal"] == "youtube")

        lines = [
            f"Ready to run:  {self.plan['to_run_count']} chapter(s) one-by-one",
            f"Auto-skipped:  {self.plan['skipped_count']} chapter(s) already complete",
            "",
        ]
        if self.plan["items"]:
            lines.append("Queued order:")
            for pos, item in enumerate(self.plan["items"], 1):
                stage_note = {
                    "render": "Full render",
                    "youtube_video": "Resume at Video (audio already done)",
                    "youtube_publish": "Resume at YouTube Upload (video already done)",
                }[item["start_action"]]
                lines.append(f"  {pos:2d}. {item['title']}  [{stage_note}]")
        else:
            lines.append("Every eligible chapter is already finished! Uncheck 'Automatically skip' to re-render.")

        if self.plan["skipped"]:
            lines.extend(["", "Already done (will skip):"])
            for s in self.plan["skipped"]:
                lines.append(f"  ✓  {s['title']}  ({s['reason']})")

        self.preview.setPlainText("\n".join(lines))
        self.start_btn.setEnabled(self.plan["to_run_count"] > 0)
        self.start_btn.setText(
            f"Start queue ({self.plan['to_run_count']} chapters)"
            if self.plan["to_run_count"] != 1 else "Start queue (1 chapter)"
        )


def label(value, name="Hint"):
    widget = QLabel(value)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(name)
    return widget


def button(value, handler, style=""):
    btn = QPushButton(value)
    btn.setObjectName(style)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    btn.clicked.connect(handler)
    return btn


def line(*widgets, gap=8):
    layout = QHBoxLayout()
    layout.setSpacing(gap)
    for w in widgets:
        if w is None:
            layout.addStretch()
        elif isinstance(w, tuple):
            layout.addWidget(*w)
        else:
            layout.addWidget(w)
    return layout


def paper(padding=17):
    card = QFrame()
    card.setObjectName("Paper")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(*([padding] * 4))
    layout.setSpacing(10)
    return card, layout


class Passages(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items = []

    def replace(self, items, prefs):
        self.beginResetModel()
        self.items = items
        self.prefs = prefs
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.items) if not parent.isValid() else 0

    def data(self, index, role):
        if not index.isValid():
            return None
        row = self.items[index.row()]
        enabled = includes(row, self.prefs) and wording(row, self.prefs)
        if role == Qt.ForegroundRole and not enabled:
            return QColor("#78859b")
        if role == Qt.DisplayRole:
            name = KINDS[row["kind"]] if enabled else "Skipped"
            text = wording(row, self.prefs) or " ".join(row["raw"].split())
            return f"p. {row['page']}    {name}     {text[:190]}"
        return None


class Studio(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AudiobookFromPDF   ·   Listening studio")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.resize(1230, 840)
        self.setMinimumSize(940, 660)
        self.book = self.prefs = self.current = self.busy = self.output = None
        self.stopping = False
        self.pron_dialog = None
        self.music_dialog = None
        self.video_dialog = None
        self._queue = []
        self._queue_current = None
        self._queue_goal = "audio"
        self._queue_total = 0
        self._queue_done = []
        self._queue_skipped = []
        self._queue_failed = []
        self._queue_quota_paused = False
        self._queue_quota_paused_day = ""
        self._queue_keep_rendering_on_quota = True
        self._queue_saved_chapters = None
        self.awake = AwakeGuard()
        self.player = QTimer(self, singleShot=True)
        self.player.timeout.connect(self.silence)
        self.save_timer = QTimer(self, singleShot=True)
        self.save_timer.timeout.connect(self.save)
        shell = QWidget(objectName="Shell")
        self.setCentralWidget(shell)
        main = QVBoxLayout(shell)
        main.setContentsMargins(16, 10, 16, 10)
        main.setSpacing(9)
        self.library_button = button("Library", self.show_library)
        self.library_button.hide()
        self.open_button = button("Open PDF", self.choose, "Quiet")
        self.music_button = button("Music", self.music_settings)
        self.music_button.setToolTip("Automatically generate local background music and auto-balance under narration (Ctrl+M).")
        self.music_button.hide()
        self.video_button = button("YouTube", self.video_settings)
        self.video_button.setToolTip("Create 1080p YouTube study videos & auto-publish to your channel (Ctrl+Y).")
        self.video_button.hide()
        self.export_button = button("Export", self.export_settings)
        self.export_button.setToolTip("Metadata, cover art, lossless FLAC, transcripts, and export destination (Ctrl+E).")
        self.export_button.hide()
        self.speech_button = button("Speech", self.speech_settings)
        self.speech_button.setToolTip("Measurement reading, abbreviations, and GPU narration settings.")
        self.speech_button.hide()
        self.check_button = button("Check", self.check_export)
        self.check_button.hide()
        self.setup_button = button("Models", self.setup_local_ai)
        self.setup_button.setToolTip("Models & storage: download AI models, choose where books and models live, and diagnostics.")
        self.tutorial_button = button("? Guide", self.show_tutorial, "Quiet")
        self.tutorial_button.setToolTip("Open the animated interactive tutorial or live button spotlight tour (Ctrl+H).")
        self.files = button("Files", self.reveal)
        self.files.setToolTip("Open the finished exports folder.")
        self.files.setEnabled(False)
        self.logo_label = label("AudiobookFromPDF", "Logo")
        self.logo_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.brand_sub = label("  /  LISTENING STUDIO", "Tag")
        self.local_tag = label("●  Local  ", "Mint")
        # Row 1: Clean Brand + Global File Navigation (never clips even at half-screen!)
        main.addLayout(line(self.logo_label, self.brand_sub,
                            None, self.local_tag, self.library_button,
                            self.setup_button, self.tutorial_button, self.files, self.open_button, gap=6))
        self.hero = Banner()
        main.addWidget(self.hero)
        # Row 2: Dedicated Book Studio Toolbar (only visible when a book is open)
        self.studio_bar = QFrame()
        self.studio_bar.setObjectName("Toolbar")
        self.music_badge = button("♪  Music off", self.music_settings, "Quiet")
        self.music_badge.setToolTip("Configure automatic local background music and audio balancing (Ctrl+M).")
        sbar = QHBoxLayout(self.studio_bar)
        sbar.setContentsMargins(10, 6, 10, 6)
        sbar.setSpacing(6)
        for w in (self.music_button, self.video_button, self.speech_button, self.export_button, self.check_button):
            sbar.addWidget(w)
        sbar.addStretch()
        sbar.addWidget(self.music_badge)
        self.studio_bar.hide()
        main.addWidget(self.studio_bar)
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        blank, inside = paper(30)
        inside.addStretch()
        for item in [label("PDF    →    MP3   +   M4B   +   BALANCED MUSIC", "Tag"),
                     label("Drop your PDF here", "Large"),
                     label("We’ll find the chapters, prepare an editable script, and optionally add auto-balanced local music."),
                     button("Choose a PDF", self.choose, "Primary")]:
            inside.addWidget(item, 0, Qt.AlignCenter)
        inside.addSpacing(14)
        inside.addWidget(label("Selectable text required   ·   100% offline local AI   ·   Original PDF stays untouched"), 0, Qt.AlignCenter)
        self.recent_box = QWidget()
        self.recent_layout = QVBoxLayout(self.recent_box)
        self.recent_layout.setContentsMargins(0, 24, 0, 0)
        self.recent_layout.setSpacing(7)
        inside.addWidget(self.recent_box, 0, Qt.AlignCenter)
        inside.addStretch()
        self.stack.addWidget(blank)
        self.recent = read(DATA / "recent.json", {})
        self.refresh_library()
        editor = QWidget()
        content = QHBoxLayout(editor)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(14)
        left, right = self.plan_card(), self.script_card()
        content.addWidget(left, 4)
        content.addWidget(right, 6)
        self.stack.addWidget(editor)
        self.dock, dock = paper(10)
        self.voice = QComboBox()
        self.voice.setAccessibleName("Narrator")
        self.voice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.voice.setMinimumContentsLength(14)
        self.voice.setMinimumWidth(165)
        self.voice.setMaximumWidth(235)
        self.reload_voices()
        self.voice.currentIndexChanged.connect(self.voice_changed)
        self.preview = button("▶  Preview", self.play, "Quiet")
        self.preview_with_music = QCheckBox("Music")
        self.preview_with_music.setAccessibleName("Preview passage balanced with background music")
        self.preview_with_music.setToolTip("Hear the selected passage automatically balanced with your background music.")
        self.preview_with_music.hide()
        self.retake = button("New take", self.new_take)
        self.previous = button("Prev take", self.old_take)
        self.previous.setToolTip("Revert to the previous recording take for this passage.")
        self.previous.hide()
        self.queue_all = button("Queue all", self.open_queue_dialog, "Quiet")
        self.queue_all.setToolTip("Render every remaining chapter one-by-one (Audio → Video → YouTube), auto-skipping completed chapters.")
        self.create = button("Create audiobook", self.export, "Primary")
        dock.addLayout(line(self.voice, self.preview, self.preview_with_music, self.retake, self.previous,
                            None, self.queue_all, self.create, gap=6))
        main.addWidget(self.dock)
        self.dock.hide()
        self.status = label(f"Private project data   /   {DATA}   ·   Press F1 for shortcuts")
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.stop = button("Stop", self.cancel)
        self.stop.hide()
        self.worker = Worker(self)
        self.worker.progress.connect(self.progress)
        self.worker.completed.connect(self.completed)
        self.worker.ready.connect(self.gpu_ready)
        self.gpu_state = label("", "Mint")
        self.gpu_state.setToolTip("Qwen stays loaded for faster previews. The countdown shows when it will unload.")
        self.release_gpu = button("Release GPU", self.worker.release, "Quiet")
        self.release_gpu.setToolTip("Unload Qwen now. Your recordings stay saved.")
        self.countdown = QTimer(self)
        self.countdown.timeout.connect(self.show_idle_time)
        self.gpu_ready(False)
        main.addWidget(self.bar)
        main.addLayout(line((self.status, 1), self.gpu_state, self.release_gpu, self.stop))
        self._bind_shortcuts()

    def _bind_shortcuts(self):
        for seq, handler in (
            ("Ctrl+O", lambda: self.choose() if self.open_button.isEnabled() else None),
            ("Ctrl+S", lambda: self.commit_edit() if self.apply_text.isEnabled() else None),
            ("Ctrl+F", lambda: (self.search.setFocus(), self.search.selectAll()) if self.book else None),
            ("Ctrl+M", lambda: self.music_settings() if self.book and self.music_button.isEnabled() else None),
            ("Ctrl+Y", lambda: self.video_settings() if self.book and self.video_button.isEnabled() else None),
            ("Ctrl+E", lambda: self.export_settings() if self.book and self.export_button.isEnabled() else None),
            ("Ctrl+P", lambda: self.pronunciations() if self.book and self.terms_button.isEnabled() else None),
            ("Ctrl+H", lambda: self.show_tutorial() if not self.busy else None),
            ("Ctrl+Return", lambda: self.export() if self.book and self.create.isEnabled() and not self.busy else None),
            ("F1", self.show_shortcuts),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(handler)

    def show_shortcuts(self):
        QMessageBox.information(
            self, "Keyboard shortcuts",
            "Ctrl+O   Open a PDF\n"
            "Ctrl+S   Save current passage edit\n"
            "Ctrl+F   Find within current chapter\n"
            "Ctrl+M   Background music & audio balancing\n"
            "Ctrl+Y   YouTube study video studio (MP4 + Thumbnail + Chapters)\n"
            "Ctrl+P   Pronunciations\n"
            "Ctrl+E   Book metadata & export options\n"
            "Ctrl+H   Animated tutorial & live button tour\n"
            "Ctrl+Enter   Create audiobook\n"
            "F1   Show this shortcut list",
        )

    def reload_voices(self):
        previous = self.voice.currentData()
        self.voice.blockSignals(True)
        self.voice.clear()
        for key, title in speaker.voices().items():
            self.voice.addItem(title, key)
        if previous:
            idx = self.voice.findData(previous)
            if idx >= 0:
                self.voice.setCurrentIndex(idx)
        self.voice.blockSignals(False)

    def _recent_entries(self):
        data = read(DATA / "recent.json", {})
        entries = list(data.get("history", []))
        if not entries and data.get("key"):
            entries = [dict(key=data["key"], title=data.get("title", "Untitled book"))]
        valid = []
        seen = set()
        for item in entries:
            key = item.get("key")
            if key and key not in seen and len(key) == 64:
                try:
                    if (project(key) / f"book-v{VERSION}.json").exists():
                        valid.append(item)
                        seen.add(key)
                except StudioError:
                    pass
        return valid[:6]

    def _record_recent(self, key, title, pages):
        history = [e for e in self._recent_entries() if e.get("key") != key]
        history.insert(0, dict(key=key, title=title, pages=pages))
        payload = dict(key=key, title=title, history=history[:8])
        write(DATA / "recent.json", payload)
        self.recent = payload

    def refresh_library(self):
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        entries = self._recent_entries()
        if not entries:
            self.recent_box.hide()
            return
        self.recent_box.show()
        self.recent_layout.addWidget(label("CONTINUE EDITING", "Tag"), 0, Qt.AlignCenter)
        for item in entries:
            pages = f"   ·   {item['pages']:,} pp" if item.get("pages") else ""
            caption = item["title"][:58].replace("&", "&&") + pages
            btn = button(caption, lambda _=False, k=item["key"]: self.loaded(k), "Quiet")
            btn.setMinimumWidth(340)
            self.recent_layout.addWidget(btn, 0, Qt.AlignCenter)

    def show_library(self):
        if self.busy:
            return
        if self.apply_text.isEnabled():
            self.message("Save or reset this passage before returning to the library.", True)
            return
        self.silence()
        self.save()
        self.refresh_library()
        self.stack.setCurrentIndex(0)
        self.dock.hide()
        self.studio_bar.hide()
        for w in (self.library_button, self.music_button, self.video_button, self.export_button,
                  self.speech_button, self.check_button):
            w.hide()
        self.brand_sub.show()
        self.local_tag.show()
        self.hero.describe("LOCAL AUDIOBOOK STUDIO", "Bring a book to life.",
                           "From PDF to chaptered audio with auto-balanced local music.", "", "")
        self.message("Choose a recent book or drop a new PDF onto the window.")

    def plan_card(self):
        card, layout = paper(13)
        layout.setSpacing(7)
        self.presets = {}
        for key in PRESETS:
            b = button(key, lambda _, name=key: self.preset(name))
            b.setCheckable(True)
            self.presets[key] = b
        layout.addLayout(line(label("Reading plan", "Title"), None, *self.presets.values(), gap=5))
        self.help = label("Drive keeps lessons and recaps.")
        self.help.setWordWrap(True)
        layout.addWidget(self.help)
        self.first, self.last = QSpinBox(), QSpinBox()
        for field, name in ((self.first, "First PDF page"), (self.last, "Last PDF page")):
            field.setAccessibleName(name)
            field.setKeyboardTracking(False)
            field.valueChanged.connect(self.pages_changed)
        layout.addLayout(line(label("PDF pages"), self.first, label("to"), self.last, None,
                              button("Reset", self.whole_range)))
        self.more = button("Customize sections", self.toggle_filters, "Quiet")
        self.filters = QDialog(self)
        self.filters.setWindowTitle("Sections to narrate")
        self.filters.setMinimumWidth(415)
        filter_layout = QVBoxLayout(self.filters)
        filter_layout.setContentsMargins(20, 18, 20, 18)
        filter_layout.setSpacing(13)
        filter_layout.addWidget(label("What should I read?", "Title"))
        self.categories = {}
        for name, title in KINDS.items():
            box = QCheckBox(title)
            box.toggled.connect(self.categories_changed)
            self.categories[name] = box
        options = list(self.categories.values())
        for i in range(0, len(options), 2):
            filter_layout.addLayout(line(*[(option, 1) for option in options[i:i+2]]))
        layout.addWidget(self.more)
        filter_layout.addWidget(label("Individual passage choices override these settings."))
        filter_layout.addWidget(button("Done", self.filters.accept, "Primary"))
        self.pick_unpub = button("Remaining", self.pick_unpublished)
        self.pick_unpub.setToolTip("Select only chapters not yet finished for your current mode (Audio / Video / YouTube).")
        layout.addLayout(line(label("Chapters", "Title"), None, button("All", lambda: self.pick(True)),
                              self.pick_unpub, button("Only this", lambda: self.pick(False))))
        self.list = QListWidget()
        self.list.setAccessibleName("Select chapters for export")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemChanged.connect(self.chapter_changed)
        self.list.currentRowChanged.connect(self.refresh_rows)
        layout.addWidget(self.list, 1)
        self.scope = label("")
        layout.addWidget(self.scope)
        return card

    def script_card(self):
        card, layout = paper()
        self.view = QComboBox()
        self.view.setAccessibleName("Passage visibility")
        self.view.addItems(["Narration", "Skipped", "All passages"])
        self.view.currentIndexChanged.connect(self.refresh_rows)
        self.search = QLineEdit()
        self.search.setAccessibleName("Find within chapter")
        self.search.setPlaceholderText("Find in chapter")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_rows)
        layout.addLayout(line(label("Script", "Title"), (self.search, 1), self.view))
        self.rows = QListView()
        self.rows.setAccessibleName("Passages in highlighted chapter")
        self.model = Passages()
        self.rows.setModel(self.model)
        self.rows.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rows.setUniformItemSizes(True)
        self.rows.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rows.selectionModel().currentChanged.connect(self.switch_row)
        layout.addWidget(self.rows, 3)
        self.where = label("", "Tag")
        self.toggle = button("Skip", self.toggle_row)
        self.source = button("Original", self.show_source)
        self.terms_button = button("Pronunciations", self.pronunciations, "Quiet")
        self.terms_button.setToolTip("Select a term in the script or find recurring terms throughout the book.")
        layout.addLayout(line(self.where, None, self.terms_button, self.source, self.toggle))
        self.table_preview = QLabel()
        self.table_preview.setAlignment(Qt.AlignCenter)
        self.table_preview.setMaximumHeight(165)
        self.table_preview.setStyleSheet(
            "QLabel {background:#ffffff; border:1px solid #d5dff2; border-radius:8px; padding:6px;}"
        )
        self.table_preview.hide()
        layout.addWidget(self.table_preview)
        self.edit = QPlainTextEdit()
        self.edit.setAccessibleName("Spoken text for selected passage")
        self.edit.setAcceptDrops(False)
        self.edit.setMinimumHeight(78)
        self.edit.setPlaceholderText("Choose a passage to review the spoken text.")
        self.edit.textChanged.connect(self.edited)
        layout.addWidget(self.edit, 2)
        self.apply_text = button("Save edit", self.commit_edit, "Quiet")
        self.apply_text.setEnabled(False)
        self.undo = button("Reset passage", self.reset_row)
        self.note = label("Links are muted.")
        layout.addLayout(line((self.note, 1), self.undo, self.apply_text))
        return card

    def message(self, text, error=False):
        self.status.setObjectName("Error" if error else "Hint")
        self.status.style().polish(self.status)
        self.status.setText(text)

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a local PDF", str(ROOT), "PDF books (*.pdf)")
        if path:
            self.open_pdf(path)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if (not self.busy and not self.apply_text.isEnabled() and len(urls) == 1 and urls[0].isLocalFile()
                and urls[0].toLocalFile().lower().endswith(".pdf")):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.busy:
            self.open_pdf(event.mimeData().urls()[0].toLocalFile())
            event.acceptProposedAction()

    def open_pdf(self, path):
        if not self.busy:
            self.save()
            self.start(dict(action="scan", pdf=str(Path(path).resolve())))

    def loaded(self, key):
        self.key = key
        self.root = project(key)
        self.book = read_book(self.root)
        self.settings = self.root / f"settings-v{VERSION}.json"
        if not self.settings.exists():
            legacy_settings = self.root / "settings-v4.json"
            if legacy_settings.exists():
                migrated = read(legacy_settings, {})
                if isinstance(migrated, dict):
                    kinds = list(migrated.get("kinds") or [])
                    if "lesson" in kinds and "table_summary" not in kinds:
                        kinds.insert(kinds.index("lesson") + 1, "table_summary")
                        migrated["kinds"] = kinds
                    migrated.setdefault("table_summaries", True)
                    migrated.setdefault("smooth_refs", True)
                    write(self.settings, migrated)
        self.prefs = read(self.settings, defaults(self.book))
        self.glossary = medical.glossary(self.book)
        self.output = self.root / "exports"
        ready = list(self.output.glob("*/Book - *.m4b"))
        if ready:
            self.output = max(ready, key=lambda f: f.stat().st_mtime_ns).parent
        self.files.setEnabled(True)
        self._record_recent(key, self.book["title"], self.book["pages"])
        self.search.clear()
        self.view.setCurrentIndex(0)
        self.stack.setCurrentIndex(1)
        self.dock.show()
        self.studio_bar.show()
        self.brand_sub.hide()
        self.local_tag.hide()
        self.library_button.show()
        self.music_button.show()
        self.video_button.show()
        self.export_button.show()
        self.speech_button.show()
        self.update_check_button()
        self.update_music_ui()
        self.update_video_ui()
        self.list.blockSignals(True)
        self.list.clear()
        chosen = set(self.prefs["chapters"])
        for i, c in enumerate(self.book["chapters"]):
            item = QListWidgetItem(c["title"])
            item.setCheckState(Qt.Checked if i in chosen else Qt.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.refresh_chapter_badges()
        for field, k in ((self.first, "first"), (self.last, "last")):
            field.blockSignals(True)
            field.setRange(1, self.book["pages"])
            field.setValue(self.prefs[k])
            field.blockSignals(False)
        self.voice.setCurrentIndex(max(0, self.voice.findData(self.prefs.get("voice", ""))))
        self.update_medical()
        self.sync_filters()
        first = self.prefs.get("focus", next((i for i, _, _ in selection(self.book, self.prefs)), 0))
        self.list.setCurrentRow(first)
        self.refresh()
        missing = self.book["missing"]
        warnings = []
        if missing:
            warnings.append(f"{len(missing)} pages without body text, including blanks. No OCR.")
            self.status.setToolTip("Pages without text: " + ", ".join(map(str, missing)))
        else:
            self.status.setToolTip("")
        if self.book["metrics"].get("unconfirmed"):
            warnings.append("Some section headings need review.")
        self.message(" ".join(warnings) or "Ready. Check the script or start your audiobook.")

    def save(self):
        if self.book:
            self.save_timer.stop()
            self.prefs["voice"] = self.voice.currentData()
            self.prefs["focus"] = self.list.currentRow()
            try:
                write(self.settings, self.prefs)
            except OSError:
                self.message("Settings could not be saved. Check space and write access.", True)

    def sync_filters(self):
        active = set(self.prefs["kinds"])
        for k, check in self.categories.items():
            check.blockSignals(True)
            check.setChecked(k in active)
            check.blockSignals(False)
        for name, btn in self.presets.items():
            btn.setChecked(active == set(PRESETS[name]))
        self.presets["Recaps"].setEnabled(any(label in ("chapter review", "chapter summary", "summary")
                                                  for _, _, label in self.book["boundaries"]))
        if active == set(PRESETS["Drive"]):
            tip = ("Lessons, AI table overviews, and recaps. Raw table cells, glossaries, activities and quizzes stay silent."
                   if self.book["structured"] else "Keeps body text, AI table overviews, and recaps. Check the script for unmarked sections.")
        elif active == set(PRESETS["Recaps"]):
            tip = "Only the author’s chapter summaries."
        elif active == set(PRESETS["Study"]):
            tip = "All study sections & AI table overviews (raw table cells & web links stay silent)."
        else:
            tip = "Custom selection. Addresses stay silent in every mode."
        self.help.setText(tip)

    def preset(self, name):
        self.prefs["kinds"] = list(PRESETS[name])
        self.sync_filters()
        self.refresh()

    def toggle_filters(self):
        self.filters.open()

    def update_music_ui(self):
        if not self.book or self.prefs is None:
            return
        cfg = music.defaults(self.prefs)
        if cfg["enabled"]:
            spec = music.resolve_spec(self.book, self.prefs)
            short_mood = "Auto" if cfg["mood"] == "auto" else spec["mood_title"]
            self.music_button.setText(f"Music  ·  {short_mood}")
            self.music_badge.setText(f"♪  {spec['mood_title']} · {cfg['balance']}")
            self.preview_with_music.show()
        else:
            self.music_button.setText("Music")
            self.music_badge.setText("♪  Music off")
            self.preview_with_music.hide()
            self.preview_with_music.setChecked(False)

    def music_settings(self):
        if not self.book:
            return
        from music_ui import MusicDialog
        self.silence()
        dialog = MusicDialog(self)
        self.music_dialog = dialog
        accepted = dialog.exec() == QDialog.Accepted
        self.music_dialog = None
        if accepted and dialog.changes is not None:
            self.prefs.update(dialog.changes)
            self.save()
            self.update_music_ui()
            cfg = music.defaults(self.prefs)
            if cfg["enabled"]:
                spec = music.resolve_spec(self.book, self.prefs)
                self.preview_with_music.setChecked(True)
                self.message(
                    f"Background music enabled ({spec['mood_title']} · {cfg['balance']}). "
                    "Existing narrator recordings will be reused on export."
                )
            else:
                self.message("Background music turned off for this book.")
        dialog.deleteLater()

    def update_video_ui(self):
        if not self.book or self.prefs is None:
            return
        vcfg = video.defaults(self.prefs)
        pcfg = youtube_publish.defaults(self.prefs)
        if vcfg["enabled"] and pcfg.get("auto_publish"):
            self.video_button.setText("YouTube · Pub")
            self.create.setText("Create + publish to YouTube")
        elif vcfg["enabled"]:
            self.video_button.setText("YouTube  ·  Auto")
            self.create.setText("Create audiobook + video")
        else:
            self.video_button.setText("YouTube")
            self.create.setText("Create audiobook")

    def latest_edition(self):
        if self.output and (self.output / "index.json").is_file():
            return self.output.name
        if not self.book:
            return None
        exp_dir = self.root / "exports"
        if not exp_dir.is_dir():
            return None
        candidates = [d for d in exp_dir.iterdir() if d.is_dir() and (d / "index.json").is_file()]
        if not candidates:
            return None
        candidates.sort(key=lambda d: (d / "index.json").stat().st_mtime_ns, reverse=True)
        return candidates[0].name

    def video_settings(self):
        if not self.book:
            return
        from video_ui import VideoDialog
        self.silence()
        dialog = VideoDialog(self)
        self.video_dialog = dialog
        accepted = dialog.exec() == QDialog.Accepted
        self.video_dialog = None
        if accepted and dialog.changes is not None:
            self.prefs.update(dialog.changes)
            self.save()
            self.update_video_ui()
            self.refresh_chapter_badges()
            if video.defaults(self.prefs)["enabled"]:
                self.message("Auto YouTube video enabled: clicking Create audiobook + video will build MP4, thumbnail, and chapter timestamps automatically.")
            else:
                self.message("YouTube video settings saved.")
        dialog.deleteLater()

    def start_youtube_video(self, edition, preview_seconds=None, dialog=None):
        if not edition:
            self.message("Create an audiobook export first.", True)
            return
        self.save()
        self.video_dialog = dialog
        job = dict(action="youtube_video", key=self.key, prefs=self.prefs, edition=edition)
        if preview_seconds:
            job["preview_seconds"] = int(preview_seconds)
        self.start(job)

    def start_youtube_prepare(self, edition, dialog=None, regenerate_thumbnails=True):
        if not edition:
            self.message("Create a YouTube video first.", True)
            return
        self.save()
        self.video_dialog = dialog
        self.start(dict(
            action="youtube_prepare", key=self.key, prefs=self.prefs,
            edition=edition, regenerate_thumbnails=regenerate_thumbnails,
        ))

    def start_youtube_publish(self, edition, package=None, publish_cfg=None, dialog=None):
        if not edition:
            self.message("Create a YouTube video first.", True)
            return
        self.save()
        self.video_dialog = dialog
        job = dict(action="youtube_publish", key=self.key, prefs=self.prefs, edition=edition)
        if package is not None:
            job["package"] = package
        if publish_cfg is not None:
            job["publish_cfg"] = publish_cfg
        self.start(job)

    def export_settings(self):
        if not self.book:
            return
        from export_ui import ExportOptionsDialog
        dialog = ExportOptionsDialog(self)
        if dialog.exec() == QDialog.Accepted and dialog.changes is not None:
            self.prefs.update(dialog.changes)
            self.save()
            self.message("Book metadata and export options saved. Choose Create audiobook to apply.")
        dialog.deleteLater()

    def setup_local_ai(self):
        from setup_ui import SetupDialog
        dialog = SetupDialog(self)
        dialog.exec()
        if dialog.updated_runtime:
            self.worker.release()
            self.reload_voices()
            if self.book:
                self.update_medical()
                self.update_check_button()
                self.update_music_ui()
            self.message("Local AI configuration refreshed.")
        dialog.deleteLater()

    def show_tutorial(self, start_step=0):
        if self.busy:
            return
        from tutorial_ui import SpotlightOverlay, TutorialDialog
        dlg = TutorialDialog(self, start_step=start_step)
        dlg.exec()
        want_spotlight = dlg.launch_spotlight
        dlg.deleteLater()
        if want_spotlight:
            self.start_spotlight_tour()

    def start_spotlight_tour(self):
        from tutorial_ui import SpotlightOverlay
        overlay = SpotlightOverlay(self)
        overlay.show()
        overlay.raise_()
        overlay.setFocus()
        self._spotlight = overlay

    def maybe_show_tutorial(self):
        from tutorial_ui import should_auto_show
        if should_auto_show() and not self.busy and self.isVisible():
            self.show_tutorial()

    def speech_settings(self):
        chapter = self.book["chapters"][self.list.currentRow()]
        dialog = SpeechOptions(self, chapter, self.current, self.prefs, self.book["structured"])
        if dialog.exec() == QDialog.Accepted:
            if (not dialog.changes.get("keep_gpu", True) or
                    dialog.changes.get("gpu_graphs", True) != self.prefs.get("gpu_graphs", True)):
                self.worker.release()
            self.prefs.update(dialog.changes)
            self.update_medical()
            self.save()
            self.message("Speech settings saved. Preview a passage or export to hear the changes.")
        dialog.deleteLater()

    def pronunciations(self, _=False, *, term="", ids=(), samples=None):
        from findings import load_review
        from pronunciation_ui import PronunciationDialog
        self.silence()
        if not term:
            selected = self.edit.textCursor().selectedText().strip()
            term = selected if len(selected) <= 64 and "\u2029" not in selected else ""
            ids = (self.current["id"],) if self.current else ()
        if samples is None:
            report = check_audio.report_path(self.output) if self.output else None
            samples = load_review(self.output, report)[0] if report else ()
        self.pron_dialog = dialog = PronunciationDialog(self, samples, term, ids)
        accepted = dialog.exec() == QDialog.Accepted
        self.pron_dialog = None
        message = ""
        if accepted and dialog.changes is not None:
            self.save_timer.stop()
            updated = {**self.prefs, **dialog.changes, "voice": self.voice.currentData(),
                       "focus": self.list.currentRow()}
            try:
                write(self.settings, updated)
            except (OSError, StudioError):
                message = "Could not save the pronunciation. Check the data drive."
                self.message(message, True)
            else:
                self.prefs = updated
                self.update_medical()
                message = dialog.confirmation + " Choose Create audiobook to update affected recordings."
                self.message(message)
        dialog.deleteLater()
        return message

    def update_check_button(self):
        if not self.output:
            return
        report = self.has_report()
        self.check_button.setVisible(bool(report or check_audio.runtime()))
        self.check_button.setText("Report" if report else "Check")
        self.check_button.setToolTip("Review your latest MP3 export. Check a sample or every recording.")
        self.check_button.setEnabled(not self.busy and not self.apply_text.isEnabled()
                                     and (self.output / "index.json").exists())

    def has_report(self):
        return check_audio.report_path(self.output) is not None

    def check_export(self):
        self.silence()
        if self.has_report():
            self.show_check()
        else:
            from review import CheckScope
            dialog = CheckScope(self)
            if dialog.exec() == QDialog.Accepted:
                self.start_check(dialog.full)
            dialog.deleteLater()

    def start_check(self, full):
        self.start(dict(action="verify", key=self.key, edition=self.output.name, full=full))

    def show_check(self):
        from review import AudioReview
        dialog = AudioReview(self, self.output)
        accepted = dialog.exec() == QDialog.Accepted
        if dialog.run_full:
            self.start_check(True)
        elif accepted and dialog.item is not None:
            item = dialog.item
            self.search.clear()
            self.view.setCurrentIndex(2)
            self.list.setCurrentRow(item["chapter"])
            ids = set(item["ids"])
            candidates = [n for n, row in enumerate(self.model.items) if row["id"] in ids]
            phrase = next((d["expected"] for d in item["changes"] if d["expected"]), "")
            index = next((n for n in candidates
                          if phrase and phrase in wording(self.model.items[n], self.prefs).casefold()),
                         candidates[0] if candidates else None)
            if index is not None:
                self.rows.setCurrentIndex(self.model.index(index))
                self.rows.scrollTo(self.rows.currentIndex(), QAbstractItemView.PositionAtCenter)
                if phrase:
                    cursor = self.edit.document().find(phrase, 0, QTextDocument.FindWholeWords)
                    if not cursor.isNull():
                        self.edit.setTextCursor(cursor)
                        self.edit.setFocus()
                        self.edit.centerCursor()
            else:
                self.message("That passage is outside this page range. Reset the range to view it.")
        dialog.deleteLater()

    def categories_changed(self):
        self.prefs["kinds"] = [k for k, b in self.categories.items() if b.isChecked()]
        self.sync_filters()
        self.refresh()

    def whole_range(self):
        self.first.setValue(1)
        self.last.setValue(self.book["pages"])

    def pages_changed(self):
        if self.first.value() > self.last.value():
            if self.sender() is self.first:
                self.last.setValue(self.first.value())
            else:
                self.first.setValue(self.last.value())
        self.prefs.update(first=self.first.value(), last=self.last.value())
        self.refresh()
        self.focus_selected()

    def focus_selected(self):
        selected = [i for i, _, _ in selection(self.book, self.prefs)]
        if self.list.currentRow() not in selected and selected:
            self.list.setCurrentRow(selected[0])

    def refresh_chapter_badges(self):
        """Show live completion badges (✓ YT, ✓ Video, ✓ Audio) and show/hide the Remaining button."""
        if not self.book or not self.root:
            return
        statuses = queue_engine.scan_chapter_status(self.root, self.book)
        goal = queue_engine.target_stage(self.prefs or {}, yt_connected=bool(youtube_auth.connected_channel()))
        self.list.blockSignals(True)
        done_count = 0
        for i, c in enumerate(self.book["chapters"]):
            if i >= self.list.count():
                break
            item = self.list.item(i)
            st = statuses.get(i) or {}
            base_tip = f"{c['title']}   ·   starts on PDF page {c['rows'][0]['page']}"
            stage = st.get("stage", "none")
            badge = st.get("badge", "")
            if queue_engine.is_stage_complete(stage, goal):
                done_count += 1
            if stage == "youtube" and st.get("published"):
                entry = st["published"]
                item.setText(f"{badge}  ·  {c['title']}")
                item.setForeground(QColor("#087461"))
                item.setToolTip(f"{base_tip}\nPublished on YouTube ({entry.get('privacy', 'public')}): {entry.get('watch_url', '')}")
            elif stage == "video":
                qa = f" (QA {st['qa_overall']})" if st.get("qa_overall") else ""
                item.setText(f"{badge}  ·  {c['title']}")
                item.setForeground(QColor("#4f46e5"))
                item.setToolTip(f"{base_tip}\n1080p video rendered locally{qa}: {st.get('video_path', '')}")
            elif stage == "audio":
                item.setText(f"{badge}  ·  {c['title']}")
                item.setForeground(QColor("#2563eb"))
                item.setToolTip(f"{base_tip}\nAudiobook rendered locally: {st.get('audio_path', '')}")
            else:
                item.setText(c["title"])
                item.setForeground(QColor("#314561"))
                item.setToolTip(base_tip)
        self.list.blockSignals(False)
        self.pick_unpub.setVisible(done_count > 0)

    def pick_unpublished(self):
        if not self.book or not self.root:
            return
        statuses = queue_engine.scan_chapter_status(self.root, self.book)
        goal = queue_engine.target_stage(self.prefs or {}, yt_connected=bool(youtube_auth.connected_channel()))
        self.list.blockSignals(True)
        for i, c in enumerate(self.book["chapters"]):
            if i >= self.list.count():
                break
            st = statuses.get(i) or {}
            done = queue_engine.is_stage_complete(st.get("stage", "none"), goal)
            is_matter = c["title"].casefold() in {"front matter", "back matter"}
            self.list.item(i).setCheckState(Qt.Unchecked if (done or is_matter) else Qt.Checked)
        self.list.blockSignals(False)
        self.chapter_changed()

    def pick(self, all_chapters):
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.Checked if all_chapters or i == self.list.currentRow() else Qt.Unchecked)
        self.list.blockSignals(False)
        self.chapter_changed()

    def chapter_changed(self):
        self.prefs["chapters"] = [i for i in range(self.list.count())
                                  if self.list.item(i).checkState() == Qt.Checked]
        self.refresh()

    def refresh(self):
        groups = list(selection(self.book, self.prefs))
        edits = self.prefs["edits"]
        words = sum(len(edits[r["id"]].split()) if r["id"] in edits else r["words"]
                    for _, _, rows in groups for r in rows)
        mins = round(words / 150)
        estimate = f"{mins//60} hr {mins%60:02} min" if mins >= 60 else (f"{mins} min" if mins else ("< 1 min" if words else "0 min"))
        metrics = self.book["metrics"]
        known = self.book["structured"]
        unit = "track" if len(groups) == 1 else "tracks"
        meta = f"{self.book['pages']:,} pages    /    {len(groups)} {unit} selected    /    {words:,} words"
        self.hero.describe("TEXTBOOK DETECTED" if known else "DIGITAL PDF", self.book["title"],
                           meta, estimate, "at 150 words per minute")
        self.scope.setText(f"{metrics.get('panels',0)} web panels found   ·   {len(self.prefs['overrides'])} manual choices")
        self.create.setEnabled(bool(words and self.voice.currentData()))
        self.queue_all.setEnabled(bool(self.book and self.voice.currentData() and not self.busy))
        if words:
            self.update_video_ui()
        else:
            self.create.setText("Nothing selected")
        self.refresh_rows()
        self.save_timer.start(250)

    def refresh_rows(self, *_):
        index = self.list.currentRow()
        if self.book is None or index < 0 or index >= len(self.book["chapters"]):
            return
        chapter = self.book["chapters"][index]
        old = self.current["id"] if self.current else None
        mode, search = self.view.currentIndex(), self.search.text().lower()
        items = []
        selected = 0
        for row in chapter["rows"]:
            if not self.prefs["first"] <= row["page"] <= self.prefs["last"]:
                continue
            spoken = wording(row, self.prefs)
            enabled = includes(row, self.prefs) and bool(spoken)
            if mode < 2 and enabled != (mode == 0):
                continue
            if search and search not in (row["raw"] + " " + spoken).lower():
                continue
            if row["id"] == old:
                selected = len(items)
            items.append(row)
        self.model.replace(items, self.prefs)
        if items and mode == 0 and not search and (old is None or items[selected]["id"] != old):
            # Offer a complete paragraph instead of a chapter number or an isolated bullet.
            selected = next((i for i,r in enumerate(items[:28]) if r["words"] >= 22
                             and r["kind"] in ("lesson", "recap") and not r["text"].startswith("•")), 0)
        if items:
            self.rows.setCurrentIndex(self.model.index(selected))
        else:
            self.switch_row(QModelIndex())

    def switch_row(self, index):
        self.current = self.model.items[index.row()] if index.isValid() else None
        row = self.current
        for w in (self.toggle, self.source, self.undo, self.edit):
            w.setEnabled(bool(row))
        if row:
            chosen = includes(row, self.prefs)
            text = wording(row, self.prefs)
            kind_lbl = KINDS.get(row["kind"], row["kind"]).upper()
            if row["kind"] == "table_summary":
                tag_lbl = row.get("table_label") or "TABLE"
                ai_tag = "  ·  AI" if row.get("ai_summary") else ""
                self.where.setText(f"PAGE {row['page']}    /    {tag_lbl.upper()} OVERVIEW{ai_tag}")
                self._show_table_preview(row)
            else:
                self.where.setText(f"PAGE {row['page']}    /    {kind_lbl}")
                self.table_preview.hide()
            self.toggle.setText("Skip" if chosen else "Restore")
            self.toggle.setEnabled(bool(text))
            self.edit.setPlainText(text)
        else:
            self.table_preview.hide()
            self.edit.clear()
            self.where.setText("NO MATCHING PASSAGES")
        self.edited()

    def _show_table_preview(self, row):
        """Render a crisp lightweight preview thumbnail of the cropped PDF table right inside Script inspector."""
        try:
            src_pdf = read(self.root / "source.json", {}).get("pdf", "")
            box = row.get("box")
            if not (src_pdf and Path(src_pdf).is_file() and box and len(box) == 4):
                self.table_preview.hide()
                return
            import pymupdf as fitz
            from PySide6.QtGui import QImage, QPixmap
            with fitz.open(src_pdf) as doc:
                pno = max(0, min(doc.page_count - 1, int(row["page"]) - 1))
                pix = doc[pno].get_pixmap(clip=fitz.Rect(box), matrix=fitz.Matrix(1.6, 1.6), alpha=False)
                qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
            pm = QPixmap.fromImage(qimg).scaled(520, 150, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.table_preview.setPixmap(pm)
            self.table_preview.show()
        except Exception:
            self.table_preview.hide()

    def edited(self):
        row = self.current
        changed = bool(row and self.edit.toPlainText() != wording(row, self.prefs))
        self.apply_text.setEnabled(changed)
        self.open_button.setEnabled(not changed and not self.busy)
        self.library_button.setEnabled(not changed and not self.busy)
        self.music_button.setEnabled(not changed and not self.busy)
        self.export_button.setEnabled(not changed and not self.busy)
        self.setup_button.setEnabled(not changed and not self.busy)
        self.speech_button.setEnabled(not changed and not self.busy)
        self.queue_all.setEnabled(bool(self.book and self.voice.currentData() and not changed and not self.busy))
        self.terms_button.setEnabled(not changed)
        self.update_check_button()
        for widget in (self.rows, self.view, self.search, self.list.parentWidget(), self.voice):
            widget.setEnabled(not changed)
        self.toggle.setEnabled(bool(row and wording(row, self.prefs) and not changed))
        can_play = bool(row and wording(row, self.prefs) and self.voice.currentData() and not changed)
        rev = self.prefs["takes"].get(row["id"], 0) if row else 0
        self.preview.setEnabled(can_play)
        self.preview_with_music.setEnabled(can_play)
        self.retake.setEnabled(can_play)
        self.previous.setEnabled(can_play and rev > 0)
        self.previous.setVisible(rev > 0)
        if changed:
            note = "Save before switching passages."
        elif not row:
            note = "Try a different chapter or filter."
        elif self.list.currentRow() not in self.prefs["chapters"]:
            note = "Chapter excluded from export."
        elif not includes(row, self.prefs) or not wording(row, self.prefs):
            note = "Excluded from export."
        else:
            note = f"Take {rev + 1}   ·   Addresses muted"
        self.note.setText(note)

    def commit_edit(self):
        try:
            text = speech(self.edit.toPlainText())
        except StudioError as exc:
            self.message(str(exc), True)
            return
        self.prefs["edits"][self.current["id"]] = text
        self.refresh()
        self.message("Edit saved. Only changed recordings need to be made again.")

    def show_source(self):
        row = self.current
        box = QMessageBox(self)
        if row and row.get("kind") == "table_summary":
            ch = self.book["chapters"][self.list.currentRow()]
            tab = next((t for t in (ch.get("tables") or []) if t.get("table_id") == row.get("table_id")), None)
            if tab:
                import tables as _tables
                box.setWindowTitle(f"{tab['label']} — {tab['title']}   ·   Pages {', '.join(map(str, tab['pages']))}")
                box.setTextFormat(Qt.PlainText)
                box.setText(_tables.table_matrix_preview(tab, max_rows=30))
                box.exec()
                return
        box.setWindowTitle(f"Original text   ·   Page {row['page']}")
        box.setTextFormat(Qt.PlainText)
        box.setText(row["raw"])
        box.exec()

    def toggle_row(self):
        row = self.current
        key = row["id"]
        desired = not includes(row, self.prefs)
        if desired == (row["kind"] in self.prefs["kinds"]):
            self.prefs["overrides"].pop(key, None)
        else:
            self.prefs["overrides"][key] = desired
        self.refresh()

    def reset_row(self):
        for record in ("overrides", "edits", "takes"):
            self.prefs[record].pop(self.current["id"], None)
        self.refresh()

    def update_medical(self):
        # Keep the exact voice-specific prompts in the export plan for offline rechecks.
        profile = medical.profile(self.glossary, self.voice.currentData())
        self.prefs["medical_profile"] = profile
        self.terms_button.setText("Pronunciations  ·  Auto" if medical.active(self.prefs) else "Pronunciations")

    def voice_changed(self):
        self.silence()
        if not (self.voice.currentData() or "").startswith("qwen:"):
            self.worker.release()
        if self.book:
            self.update_medical()
            self.refresh()

    def silence(self):
        if self.player.isActive() or self.preview.text() == "Stop audio":
            winsound.PlaySound(None, 0)
            self.player.stop()
            self.preview.setText("▶   Preview")
            if self.status.text().startswith("Playing this passage"):
                self.message(f"Preview saved  ·  {self.result['performance']}")
            if self.pron_dialog:
                self.pron_dialog.stop.hide()
                self.pron_dialog.status.setText("Preview stopped. Try another spelling or apply it to the book.")

    def play(self):
        if self.player.isActive():
            self.silence()
        elif self.current:
            self.render(self.current["id"], mix_music=self.preview_with_music.isVisible() and self.preview_with_music.isChecked())

    def new_take(self):
        key = self.current["id"]
        takes = self.prefs["takes"]
        takes[key] = takes.get(key, 0) + 1
        self.edited()
        self.render(key)

    def old_take(self):
        key = self.current["id"]
        self.prefs["takes"][key] = max(0, self.prefs["takes"].get(key, 0) - 1)
        self.edited()
        self.render(key)

    def open_queue_dialog(self):
        if not self.book or self.busy:
            return
        if self.apply_text.isEnabled():
            self.message("Save the current edit before starting the chapter queue.", True)
            return
        self.save()
        self.refresh_chapter_badges()
        dlg = QueueDialog(self)
        accepted = dlg.exec() == QDialog.Accepted
        plan = dlg.plan
        keep_on_quota = dlg.quota_keep_chk.isChecked()
        dlg.deleteLater()
        if accepted and plan and plan["items"]:
            self.start_chapter_queue(plan, keep_rendering_on_quota=keep_on_quota)

    def start_chapter_queue(self, plan, keep_rendering_on_quota=True):
        """Run a planned sequence of chapters strictly one-by-one, auto-skipping completed chapters."""
        if not plan or not plan.get("items") or self.busy:
            if plan and plan.get("skipped_count"):
                self.message(f"All {plan['skipped_count']} chapter(s) are already complete — nothing new to render.")
            return
        self.save()
        self._queue = list(plan["items"])
        self._queue_current = None
        self._queue_goal = plan["goal"]
        self._queue_total = len(plan["items"])
        self._queue_done = []
        self._queue_skipped = list(plan.get("skipped") or [])
        self._queue_failed = []
        self._queue_quota_paused = False
        self._queue_quota_paused_day = ""
        self._queue_keep_rendering_on_quota = bool(keep_rendering_on_quota)
        self._queue_saved_chapters = list(self.prefs.get("chapters", []))
        self._advance_queue()

    def _queue_prefix(self):
        if not self._queue_current:
            return ""
        pos = self._queue_total - len(self._queue)
        title = self._queue_current["title"]
        short = title if len(title) <= 36 else (title[:35].rstrip() + "…")
        return f"Queue {pos}/{self._queue_total}  ·  {short}  —  "

    def _pacific_day(self):
        from datetime import datetime, timedelta, timezone
        try:
            from zoneinfo import ZoneInfo
            return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")
        except Exception:
            return datetime.now(timezone(timedelta(hours=-8))).strftime("%Y-%m-%d")

    def _is_quota_paused(self):
        if not self._queue_quota_paused:
            return False
        today_pt = self._pacific_day()
        if self._queue_quota_paused_day and today_pt != self._queue_quota_paused_day:
            self._queue_quota_paused = False
            self._queue_quota_paused_day = ""
            diagnostics.info(f"YouTube daily quota reset for Pacific day {today_pt} — resuming auto-publish.")
            return False
        return True

    def _advance_queue(self):
        if not self._queue:
            self._finish_queue(stopped=False)
            return
        item = self._queue.pop(0)
        self._queue_current = item
        ch_idx = item["chapter_index"]
        diagnostics.info(f"Queue advancing to ch[{ch_idx}] {item['title']} (action={item['start_action']}, remaining={len(self._queue)})")
        if 0 <= ch_idx < self.list.count():
            self.list.setCurrentRow(ch_idx)
        ch_prefs = dict(self.prefs, chapters=[ch_idx])
        action = item["start_action"]
        if action == "youtube_publish":
            if self._is_quota_paused():
                self._queue_done.append(f"{item['title']} (video saved; YouTube quota paused)")
                self._advance_queue()
                return
            self.start(dict(
                action="youtube_publish", key=self.key, prefs=ch_prefs,
                edition=item["resume_edition"], allow_duplicate=False,
            ))
        elif action == "youtube_video":
            self.start(dict(
                action="youtube_video", key=self.key, prefs=ch_prefs,
                edition=item["resume_edition"],
            ))
        else:
            self.start(dict(
                action="render", key=self.key, prefs=ch_prefs,
                voice=self.voice.currentData(), only=None,
            ))

    def _finish_queue(self, stopped=False):
        done_n = len(self._queue_done)
        skip_n = len(self._queue_skipped)
        fail_n = len(self._queue_failed)
        total_n = self._queue_total
        quota_hit = self._queue_quota_paused
        saved_ch = self._queue_saved_chapters

        self._queue = []
        self._queue_current = None
        self._queue_total = 0
        self._queue_saved_chapters = None
        if saved_ch is not None and self.prefs is not None:
            self.prefs["chapters"] = saved_ch
        self.refresh_chapter_badges()

        bits = [f"{done_n} of {total_n} finished" if stopped or fail_n else f"{done_n} chapter(s) finished"]
        if skip_n:
            bits.append(f"{skip_n} already done (skipped)")
        if quota_hit:
            bits.append("YouTube daily upload limit reached (local MP4s saved)")
        if fail_n:
            first_fail = self._queue_failed[0][0]
            bits.append(f"{fail_n} needed review ({first_fail})")
        head = "Queue stopped" if stopped else "Chapter queue complete"
        tail = " Completed chapters are saved — click Queue all anytime to resume." if (stopped or quota_hit or fail_n) else ""
        summary = f"{head}: {' · '.join(bits)}.{tail}"
        diagnostics.info(f"Queue finished: {summary}")
        self.message(summary, error=bool(fail_n and not stopped and not done_n))

    def export(self):
        if self.apply_text.isEnabled():
            self.message("Save the current edit before exporting.", True)
            return
        # When Video / YouTube mode is ON with multiple chapters selected, run one-by-one with smart auto-skip!
        selected = [i for i, _, _ in selection(self.book, self.prefs)]
        if video.defaults(self.prefs)["enabled"] and len(selected) > 1:
            yt_ok = bool(youtube_auth.connected_channel())
            plan = queue_engine.build_chapter_queue(
                self.root, self.book, self.prefs, yt_connected=yt_ok,
                chapter_indices=selected, skip_completed=True,
            )
            if not plan["items"]:
                self.message(f"All {plan['skipped_count']} selected chapter(s) are already complete! Use Queue all to re-render.")
                return
            self.start_chapter_queue(plan, keep_rendering_on_quota=True)
            return
        self.render(None)

    def render(self, only, mix_music=False):
        self.save()
        job = dict(action="render", key=self.key, prefs=self.prefs, voice=self.voice.currentData(), only=only)
        if mix_music:
            job["mix_music"] = True
        self.start(job)

    def reveal(self):
        folder = safe(self.output if self.output.exists() else self.root)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def start(self, job):
        if self.busy:
            return
        self.silence()
        try:
            safe(DATA / "stop").unlink(missing_ok=True)
            key = speaker.session_key(job)
            if key is None:
                write(DATA / "request.json", job)
            if job["action"] == "verify":
                setup = check_audio.runtime()
                if not setup:
                    raise StudioError("The local Whisper worker is no longer available.")
                program = setup[0]
            elif job["action"] in {"music_bed", "youtube_video", "youtube_prepare", "youtube_publish"}:
                program = speaker.executable("")
            else:
                program = speaker.executable(job.get("voice", ""))
        except (OSError, StudioError) as exc:
            self.message(str(exc), True)
            return
        self.busy = job
        self.awake.acquire()
        diagnostics.info(f"Starting job action={job.get('action')} only={job.get('only') is not None}")
        self.result = self.failure = None
        self.stopping = False
        for btn in (self.open_button, self.library_button, self.music_button, self.video_button,
                    self.export_button, self.setup_button, self.speech_button, self.check_button):
            btn.setEnabled(False)
        self.stack.setEnabled(False)
        self.dock.setEnabled(False)
        self.bar.show()
        self.bar.setRange(0, 0)
        self.stop.setEnabled(True)
        self.stop.show()
        self.message(self._queue_prefix() + {"scan": "Opening PDF…", "verify": "Preparing the audio check…",
                      "music_bed": "Preparing local background music…",
                      "youtube_video": "Building YouTube study video…",
                      "youtube_prepare": "AI Copywriter & Vision Thumbnail Lab working…",
                      "youtube_publish": "Publishing video to your YouTube channel…",
                      "render": "Preparing the narrator…"}[job["action"]])
        self.worker.start(program, job, key)

    def progress(self, done, total, text):
        self.message(self._queue_prefix() + text)
        if self.pron_dialog:
            self.pron_dialog.status.setText(text)
        if self.music_dialog:
            self.music_dialog.status.setText(text)
        if self.video_dialog:
            self.video_dialog.set_progress_text(text)
        self.bar.setRange(0, total)
        self.bar.setValue(done)

    def gpu_ready(self, ready):
        self.gpu_state.setVisible(ready)
        self.release_gpu.setVisible(ready)
        if ready:
            self.show_idle_time()
            self.countdown.start(1000)
        else:
            self.countdown.stop()

    def show_idle_time(self):
        seconds = max(0, self.worker.idle.remainingTime() + 999) // 1000
        self.gpu_state.setText(f"GPU ready  ·  {seconds // 60}:{seconds % 60:02}")

    def cancel(self):
        self.stopping = True
        self.stop.setEnabled(False)
        self.worker.cancel()
        self.message("Stopping after the current operation…")

    def completed(self, result, error):
        self.awake.release()
        if error:
            diagnostics.error(f"Job failed: {error}")
        self.result, self.failure = result, error
        job, self.busy = self.busy, None
        self.stack.setEnabled(True)
        self.dock.setEnabled(True)
        for btn in (self.open_button, self.library_button, self.music_button, self.video_button,
                    self.export_button, self.setup_button, self.speech_button):
            btn.setEnabled(True)
        self.update_check_button()
        self.bar.hide()
        self.stop.hide()
        auto_video_edition = None
        auto_publish_edition = None
        queue_active = self._queue_current is not None
        if queue_active:
            cur_item = self._queue_current
            ch_prefs = dict(self.prefs, chapters=[cur_item["chapter_index"]])
            if self.stopping and not self.result:
                self._finish_queue(stopped=True)
                return
            if not self.result:
                err_txt = self.failure or "Worker closed unexpectedly."
                if job["action"] == "youtube_publish" and queue_engine.is_youtube_quota_error(err_txt):
                    self._queue_quota_paused = True
                    self._queue_quota_paused_day = self._pacific_day()
                    diagnostics.info(f"YouTube daily quota reached on PT day {self._queue_quota_paused_day} — continuing local MP4 renders.")
                    if self._queue_keep_rendering_on_quota:
                        self._queue_done.append(f"{cur_item['title']} (MP4 saved; YouTube quota reached)")
                        self.refresh_chapter_badges()
                        self._advance_queue()
                        return
                    self._finish_queue(stopped=True)
                    return
                self._queue_failed.append((cur_item["title"], err_txt))
                self.refresh_chapter_badges()
                self._advance_queue()
                return
            if job["action"] == "render":
                self.output = Path(self.result["path"]).parent
                self.files.setEnabled(True)
                self.refresh_chapter_badges()
                if self._queue_goal in ("video", "youtube"):
                    self.start(dict(action="youtube_video", key=self.key, prefs=ch_prefs, edition=self.output.name))
                else:
                    self._queue_done.append(cur_item["title"])
                    self._advance_queue()
                return
            if job["action"] == "youtube_video":
                self.output = Path(self.result["folder"])
                self.files.setEnabled(True)
                self.refresh_chapter_badges()
                qa_ov = self.result.get("qa_overall", "")
                if (self._queue_goal == "youtube"
                        and not self._is_quota_paused()
                        and youtube_auth.connected_channel()
                        and qa_ov != "FAIL"):
                    self.start(dict(action="youtube_publish", key=self.key, prefs=ch_prefs,
                                    edition=self.output.name, allow_duplicate=False))
                else:
                    if qa_ov == "FAIL":
                        self._queue_failed.append((cur_item["title"], "Video QA failed; held back from upload."))
                    else:
                        self._queue_done.append(cur_item["title"])
                    self._advance_queue()
                return
            if job["action"] == "youtube_publish":
                self.refresh_chapter_badges()
                self._queue_done.append(cur_item["title"])
                self._advance_queue()
                return
        if self.stopping and not self.result:
            if job["action"] == "verify":
                self.message("Audio check stopped. Choose the same check to resume with saved results.")
            elif job["action"] == "music_bed":
                self.message("Background music generation stopped.")
            elif job["action"] == "youtube_video":
                self.message("YouTube video export stopped.")
            elif job["action"] == "youtube_prepare":
                self.message("AI YouTube metadata & thumbnail prep stopped.")
            elif job["action"] == "youtube_publish":
                self.message("YouTube upload paused. Click Publish again anytime to resume.")
            else:
                self.message("Stopped. Finished recordings are saved for your next run.")
        elif not self.result:
            self.message(self.failure or "The worker closed unexpectedly. Your completed recordings are safe.", True)
        elif job["action"] == "scan":
            self.loaded(self.result["key"])
        elif job["action"] == "music_bed":
            mood = self.result.get("mood_title", "Background")
            src = "cached" if self.result.get("cached") else self.result.get("engine", "local")
            self.message(f"Playing {mood} background track ({src} · {self.result.get('seconds', 0):.0f}s seamless loop).")
        elif job["action"] == "youtube_video":
            self.output = Path(self.result["folder"])
            self.files.setEnabled(True)
            self.refresh_chapter_badges()
            kind = "2-minute YouTube preview MP4" if self.result.get("preview") else "1080p YouTube MP4, thumbnail & chapter timestamps"
            figs = self.result.get("total_figures", 0)
            art = self.result.get("art_engine", "local art")
            qa_ov = self.result.get("qa_overall", "")
            qa_str = f" · QA {qa_ov} ({self.result.get('qa_passed', 0)}/{self.result.get('qa_total', 0)})" if qa_ov and qa_ov != "SKIPPED" else ""
            if (not self.result.get("preview")
                    and youtube_publish.defaults(self.prefs).get("auto_publish")
                    and youtube_auth.connected_channel()
                    and qa_ov != "FAIL"):
                auto_publish_edition = self.output.name
                self.message(f"Video ready ({qa_str.strip(' ·')}). Automatically publishing to YouTube next…")
            else:
                self.message(f"{kind} ready! ({figs} synced PDF diagrams · {art}{qa_str}). Choose Show files.")
        elif job["action"] == "youtube_prepare":
            win_thumb = (self.result.get("thumbnails") or {}).get("winner_name", "AI Pick")
            self.message(f"AI YouTube metadata & 4 thumbnails ready · Vision Pick: {win_thumb}.")
        elif job["action"] == "youtube_publish":
            self.refresh_chapter_badges()
            pub_n = self.result.get("published_count", 1)
            skip_n = self.result.get("skipped_count", 0)
            tot_n = self.result.get("total_chapters", 1)
            if tot_n > 1:
                self.message(f"YouTube batch done: {pub_n} published, {skip_n} already on YouTube (skipped).")
            else:
                url = self.result.get("watch_url", "")
                priv = self.result.get("privacy", "private")
                dup = " (already published earlier)" if self.result.get("skipped_duplicate") else ""
                self.message(f"Published to YouTube ({priv}){dup} · {url}")
        elif job["action"] == "verify":
            self.message(f"Checked {self.result['reviewed']:,} of {self.result['total']:,} recordings. "
                         f"{self.result['flagged']:,} recordings flagged. "
                         f"Reused {self.result['reused']:,} transcriptions.")
            self.show_check()
        elif job.get("only"):
            if self.music_dialog and job.get("mix_music"):
                self.message(f"Playing balanced narration + music  ·  {self.result['performance']}")
            else:
                try:
                    path = self.result["path"]
                    with wave.open(path, "rb") as wav:
                        ms = round(1000 * wav.getnframes() / wav.getframerate())
                    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                    self.player.start(ms + 100)
                    self.preview.setText("Stop audio")
                    if job.get("mix_music"):
                        self.message(f"Playing balanced narration + music  ·  {self.result['performance']}")
                    elif job["voice"].startswith("qwen:"):
                        self.message(f"Playing this passage  ·  {self.result['performance']}")
                    else:
                        self.message("Playing this passage. Windows voices may sound identical on repeated takes.")
                except (RuntimeError, OSError):
                    self.message("Audio was saved but playback failed. Check your audio device.", True)
        else:
            self.output = Path(self.result["path"]).parent
            self.files.setEnabled(True)
            self.update_check_button()
            self.refresh_chapter_badges()
            extra = f" Copied to {self.result['copied_to']}." if self.result.get("copied_to") else ""
            if video.defaults(self.prefs)["enabled"]:
                auto_video_edition = self.output.name
                self.message("Audiobook ready. Automatically building YouTube video next…")
            else:
                self.message(f"M4B and MP3 ready. Reused {self.result['reused']:,} recordings.{extra} "
                             f"Choose Show files.  ·  {self.result['performance']}")
        if self.pron_dialog and "trial" in job:
            self.pron_dialog.complete(self.status.text())
        if self.music_dialog and (job["action"] == "music_bed" or job.get("mix_music")):
            self.music_dialog.complete(self.result, self.status.text())
        if self.video_dialog and job["action"] in {"youtube_video", "youtube_prepare", "youtube_publish"}:
            self.video_dialog.complete(self.result, self.status.text(), action=job["action"])
        if auto_video_edition:
            self.start_youtube_video(auto_video_edition)
        elif auto_publish_edition:
            self.start_youtube_publish(auto_publish_edition)

    def closeEvent(self, event):
        if self.busy:
            self.message("Stop the current job before closing the studio.")
            event.ignore()
            return
        if self.apply_text.isEnabled():
            self.message("Save or reset this passage before closing.", True)
            event.ignore()
            return
        self.awake.release()
        self.silence()
        self.save()
        self.worker.shutdown()
        super().closeEvent(event)

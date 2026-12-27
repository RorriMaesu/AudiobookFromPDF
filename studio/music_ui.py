"""Book-level background music and automatic audio balancing settings with live audition."""
from pathlib import Path
import wave
import winsound

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

import mixing
import music
from storage import ROOT, StudioError
from window import button, label, line, paper


class MusicDialog(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.book = studio.book
        self.prefs = studio.prefs
        self.cfg = music.defaults(self.prefs)
        self.changes = None
        self.running = False
        self.playing = False
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.stop_audio)

        self.setWindowTitle("Background music & audio balance")
        self.resize(800, 680)
        self.setMinimumWidth(720)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)
        outer.addLayout(line(label("Background music", "Large"), None, label("THIS BOOK", "Tag")))

        self.enabled = QCheckBox("Automatically add and balance background music in this audiobook")
        self.enabled.setChecked(self.cfg["enabled"])
        self.enabled.setAccessibleName("Enable automatic background music")
        self.enabled.toggled.connect(self.sync_state)
        outer.addWidget(self.enabled)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)

        # Card 1: Generator & Mood
        gen_card, gen = paper(14)
        gen.addWidget(label("Local music generator", "Title"))
        self.engine = QComboBox()
        self.engine.setAccessibleName("Music generator")
        for key, title in music.engines().items():
            self.engine.addItem(title, key)
        idx = self.engine.findData(self.cfg["engine"])
        self.engine.setCurrentIndex(max(0, idx))
        self.engine.currentIndexChanged.connect(self.sync_state)
        gen.addLayout(line(label("Generator"), (self.engine, 1)))

        self.engine_hint = label("", "Hint")
        self.engine_hint.setWordWrap(True)
        gen.addWidget(self.engine_hint)

        self.file_row = QWidget()
        frow = QHBoxLayout(self.file_row)
        frow.setContentsMargins(0, 0, 0, 0)
        self.custom_file = QLineEdit(self.cfg["custom_file"])
        self.custom_file.setPlaceholderText("Choose a local WAV, MP3, M4A, or FLAC instrumental track")
        self.custom_file.setAccessibleName("Custom music file path")
        browse = button("Browse…", self.browse_file, "Quiet")
        frow.addWidget(label("Track file"))
        frow.addWidget(self.custom_file, 1)
        frow.addWidget(browse)
        gen.addWidget(self.file_row)

        self.mood_box = QWidget()
        mcol = QVBoxLayout(self.mood_box)
        mcol.setContentsMargins(0, 0, 0, 0)
        mcol.setSpacing(8)
        self.mood = QComboBox()
        self.mood.setAccessibleName("Musical mood")
        for key, info in music.MOODS.items():
            self.mood.addItem(info["title"], key)
        self.mood.setCurrentIndex(max(0, self.mood.findData(self.cfg["mood"])))
        self.mood.currentIndexChanged.connect(self.sync_state)
        self.detected = label("", "Mint")
        self.detected.setWordWrap(True)
        mcol.addLayout(line(label("Mood"), (self.mood, 1)))
        mcol.addWidget(self.detected)

        self.prompt = QLineEdit(self.cfg["custom_prompt"])
        self.prompt.setMaxLength(320)
        self.prompt.setClearButtonEnabled(True)
        self.prompt.setAccessibleName("Optional instrumental style prompt")
        mcol.addLayout(line(label("Style prompt"), (self.prompt, 1)))

        self.bpm = QSpinBox()
        self.bpm.setRange(0, 160)
        self.bpm.setSpecialValueText("Auto")
        self.bpm.setValue(int(self.cfg["bpm"]))
        self.bpm.setAccessibleName("Tempo BPM")
        self.keyscale = QComboBox()
        self.keyscale.setAccessibleName("Musical key")
        self.keyscale.addItem("Auto", "")
        for k in music.KEYSCALES:
            self.keyscale.addItem(k, k)
        self.keyscale.setCurrentIndex(max(0, self.keyscale.findData(self.cfg["keyscale"])))
        self.duration = QComboBox()
        self.duration.setAccessibleName("Loop length")
        for sec in (30, 45, 60, 90):
            self.duration.addItem(f"{sec} sec loop", sec)
        dur_idx = self.duration.findData(self.cfg["duration"])
        self.duration.setCurrentIndex(dur_idx if dur_idx >= 0 else 2)
        self.vary = QCheckBox("Vary track per chapter")
        self.vary.setChecked(bool(self.cfg["vary_chapters"]))
        self.vary.setToolTip("Creates a subtle musical variation for each chapter instead of one theme.")
        mcol.addLayout(line(label("Tempo"), self.bpm, label("Key"), self.keyscale,
                            label("Loop"), self.duration, None, self.vary))
        gen.addWidget(self.mood_box)
        body.addWidget(gen_card)

        # Card 2: Automatic Audio Balancing
        bal_card, bal = paper(14)
        bal.addWidget(label("Automatic audio balancing", "Title"))
        self.balance = QComboBox()
        self.balance.setAccessibleName("Audio balance profile")
        for key, info in mixing.PROFILES.items():
            self.balance.addItem(info["label"], key)
        self.balance.setCurrentIndex(max(0, self.balance.findData(self.cfg["balance"])))

        self.lufs = QComboBox()
        self.lufs.setAccessibleName("Target loudness")
        for val, text in mixing.LOUDNESS_TARGETS.items():
            self.lufs.addItem(text, val)
        lufs_idx = self.lufs.findData(self.cfg["target_lufs"])
        self.lufs.setCurrentIndex(lufs_idx if lufs_idx >= 0 else 0)
        bal.addLayout(line(label("Mix level"), (self.balance, 1), label("Loudness"), (self.lufs, 1)))

        self.offset = QSlider(Qt.Horizontal)
        self.offset.setRange(-12, 12)  # -6.0 dB .. +6.0 dB in 0.5 dB steps
        self.offset.setValue(int(round(self.cfg["gain_offset_db"] * 2)))
        self.offset.setAccessibleName("Fine music level adjustment")
        self.offset_label = label("0.0 dB", "Tag")
        self.offset_label.setMinimumWidth(52)
        self.offset.valueChanged.connect(self._update_offset_label)
        self._update_offset_label()
        self.intro_outro = QCheckBox("Musical chapter intro and outro fades")
        self.intro_outro.setChecked(bool(self.cfg["intro_outro"]))
        bal.addLayout(line(label("Fine music trim"), (self.offset, 1), self.offset_label,
                           None, self.intro_outro))
        bal_hint = label(
            "Measures voice and music loudness independently, carves a vocal clarity pocket, "
            "and smoothly ducks music 120 ms before each spoken phrase with true-peak limiting."
        )
        bal_hint.setWordWrap(True)
        bal.addWidget(bal_hint)
        body.addWidget(bal_card)

        # Card 3: Audition
        aud_card, aud = paper(12)
        self.seed = int(self.cfg["seed"])
        self.seed_label = label(f"Track seed  ·  #{self.seed}", "Hint")
        self.new_track = button("New track", self.regenerate_track)
        self.preview_music = button("▶  Preview music", lambda: self.audition(mixed=False), "Quiet")
        self.preview_mix = button("▶  Preview with narrator", lambda: self.audition(mixed=True), "Quiet")
        self.stop = button("Stop", self.stop_audio)
        self.stop.hide()
        aud.addLayout(line(self.preview_music, self.preview_mix, self.new_track, self.stop,
                           None, self.seed_label))
        body.addWidget(aud_card)

        outer.addWidget(self.body, 1)

        self.status = label("Configure your background music or preview it with the selected passage.")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)

        self.cancel_btn = button("Cancel", self.reject)
        self.apply_btn = button("Apply to book", self.save_settings, "Primary")
        outer.addLayout(line(None, self.cancel_btn, self.apply_btn))

        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
        self.apply_btn.setDefault(True)
        self.sync_state()

    def _update_offset_label(self):
        val = self.offset.value() / 2.0
        self.offset_label.setText(f"{val:+.1f} dB")

    def browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a local instrumental track", str(ROOT),
            "Audio files (*.wav *.mp3 *.m4a *.flac *.ogg);;All files (*.*)",
        )
        if path:
            self.custom_file.setText(path)
            self.sync_state()

    def current_config(self):
        return dict(
            enabled=self.enabled.isChecked(),
            engine=self.engine.currentData() or "ambient",
            mood=self.mood.currentData() or "auto",
            custom_prompt=self.prompt.text().strip(),
            bpm=int(self.bpm.value()),
            keyscale=self.keyscale.currentData() or "",
            duration=int(self.duration.currentData() or 60),
            seed=int(self.seed),
            vary_chapters=self.vary.isChecked(),
            balance=self.balance.currentData() or "Balanced",
            gain_offset_db=self.offset.value() / 2.0,
            target_lufs=float(self.lufs.currentData() or -19.0),
            intro_outro=self.intro_outro.isChecked(),
            custom_file=self.custom_file.text().strip(),
        )

    def sync_state(self, *_):
        cfg = self.current_config()
        self.body.setEnabled(cfg["enabled"] and not self.running)
        eng = cfg["engine"]
        self.file_row.setVisible(eng == "file")
        self.mood_box.setVisible(eng != "file")
        self.new_track.setVisible(eng != "file")
        if eng == "acestep":
            self.engine_hint.setText(
                "Local 48 kHz stereo neural music (stage-offloaded GPU worker; automatically releases narrator VRAM)."
            )
        elif eng == "ambient":
            self.engine_hint.setText(
                "Instant offline warm harmonic pad synthesizer on CPU (zero VRAM, ideal for fast previews or laptops)."
            )
        else:
            self.engine_hint.setText(
                "Converts your chosen local instrumental into a seamless loop and auto-balances it under narration."
            )

        chapter_idx = self.studio.list.currentRow() if self.studio.list.count() else None
        detected_id, reason = music.analyze_mood(self.book, chapter_idx if cfg["vary_chapters"] else None)
        chosen = detected_id if cfg["mood"] == "auto" else cfg["mood"]
        preset = music.MOODS[chosen]
        self.prompt.setPlaceholderText(preset["prompt"][:105] + "…")
        if cfg["mood"] == "auto":
            self.detected.setText(f"Auto mood  ·  {preset['title']}  —  {reason}")
        else:
            self.detected.setText(f"{preset['title']}  ·  {preset['summary']}")

        has_voice = bool(self.studio.current and self.studio.voice.currentData())
        file_ok = eng != "file" or bool(cfg["custom_file"] and Path(cfg["custom_file"]).is_file())
        self.preview_music.setEnabled(cfg["enabled"] and file_ok and not self.running)
        self.preview_mix.setEnabled(cfg["enabled"] and file_ok and has_voice and not self.running)
        self.new_track.setEnabled(cfg["enabled"] and eng != "file" and not self.running)
        self.seed_label.setText(f"Track seed  ·  #{self.seed}")

    def regenerate_track(self):
        self.seed += 1
        self.sync_state()
        self.audition(mixed=False)

    def audition(self, mixed=False):
        self.stop_audio()
        cfg = self.current_config()
        if cfg["engine"] == "file" and not (cfg["custom_file"] and Path(cfg["custom_file"]).is_file()):
            self.status.setText("Choose an existing local audio file first.")
            return
        trial_prefs = {**self.prefs, "music": {**cfg, "enabled": True}}
        self.running = True
        self.body.setEnabled(False)
        self.enabled.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.stop.setEnabled(True)
        self.stop.show()
        self.studio.music_dialog = self
        if mixed:
            self.status.setText("Preparing balanced narration + music preview…")
            self.studio.start(dict(
                action="render", key=self.studio.key, prefs=trial_prefs,
                voice=self.studio.voice.currentData(), only=self.studio.current["id"],
                mix_music=True,
            ))
        else:
            self.status.setText("Generating local background music…")
            chapter_idx = self.studio.list.currentRow() if cfg["vary_chapters"] else None
            self.studio.start(dict(
                action="music_bed", key=self.studio.key, prefs=trial_prefs,
                chapter_index=chapter_idx,
            ))
        if self.running and not self.studio.busy:
            self.complete(None, self.studio.status.text())

    def complete(self, result, message):
        self.running = False
        self.enabled.setEnabled(True)
        self.apply_btn.setEnabled(True)
        self.cancel_btn.setEnabled(True)
        self.sync_state()
        self.status.setText(message)
        if result and result.get("path"):
            path = result["path"]
            try:
                with wave.open(path, "rb") as wav:
                    ms = min(25_000, round(1000 * wav.getnframes() / wav.getframerate()))
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                self.playing = True
                self.timer.start(ms + 100)
                self.stop.setEnabled(True)
                self.stop.show()
            except (RuntimeError, OSError):
                self.stop.hide()
                self.status.setText("Track saved, but audio playback failed. Check your Windows audio device.")
        else:
            self.stop.hide()

    def stop_audio(self):
        if self.running:
            self.studio.cancel()
            self.stop.setEnabled(False)
            self.status.setText("Stopping background music job…")
        else:
            if self.playing or self.timer.isActive():
                winsound.PlaySound(None, 0)
                self.timer.stop()
                self.playing = False
                self.status.setText("Preview stopped.")
            self.studio.silence()
            self.stop.hide()

    def save_settings(self):
        cfg = self.current_config()
        if cfg["enabled"] and cfg["engine"] == "file":
            if not cfg["custom_file"] or not Path(cfg["custom_file"]).is_file():
                self.status.setText("Choose a valid local audio file before applying.")
                return
        self.changes = {"music": cfg}
        self.accept()

    def done(self, result):
        if self.running:
            self.stop_audio()
            return
        self.stop_audio()
        if getattr(self.studio, "music_dialog", None) is self:
            self.studio.music_dialog = None
        super().done(result)

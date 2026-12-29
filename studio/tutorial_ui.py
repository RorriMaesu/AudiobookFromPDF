"""Idiot-proof, 60 FPS animated interactive tutorial and live Spotlight Tour for AudiobookFromPDF.

Pure PySide6 vector motion graphics (QPainter + QTimer + QVariantAnimation) — zero heavy
external dependencies, instant 1-click Skip (or Esc), permanent 'Don't show on startup' toggle,
and replayable anytime from the top header (? Tutorial / Ctrl+H).
"""
import math
import os
import sys

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPointF, QRectF, Qt, QTimer, QVariantAnimation,
)
from PySide6.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
)
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

import storage
from storage import read, safe, write

TUTORIAL_VERSION = 1

SCENES = (
    dict(
        short="1. PDF",
        title="Step 1: Drop any digital PDF into the window",
        body=(
            "Drag and drop any digital PDF (textbooks, study guides, or novels) right onto the studio, "
            "or click Open PDF. Your original file is never edited — AudiobookFromPDF automatically detects "
            "every chapter and saves your work privately on your chosen drive."
        ),
        tip="Try this: Drop a PDF onto the window, or press Ctrl+O anytime.",
    ),
    dict(
        short="2. Plan",
        title="Step 2: Drive mode keeps lessons & skips the junk",
        body=(
            "Choose Drive mode to keep main lessons and chapter recaps while automatically muting web links, "
            "glossaries, and repetitive review boxes. Check or uncheck any chapter on the left, or pick exact "
            "PDF pages — chapters already on YouTube show a green ✓ YT badge."
        ),
        tip="Try this: Click 'Only this' to test one chapter first, or 'Unpublished' for remaining chapters.",
    ),
    dict(
        short="3. Voice",
        title="Step 3: Pick a natural voice & fix tricky words once",
        body=(
            "Choose a built-in Windows voice (ready instantly) or a local GPU narrator like Mira (Qwen3-TTS). "
            "Click Preview to hear any passage. If a technical word sounds off, highlight it and click "
            "Pronunciations to fix it across the entire book."
        ),
        tip="Try this: Click ▶ Preview on the bottom bar, or highlight any word and press Ctrl+P.",
    ),
    dict(
        short="4. Music",
        title="Step 4: Add automatic local background music",
        body=(
            "Open Background music to generate instrumental underscoring locally with ACE-Step 1.5 (GPU) "
            "or Ambient Synth (CPU). The app matches your book's mood and automatically ducks the music "
            "underneath every spoken sentence so narration always stays crystal clear (-19 LUFS)."
        ),
        tip="Try this: Press Ctrl+M and click 'Preview with narrator' to hear the live balanced mix.",
    ),
    dict(
        short="5. Video",
        title="Step 5: Turn chapters into 1080p YouTube study videos",
        body=(
            "Open YouTube video to build ready-to-upload 1080p study videos automatically. Real labeled "
            "diagrams from your PDF pop up right when mentioned, local Qwen3-VL writes grounded study notes "
            "and visually QA-checks every AI artwork, and a 9-point QA report verifies audio & video."
        ),
        tip="Try this: Press Ctrl+Y → 'Preview 2-min video' to inspect a quick sample before full encode.",
    ),
    dict(
        short="6. YouTube",
        title="Step 6: Sign in & auto-publish to your YouTube channel",
        body=(
            "Switch to Tab 2 (Channel & Auto-Publish) and follow the 2-minute Guided Setup Wizard. "
            "Local AI writes SEO titles, descriptions, tags, and picks the best of 4 generated thumbnails, "
            "then uploads in resumable chunks and sorts every chapter into one textbook series playlist."
        ),
        tip="Try this: Press Ctrl+Y → Tab 2: Channel & Auto-Publish → 'Guided setup…'",
    ),
    dict(
        short="7. Models",
        title="Step 7: Keep your C: drive free & download AI packs anywhere",
        body=(
            "Click Models & storage in the top bar anytime to pick which drive holds your books and AI models. "
            "Download optional GPU models (Qwen3-VL 4B, Z-Image-Turbo, ACE-Step 1.5, Qwen3-TTS) at high speed "
            "with pause/resume, or move your library to a bigger drive later with full verification."
        ),
        tip="Try this: Click 'Models & storage' in the top bar — Windows voices & CPU modes need zero downloads.",
    ),
    dict(
        short="8. Go!",
        title="Step 8: One click creates your audiobook (+ video + YouTube!)",
        body=(
            "Turn on Auto video and Auto publish if you want a single click to handle everything from PDF to "
            "YouTube while Windows stays awake automatically. Completed recordings, music, and artwork stay "
            "cached — you can stop and resume anytime without losing progress."
        ),
        tip="Want to see the real buttons highlighted? Click 'Live Button Tour' below, or jump right in!",
    ),
)


def state_path():
    return safe(storage.DATA / "tutorial.json")


def load_state():
    data = read(state_path(), {})
    if not isinstance(data, dict):
        data = {}
    return {
        "disabled": bool(data.get("disabled", False)),
        "completed": bool(data.get("completed", False)),
        "skipped": bool(data.get("skipped", False)),
        "version": int(data.get("version", TUTORIAL_VERSION)),
    }


def save_state(**updates):
    st = load_state()
    st.update(updates)
    st["version"] = TUTORIAL_VERSION
    write(state_path(), st)
    return st


def is_disabled():
    return load_state()["disabled"]


def set_disabled(flag):
    return save_state(disabled=bool(flag))


def should_auto_show():
    """Return True on a user's first normal launch unless disabled, completed, skipped, or in tests."""
    if os.environ.get("AUDIOBOOK_SKIP_TUTORIAL") == "1":
        return False
    if "unittest" in sys.modules:
        return False
    st = load_state()
    return not (st["disabled"] or st["completed"] or st["skipped"])


def _clamp01(v):
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


def _ease_out(t):
    t = _clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def _ease_in_out(t):
    t = _clamp01(t)
    return 3 * t * t - 2 * t * t * t


def _draw_cursor(p, x, y, clicking=False):
    """Paint a crisp modern arrow cursor with an optional click ripple ring."""
    if clicking:
        p.save()
        p.setPen(QPen(QColor(124, 239, 224, 220), 2.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(x, y), 14, 14)
        p.restore()
    pts = QPolygonF([
        QPointF(x, y),
        QPointF(x, y + 20),
        QPointF(x + 5, y + 15),
        QPointF(x + 9, y + 23),
        QPointF(x + 12.5, y + 21.5),
        QPointF(x + 8.5, y + 13.5),
        QPointF(x + 15, y + 13.5),
    ])
    p.save()
    p.setPen(QPen(QColor("#0F172A"), 1.6))
    p.setBrush(QColor("#FFFFFF"))
    p.drawPolygon(pts)
    p.restore()


class _TutorialStage(QWidget):
    """60 FPS animated motion-graphics canvas illustrating each studio step."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(680, 276)
        self.setFixedHeight(284)
        self.scene_index = 0
        self.t = 0.0
        self.paused = False
        self._fade = 1.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_scene(self, index):
        self.scene_index = max(0, min(len(SCENES) - 1, int(index)))
        self.t = 0.0
        self._fade = 0.0
        self.update()

    def toggle_pause(self):
        self.paused = not self.paused
        return self.paused

    def replay(self):
        self.t = 0.0
        self.paused = False
        self.update()

    def _tick(self):
        if self._fade < 1.0:
            self._fade = min(1.0, self._fade + 0.08)
        if not self.paused:
            self.t = (self.t + 0.016) % 6.0
        self.update()

    def stop(self):
        self._timer.stop()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        w, h = float(self.width()), float(self.height())

        # Rounded dark midnight studio stage
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), 16, 16)
        p.setClipPath(clip)

        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0.0, QColor("#0B1121"))
        bg.setColorAt(0.55, QColor("#171E3E"))
        bg.setColorAt(1.0, QColor("#2A225A"))
        p.fillRect(QRectF(0, 0, w, h), bg)

        # Subtle floating ambient studio particles
        for idx in range(10):
            px = (w * ((idx * 0.13 + self.t * (0.012 + idx * 0.0015)) % 1.05)) - 10
            py = h * (0.14 + 0.72 * ((idx * 0.37) % 1.0)) + math.sin(self.t * 1.4 + idx) * 8
            r = 2.0 + (idx % 3) * 1.4
            col = QColor(124, 239, 224, 34) if idx % 2 == 0 else QColor(143, 123, 255, 42)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(px, py), r, r)

        p.setOpacity(self._fade)
        drawers = (
            self._draw_scene_pdf,
            self._draw_scene_drive,
            self._draw_scene_voice,
            self._draw_scene_music,
            self._draw_scene_video,
            self._draw_scene_youtube,
            self._draw_scene_storage,
            self._draw_scene_go,
        )
        drawers[self.scene_index](p, w, h, self.t)

        # Crisp border highlight
        p.setOpacity(1.0)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(143, 123, 255, 90), 1.5))
        p.drawRoundedRect(QRectF(0.75, 0.75, w - 1.5, h - 1.5), 16, 16)
        p.end()

    # ── Scene 0: Drop PDF -> Split into chapters ───────────────────────────────
    def _draw_scene_pdf(self, p, w, h, t):
        cy = h * 0.50
        # Center dropzone box
        dz = QRectF(w * 0.33, 46, w * 0.30, h - 92)
        drop_p = _ease_out(t / 1.6)
        landed = t >= 1.55
        glow_a = int(110 + 110 * abs(math.sin(t * 3.0))) if landed else 120
        p.setBrush(QColor(20, 29, 58, 190))
        p.setPen(QPen(QColor(124, 239, 224, glow_a) if landed else QColor(143, 123, 255, 160), 2.0, Qt.DashLine))
        p.drawRoundedRect(dz, 18, 18)

        p.setFont(QFont("Segoe UI", 11, QFont.Bold))
        p.setPen(QColor("#7CEFE0" if landed else "#A7B4D4"))
        p.drawText(QRectF(dz.left(), dz.bottom() - 36, dz.width(), 24), Qt.AlignCenter,
                   "PDF READY · 28 CHAPTERS FOUND" if landed else "DROP ANY DIGITAL PDF HERE")

        # Expanding ripple on drop
        if 1.5 <= t <= 2.9:
            rp = (t - 1.5) / 1.4
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(124, 239, 224, int(200 * (1.0 - rp))), 2.5))
            p.drawEllipse(QPointF(dz.center().x(), cy - 10), 22 + rp * 76, 22 + rp * 76)

        # Animated PDF document flying from left into dropzone
        doc_x = 58 + (dz.center().x() - 36 - 58) * drop_p
        doc_y = cy - 42 - math.sin(drop_p * math.pi) * 34
        doc = QRectF(doc_x, doc_y, 72, 88)
        p.setPen(QPen(QColor("#8F7BFF"), 2.0))
        p.setBrush(QColor("#F8FAFF"))
        p.drawRoundedRect(doc, 10, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#6047DB"))
        p.drawRoundedRect(QRectF(doc.left() + 10, doc.top() + 12, 42, 18), 5, 5)
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(doc.left() + 10, doc.top() + 12, 42, 18), Qt.AlignCenter, "PDF")
        for ln in range(3):
            p.fillRect(QRectF(doc.left() + 12, doc.top() + 40 + ln * 12, 46 - ln * 8, 5), QColor("#CBD5E1"))

        if t < 1.8:
            _draw_cursor(p, doc.right() - 12, doc.bottom() - 14, clicking=(1.45 <= t <= 1.7))

        # Chapter cards fanning out smoothly on the right once PDF lands
        if t > 1.7:
            ch_names = ("Ch. 1  Human Body", "Ch. 2  Chemistry", "Ch. 13  Nervous System")
            for idx, name in enumerate(ch_names):
                cp = _ease_out((t - 1.7 - idx * 0.22) / 0.65)
                if cp <= 0:
                    continue
                rx = w * 0.67 + (1.0 - cp) * 44
                ry = 56 + idx * 58
                card = QRectF(rx, ry, w * 0.28, 46)
                p.setOpacity(self._fade * cp)
                p.setBrush(QColor(22, 33, 66, 235))
                p.setPen(QPen(QColor("#7CEFE0" if idx == 0 else "#6047DB"), 1.5))
                p.drawRoundedRect(card, 10, 10)
                p.setFont(QFont("Segoe UI", 10, QFont.Bold))
                p.setPen(QColor("#F4F7FF"))
                p.drawText(card.adjusted(12, 0, -28, 0), Qt.AlignVCenter | Qt.AlignLeft, name)
                p.setPen(QColor("#7CEFE0"))
                p.drawText(card.adjusted(0, 0, -10, 0), Qt.AlignVCenter | Qt.AlignRight, "✓")
            p.setOpacity(self._fade)

    # ── Scene 1: Drive Mode keeps lessons & recaps, mutes web junk ─────────────
    def _draw_scene_drive(self, p, w, h, t):
        # Left textbook page card
        page = QRectF(36, 30, w * 0.42, h - 60)
        p.setBrush(QColor(248, 250, 255, 240))
        p.setPen(QPen(QColor("#CBD5E1"), 1.5))
        p.drawRoundedRect(page, 12, 12)
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        p.setPen(QColor("#475569"))
        p.drawText(QRectF(page.left() + 14, page.top() + 8, page.width() - 28, 20), Qt.AlignLeft, "TEXTBOOK PAGE")

        blocks = (
            ("Lesson paragraph", True, "#10B981"),
            ("Interactive link box (http://...)", False, "#EF4444"),
            ("Glossary definitions list", False, "#EF4444"),
            ("Author's Chapter Recap", True, "#10B981"),
        )
        scan_y = page.top() + 36 + ((t * 48) % (page.height() - 48))
        for idx, (lbl, keep, col) in enumerate(blocks):
            by = page.top() + 36 + idx * 45
            passed = t >= (0.6 + idx * 0.75)
            alpha = 230 if keep else (85 if passed else 210)
            rect = QRectF(page.left() + 14, by, page.width() - 28, 36)
            c = QColor(col)
            c.setAlpha(38 if keep else (24 if passed else 38))
            p.setBrush(c)
            p.setPen(QPen(QColor(col) if not passed or keep else QColor(148, 163, 184), 1.4))
            p.drawRoundedRect(rect, 8, 8)
            p.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
            p.setPen(QColor(20, 37, 64, alpha))
            p.drawText(rect.adjusted(10, 0, -68, 0), Qt.AlignVCenter | Qt.AlignLeft, lbl)
            tag = "KEEP ✓" if keep else ("MUTED" if passed else "SKIP")
            p.setFont(QFont("Segoe UI", 9, QFont.Bold))
            p.setPen(QColor("#059669" if keep else "#DC2626"))
            p.drawText(rect.adjusted(0, 0, -10, 0), Qt.AlignVCenter | Qt.AlignRight, tag)

        # Glowing scan beam across page
        p.fillRect(QRectF(page.left() + 6, scan_y, page.width() - 12, 2.5), QColor(124, 239, 224, 200))

        # Right clean Drive-mode narration script card
        script = QRectF(w * 0.54, 30, w * 0.41, h - 60)
        p.setBrush(QColor(18, 28, 56, 230))
        p.setPen(QPen(QColor("#7CEFE0"), 1.6))
        p.drawRoundedRect(script, 14, 14)
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.setPen(QColor("#7CEFE0"))
        p.drawText(QRectF(script.left() + 16, script.top() + 14, script.width() - 32, 22), Qt.AlignLeft,
                   "DRIVE MODE · CLEAN AUDIO SCRIPT")

        kept = ("✓  Lesson paragraph", "✓  Author's Chapter Recap")
        for idx, ktxt in enumerate(kept):
            kp = _ease_out((t - (0.7 + idx * 1.4)) / 0.6)
            if kp <= 0:
                continue
            r = QRectF(script.left() + 16 + (1 - kp) * 24, script.top() + 50 + idx * 54, script.width() - 32, 42)
            p.setOpacity(self._fade * kp)
            p.setBrush(QColor(16, 185, 129, 36))
            p.setPen(QPen(QColor("#34D399"), 1.3))
            p.drawRoundedRect(r, 9, 9)
            p.setFont(QFont("Segoe UI", 11, QFont.Bold))
            p.setPen(QColor("#ECFDF5"))
            p.drawText(r.adjusted(12, 0, -12, 0), Qt.AlignVCenter | Qt.AlignLeft, ktxt)
        p.setOpacity(self._fade)

        # Saved hours badge at bottom of right card
        badge = QRectF(script.left() + 16, script.bottom() - 48, script.width() - 32, 34)
        p.setBrush(QColor(96, 71, 219, 190))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(badge, 17, 17)
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(badge, Qt.AlignCenter, "Skips links & glossaries · Saves hours of listening!")

    # ── Scene 2: Natural Voice Waveform + Live Pronunciation Fix ───────────────
    def _draw_scene_voice(self, p, w, h, t):
        # Top voice badge
        pill = QRectF(36, 26, w * 0.44, 42)
        p.setBrush(QColor(96, 71, 219, 180))
        p.setPen(QPen(QColor("#A78BFA"), 1.4))
        p.drawRoundedRect(pill, 21, 21)
        p.setFont(QFont("Segoe UI", 11, QFont.Bold))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(pill, Qt.AlignCenter, "▶  Mira · Qwen3-TTS GPU (2.7× RT)")

        # Animated dancing waveform bars
        wave_box = QRectF(36, 84, w * 0.44, h - 114)
        p.setBrush(QColor(15, 23, 46, 220))
        p.setPen(QPen(QColor(124, 101, 245, 110), 1.4))
        p.drawRoundedRect(wave_box, 14, 14)

        n_bars = 24
        bw = (wave_box.width() - 44) / n_bars
        mid_y = wave_box.center().y()
        for i in range(n_bars):
            env = math.sin((i / (n_bars - 1)) * math.pi)
            amp = (0.22 + 0.78 * abs(math.sin(t * 5.2 + i * 0.45))) * env
            bh = max(10.0, amp * (wave_box.height() - 44))
            bx = wave_box.left() + 22 + i * bw
            col = QColor("#7CEFE0") if i % 3 == 0 else QColor("#8F7BFF")
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(bx, mid_y - bh / 2, bw * 0.62, bh), 3, 3)

        # Right side: Pronunciation fixer card ("chyme" -> "kime")
        card = QRectF(w * 0.52, 26, w * 0.43, h - 56)
        p.setBrush(QColor(18, 28, 56, 235))
        p.setPen(QPen(QColor("#7CEFE0"), 1.5))
        p.drawRoundedRect(card, 14, 14)
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.setPen(QColor("#7CEFE0"))
        p.drawText(QRectF(card.left() + 18, card.top() + 14, card.width() - 36, 22), Qt.AlignLeft,
                   "BOOK-WIDE PRONUNCIATION FIX")

        fixed = (t % 6.0) >= 2.3
        # Original word box
        orig_r = QRectF(card.left() + 20, card.top() + 56, card.width() - 40, 48)
        p.setBrush(QColor(245, 158, 11, 45) if not fixed else QColor(148, 163, 184, 30))
        p.setPen(QPen(QColor("#FBBF24") if not fixed else QColor("#64748B"), 1.5))
        p.drawRoundedRect(orig_r, 10, 10)
        p.setFont(QFont("Segoe UI", 13, QFont.Bold))
        p.setPen(QColor("#FEF3C7") if not fixed else QColor("#94A3B8"))
        p.drawText(orig_r.adjusted(14, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft, 'Written:  "chyme"')

        # Arrow & corrected box
        p.setFont(QFont("Segoe UI", 14, QFont.Bold))
        p.setPen(QColor("#7CEFE0"))
        p.drawText(QRectF(card.left(), orig_r.bottom() + 4, card.width(), 24), Qt.AlignCenter, "↓")

        fix_p = _ease_out((t - 2.1) / 0.55) if fixed else 0.15
        new_r = QRectF(card.left() + 20, orig_r.bottom() + 30, card.width() - 40, 50)
        p.setOpacity(self._fade * (0.35 + 0.65 * fix_p))
        p.setBrush(QColor(16, 185, 129, 48))
        p.setPen(QPen(QColor("#34D399"), 1.8))
        p.drawRoundedRect(new_r, 10, 10)
        p.setFont(QFont("Segoe UI", 13, QFont.Bold))
        p.setPen(QColor("#ECFDF5"))
        p.drawText(new_r.adjusted(14, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft, 'Spoken:  "kime"   ✓')
        p.setOpacity(self._fade)

        if fixed:
            done_r = QRectF(card.left() + 20, card.bottom() - 42, card.width() - 40, 28)
            p.setBrush(QColor("#059669"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(done_r, 14, 14)
            p.setFont(QFont("Segoe UI", 9, QFont.Bold))
            p.setPen(QColor("#FFFFFF"))
            p.drawText(done_r, Qt.AlignCenter, "Applied across all chapters automatically!")

    # ── Scene 3: Auto-Balanced Background Music & Smooth Ducking ───────────────
    def _draw_scene_music(self, p, w, h, t):
        pad = 36.0
        track_w = w - 2 * pad
        voice_rect = QRectF(pad, 34, track_w, 86)
        music_rect = QRectF(pad, 136, track_w, 86)

        for rect, title, accent in (
            (voice_rect, "NARRATOR VOICE  (Clear Foreground)", "#A78BFA"),
            (music_rect, "ACE-STEP 1.5 LOCAL MUSIC  (Auto-Ducks Under Speech)", "#7CEFE0"),
        ):
            p.setBrush(QColor(15, 23, 46, 225))
            p.setPen(QPen(QColor(accent), 1.3))
            p.drawRoundedRect(rect, 12, 12)
            p.setFont(QFont("Segoe UI", 9, QFont.Bold))
            p.setPen(QColor(accent))
            p.drawText(QRectF(rect.left() + 14, rect.top() + 6, rect.width() - 28, 18), Qt.AlignLeft, title)

        # Draw 48 paired speech & ducked-music bars across timeline
        n = 48
        step = (track_w - 28) / n
        playhead_frac = (t / 6.0) % 1.0
        for i in range(n):
            u = i / n
            # Two speech bursts: [0.10..0.44] and [0.58..0.90]
            speaking = (0.10 <= u <= 0.44) or (0.58 <= u <= 0.90)
            v_amp = (0.35 + 0.65 * abs(math.sin(i * 1.3 + t * 3.0))) if speaking else 0.06
            # Music smoothly ducks down when narrator speaks, swells gently in pauses!
            m_env = 0.24 if speaking else 0.82
            m_amp = m_env * (0.65 + 0.35 * abs(math.cos(i * 0.7 - t * 2.4)))

            bx = pad + 14 + i * step
            vh = max(4.0, v_amp * 46)
            mh = max(6.0, m_amp * 48)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#C4B5FD") if u <= playhead_frac else QColor(143, 123, 255, 110))
            p.drawRoundedRect(QRectF(bx, voice_rect.top() + 52 - vh / 2, step * 0.6, vh), 2, 2)
            p.setBrush(QColor("#7CEFE0") if u <= playhead_frac else QColor(124, 239, 224, 100))
            p.drawRoundedRect(QRectF(bx, music_rect.top() + 52 - mh / 2, step * 0.6, mh), 2, 2)

        # Animated playhead line
        px = pad + 14 + playhead_frac * (track_w - 28)
        p.setPen(QPen(QColor("#FFFFFF"), 2.0))
        p.drawLine(QPointF(px, 34), QPointF(px, 222))

        # Bottom loudness badge
        badge = QRectF(w * 0.22, h - 42, w * 0.56, 28)
        p.setBrush(QColor(8, 116, 97, 210))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(badge, 14, 14)
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.setPen(QColor("#ECFDF5"))
        p.drawText(badge, Qt.AlignCenter, "EBU R128 Auto-Balanced  ·  -19.0 LUFS  ·  Zero Clipping")

    # ── Scene 4: 1080p YouTube Study Video Monitor ─────────────────────────────
    def _draw_scene_video(self, p, w, h, t):
        tv = QRectF(w * 0.14, 20, w * 0.72, h - 40)
        p.setBrush(QColor("#090F1E"))
        p.setPen(QPen(QColor("#6047DB"), 2.2))
        p.drawRoundedRect(tv, 14, 14)

        # Progress bar along top of monitor
        p.fillRect(QRectF(tv.left() + 12, tv.top() + 14, (tv.width() - 24) * ((t / 6.0) % 1.0), 3), QColor("#7CEFE0"))

        # Left stage toggles smoothly between Glowing AI Art & Real PDF Diagram Card
        stage = QRectF(tv.left() + 16, tv.top() + 28, tv.width() * 0.53, tv.height() - 96)
        show_fig = (t % 6.0) >= 3.0
        if show_fig:
            p.setBrush(QColor("#FFFFFF"))
            p.setPen(QPen(QColor("#7CEFE0"), 1.6))
            p.drawRoundedRect(stage, 10, 10)
            # Stylized clean anatomical diagram schematic inside white card
            cx, cy = stage.center().x(), stage.center().y() - 8
            p.setBrush(QColor(96, 71, 219, 40))
            p.setPen(QPen(QColor("#4F46E5"), 2.0))
            p.drawEllipse(QPointF(cx, cy), 44, 34)
            p.setPen(QPen(QColor("#0F172A"), 1.5))
            p.drawLine(QPointF(cx + 30, cy - 16), QPointF(cx + 76, cy - 26))
            p.drawLine(QPointF(cx + 34, cy + 12), QPointF(cx + 76, cy + 16))
            p.setFont(QFont("Segoe UI", 8, QFont.Bold))
            p.setPen(QColor("#1E293B"))
            p.drawText(QRectF(stage.left() + 8, stage.bottom() - 24, stage.width() - 16, 18), Qt.AlignCenter,
                       "FIGURE 13.2 · REAL TEXTBOOK DIAGRAM")
        else:
            art_g = QLinearGradient(stage.left(), stage.top(), stage.right(), stage.bottom())
            art_g.setColorAt(0.0, QColor("#111B3A"))
            art_g.setColorAt(1.0, QColor("#312E81"))
            p.setBrush(art_g)
            p.setPen(QPen(QColor("#8F7BFF"), 1.5))
            p.drawRoundedRect(stage, 10, 10)
            cx, cy = stage.center().x(), stage.center().y()
            for r in (48, 34, 20):
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(124, 239, 224, 130 + int(60 * math.sin(t * 3 + r))), 2.0))
                p.drawEllipse(QPointF(cx, cy), r + math.sin(t * 2) * 3, r * 0.76)
            p.setFont(QFont("Segoe UI", 8, QFont.Bold))
            p.setPen(QColor("#7CEFE0"))
            p.drawText(QRectF(stage.left() + 8, stage.bottom() - 22, stage.width() - 16, 16), Qt.AlignCenter,
                       "Z-IMAGE-TURBO · LOCAL AI CONCEPT ART")

        # Right panel: LLM Study Takeaway Bullets popping in
        rx = stage.right() + 14
        rw = tv.right() - rx - 14
        p.setFont(QFont("Segoe UI", 8, QFont.Bold))
        p.setPen(QColor("#7CEFE0"))
        p.drawText(QRectF(rx, tv.top() + 30, rw, 16), Qt.AlignLeft, "KEY FOCUS · QWEN3-VL NOTES")
        bullets = ("✦ Neural tube forms CNS", "✦ Cortex handles processing", "✦ CSF protects brain tissue")
        for idx, btxt in enumerate(bullets):
            bp = _ease_out((t - idx * 0.65) / 0.5)
            if bp <= 0:
                continue
            p.setOpacity(self._fade * bp)
            p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
            p.setPen(QColor("#E2E8F0"))
            p.drawText(QRectF(rx, tv.top() + 54 + idx * 28, rw, 22), Qt.AlignLeft | Qt.AlignVCenter, btxt)
        p.setOpacity(self._fade)

        # Bottom live caption bar
        cap = QRectF(tv.left() + 16, tv.bottom() - 56, tv.width() - 32, 34)
        p.setBrush(QColor(16, 24, 48, 230))
        p.setPen(QPen(QColor(124, 101, 245, 90), 1.0))
        p.drawRoundedRect(cap, 8, 8)
        full_cap = "The nervous system coordinates sensory input and motor output..."
        chars = max(10, int(len(full_cap) * ((t / 4.2) % 1.0)))
        p.setFont(QFont("Segoe UI", 10))
        p.setPen(QColor("#F8FAFC"))
        p.drawText(cap, Qt.AlignCenter, full_cap[:chars])

        # Floating 9/9 QA PASS stamp
        qa = QRectF(tv.right() - 126, tv.top() - 8, 134, 28)
        p.setBrush(QColor("#059669"))
        p.setPen(QPen(QColor("#A7F3D0"), 1.4))
        p.drawRoundedRect(qa, 14, 14)
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(qa, Qt.AlignCenter, "✓ 9/9 QA PASS")

    # ── Scene 5: 4-Thumbnail AI Picker + Upload + Auto-Sorted Playlist ─────────
    def _draw_scene_youtube(self, p, w, h, t):
        # Left: 2x2 AI Thumbnail Lab grid
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        p.setPen(QColor("#7CEFE0"))
        p.drawText(QRectF(32, 22, 260, 18), Qt.AlignLeft, "AI VISION THUMBNAIL LAB")
        win_idx = 1
        active_scan = int(t * 2.2) % 4 if t < 2.2 else win_idx
        for i in range(4):
            col_i, row_i = i % 2, i // 2
            tr = QRectF(32 + col_i * 116, 46 + row_i * 76, 106, 66)
            is_win = (t >= 2.2 and i == win_idx)
            p.setBrush(QColor("#1E1B4B") if i != 1 else QColor("#172554"))
            p.setPen(QPen(QColor("#FACC15") if is_win else (QColor("#7CEFE0") if i == active_scan else QColor("#475569")),
                          2.4 if is_win else 1.2))
            p.drawRoundedRect(tr, 8, 8)
            p.setFont(QFont("Segoe UI", 8, QFont.Bold))
            p.setPen(QColor("#FACC15") if is_win else QColor("#CBD5E1"))
            p.drawText(tr, Qt.AlignCenter, "★ 9.0 AI PICK" if is_win else f"Thumb {chr(65 + i)}")

        # Center upload bar
        up_p = _ease_out((t - 2.0) / 2.2) if t > 2.0 else 0.0
        bar = QRectF(32, h - 54, 222, 16)
        p.setBrush(QColor("#1E293B"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(bar, 8, 8)
        if up_p > 0:
            p.setBrush(QColor("#7CEFE0"))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * up_p, bar.height()), 8, 8)
        p.setFont(QFont("Segoe UI", 9, QFont.Bold))
        p.setPen(QColor("#E2E8F0"))
        p.drawText(QRectF(32, h - 76, 222, 18), Qt.AlignLeft,
                   f"Resumable Upload · {int(up_p * 100)}%" if up_p > 0 else "Evaluating 4 thumbnails…")

        # Right: Auto-Sorted YouTube Series Playlist Card
        pl = QRectF(w * 0.43, 28, w * 0.52, h - 56)
        p.setBrush(QColor(18, 28, 56, 235))
        p.setPen(QPen(QColor("#8F7BFF"), 1.6))
        p.drawRoundedRect(pl, 14, 14)
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(pl.left() + 16, pl.top() + 14, pl.width() - 32, 22), Qt.AlignLeft,
                   "▶  YOUR TEXTBOOK PLAYLIST  (Auto-Sorted)")

        rows = (
            ("#1  Chapter 1 · Human Body", 2.8),
            ("#2  Chapter 2 · Chemistry", 3.4),
            ("#3  Chapter 13 · Nervous System", 1.2),
        )
        for idx, (label_txt, appear_t) in enumerate(rows):
            rp = _ease_out((t - appear_t) / 0.5) if t >= appear_t else 0.15
            rr = QRectF(pl.left() + 16, pl.top() + 48 + idx * 50, pl.width() - 32, 40)
            p.setOpacity(self._fade * (0.25 + 0.75 * rp))
            p.setBrush(QColor(96, 71, 219, 55))
            p.setPen(QPen(QColor("#7CEFE0") if t >= appear_t else QColor("#475569"), 1.3))
            p.drawRoundedRect(rr, 9, 9)
            p.setFont(QFont("Segoe UI", 10, QFont.Bold))
            p.setPen(QColor("#F8FAFC"))
            p.drawText(rr.adjusted(12, 0, -54, 0), Qt.AlignVCenter | Qt.AlignLeft, label_txt)
            p.setPen(QColor("#34D399"))
            p.drawText(rr.adjusted(0, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight, "✓ YT")
        p.setOpacity(self._fade)

    # ── Scene 6: Choose Any Drive & Download AI Models ─────────────────────────
    def _draw_scene_storage(self, p, w, h, t):
        # Left: Drive choice bars (C: tight vs D:/T: spacious)
        drives = (
            ("C:  System Drive", 0.88, "#F59E0B", "Keep C: free!", False),
            ("D: / T:  Your Chosen Drive", 0.24, "#10B981", "300+ GB Free  ✓", True),
        )
        for idx, (name, used, col, note, picked) in enumerate(drives):
            card = QRectF(34, 34 + idx * 108, w * 0.42, 92)
            p.setBrush(QColor(22, 34, 68, 235) if picked else QColor(15, 22, 44, 180))
            p.setPen(QPen(QColor("#34D399") if picked else QColor("#475569"), 2.0 if picked else 1.2))
            p.drawRoundedRect(card, 12, 12)
            p.setFont(QFont("Segoe UI", 10, QFont.Bold))
            p.setPen(QColor("#FFFFFF") if picked else QColor("#94A3B8"))
            p.drawText(QRectF(card.left() + 14, card.top() + 12, card.width() - 28, 22), Qt.AlignLeft, name)
            bar = QRectF(card.left() + 14, card.top() + 42, card.width() - 28, 12)
            p.setBrush(QColor("#0F172A"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(bar, 6, 6)
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * used, bar.height()), 6, 6)
            p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
            p.setPen(QColor(col))
            p.drawText(QRectF(card.left() + 14, card.top() + 62, card.width() - 28, 18), Qt.AlignLeft, note)

        # Right: 3 Local AI Model Download Packs streaming at 10x speed
        packs = ("Qwen3-VL 4B  (Director + QA)", "Z-Image-Turbo 6B  (Video Art)", "ACE-Step 1.5  (Local Music)")
        for idx, name in enumerate(packs):
            pr = _ease_out((t - idx * 0.85) / 2.2)
            done = pr >= 0.99
            box = QRectF(w * 0.51, 34 + idx * 74, w * 0.44, 60)
            p.setBrush(QColor(18, 28, 56, 230))
            p.setPen(QPen(QColor("#7CEFE0") if done else QColor("#6047DB"), 1.4))
            p.drawRoundedRect(box, 10, 10)
            p.setFont(QFont("Segoe UI", 10, QFont.Bold))
            p.setPen(QColor("#F8FAFC"))
            p.drawText(QRectF(box.left() + 12, box.top() + 8, box.width() - 96, 20), Qt.AlignLeft, name)
            p.setFont(QFont("Segoe UI", 9, QFont.Bold))
            p.setPen(QColor("#34D399") if done else QColor("#7CEFE0"))
            p.drawText(QRectF(box.right() - 88, box.top() + 8, 76, 20), Qt.AlignRight,
                       "● Ready" if done else f"{int(pr * 100)}%")
            bar = QRectF(box.left() + 12, box.top() + 36, box.width() - 24, 10)
            p.setBrush(QColor("#0F172A"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(bar, 5, 5)
            p.setBrush(QColor("#10B981") if done else QColor("#7C65F5"))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * pr, bar.height()), 5, 5)

    # ── Scene 7: One-Click Create Everything Celebration ───────────────────────
    def _draw_scene_go(self, p, w, h, t):
        # Center glowing primary CTA button
        btn = QRectF(w * 0.25, 56, w * 0.50, 62)
        clicked = 1.6 <= t <= 2.0
        scale_pad = 3.0 if clicked else 0.0
        bdraw = btn.adjusted(scale_pad, scale_pad, -scale_pad, -scale_pad)

        grad = QLinearGradient(bdraw.left(), bdraw.top(), bdraw.right(), bdraw.bottom())
        grad.setColorAt(0.0, QColor("#6047DB"))
        grad.setColorAt(1.0, QColor("#7C65F5"))
        p.setBrush(grad)
        p.setPen(QPen(QColor("#C4B5FD"), 2.0))
        p.drawRoundedRect(bdraw, 16, 16)
        p.setFont(QFont("Segoe UI", 15, QFont.Bold))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(bdraw, Qt.AlignCenter, "Create + publish to YouTube")

        # Animated cursor gliding in and clicking button
        cp = _ease_in_out(min(1.0, t / 1.5))
        cx = w * 0.14 + (btn.center().x() + 26 - w * 0.14) * cp
        cy = 148 + (btn.center().y() + 6 - 148) * cp
        _draw_cursor(p, cx, cy, clicking=clicked)

        # Celebratory particle burst right after click!
        if 1.7 <= t <= 3.6:
            bp = (t - 1.7) / 1.9
            for k in range(14):
                ang = (k / 14.0) * math.tau
                dist = 24 + bp * 125
                px = btn.center().x() + math.cos(ang) * dist
                py = btn.center().y() + math.sin(ang) * dist * 0.55
                p.setPen(Qt.NoPen)
                col = QColor("#7CEFE0" if k % 2 == 0 else "#FACC15")
                col.setAlpha(int(240 * (1.0 - bp)))
                p.setBrush(col)
                p.drawEllipse(QPointF(px, py), 4.2 * (1.0 - 0.5 * bp), 4.2 * (1.0 - 0.5 * bp))

        # 4 Output Badges illuminating in sequence along the bottom
        outputs = ("M4B Audiobook", "MP3 + Captions", "1080p Study MP4", "YouTube Playlist")
        card_w = (w - 92) / 4.0
        for idx, txt in enumerate(outputs):
            op = _ease_out((t - (2.0 + idx * 0.4)) / 0.45) if t >= 2.0 else 0.0
            r = QRectF(32 + idx * (card_w + 10), h - 86, card_w, 54)
            p.setOpacity(self._fade * (0.28 + 0.72 * op))
            p.setBrush(QColor(16, 185, 129, 44) if op > 0.5 else QColor(18, 28, 56, 200))
            p.setPen(QPen(QColor("#34D399") if op > 0.5 else QColor("#475569"), 1.5))
            p.drawRoundedRect(r, 11, 11)
            p.setFont(QFont("Segoe UI", 10, QFont.Bold))
            p.setPen(QColor("#ECFDF5") if op > 0.5 else QColor("#94A3B8"))
            p.drawText(r, Qt.AlignCenter, f"✓  {txt}" if op > 0.5 else txt)
        p.setOpacity(self._fade)


class TutorialDialog(QDialog):
    """Idiot-proof 8-step animated interactive tutorial with instant Skip & permanent Disable."""

    def __init__(self, studio=None, start_step=0):
        super().__init__(studio)
        self.studio = studio
        self.launch_spotlight = False
        self.setWindowTitle("AudiobookFromPDF  ·  Quick Animated Guide")
        self.resize(840, 630)
        self.setMinimumSize(740, 580)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(10)

        # Always-visible header with instant 1-click Skip!
        self.step_tag = QLabel("ANIMATED GUIDE  ·  STEP 1 OF 8")
        self.step_tag.setObjectName("Tag")
        self.skip_top_btn = QPushButton("Skip tutorial (Esc)")
        self.skip_top_btn.setObjectName("Quiet")
        self.skip_top_btn.clicked.connect(self._skip_now)
        top = QHBoxLayout()
        top.addWidget(self.step_tag)
        top.addStretch()
        top.addWidget(self.skip_top_btn)
        outer.addLayout(top)

        # Clickable 8-step jump bar
        pills = QHBoxLayout()
        pills.setSpacing(5)
        self.step_btns = []
        for idx, sc in enumerate(SCENES):
            b = QPushButton(sc["short"])
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, i=idx: self.go_step(i))
            self.step_btns.append(b)
            pills.addWidget(b)
        outer.addLayout(pills)

        # 60 FPS Animated Stage + Pause/Replay controls
        self.stage = _TutorialStage(self)
        outer.addWidget(self.stage)

        # Plain-English Explanation Card
        card = QFrame()
        card.setObjectName("Paper")
        c = QVBoxLayout(card)
        c.setContentsMargins(18, 14, 18, 14)
        c.setSpacing(7)

        title_row = QHBoxLayout()
        self.title_lbl = QLabel("")
        self.title_lbl.setObjectName("Title")
        self.title_lbl.setWordWrap(True)
        self.pause_btn = QPushButton("⏸ Pause motion")
        self.pause_btn.setObjectName("Quiet")
        self.pause_btn.clicked.connect(self._toggle_pause)
        title_row.addWidget(self.title_lbl, 1)
        title_row.addWidget(self.pause_btn)
        c.addLayout(title_row)

        self.body_lbl = QLabel("")
        self.body_lbl.setWordWrap(True)
        c.addWidget(self.body_lbl)

        self.tip_lbl = QLabel("")
        self.tip_lbl.setObjectName("Mint")
        self.tip_lbl.setWordWrap(True)
        c.addWidget(self.tip_lbl)
        outer.addWidget(card, 1)

        # Always-visible bottom controls: Don't show again + Back / Next / Spotlight Tour
        self.disable_chk = QCheckBox("Don't show this tutorial automatically on startup")
        self.disable_chk.setChecked(is_disabled())
        self.disable_chk.toggled.connect(lambda checked: set_disabled(checked))

        self.back_btn = QPushButton("← Back")
        self.back_btn.clicked.connect(lambda: self.go_step(self.stage.scene_index - 1))
        self.next_btn = QPushButton("Next →")
        self.next_btn.setObjectName("Primary")
        self.next_btn.clicked.connect(lambda: self.go_step(self.stage.scene_index + 1))

        self.spotlight_btn = QPushButton("✦ Live Button Tour")
        self.spotlight_btn.setObjectName("Quiet")
        self.spotlight_btn.setToolTip("Highlight the actual buttons right on your main window step by step.")
        self.spotlight_btn.clicked.connect(self._start_spotlight)

        self.finish_btn = QPushButton("Start Using App")
        self.finish_btn.setObjectName("Primary")
        self.finish_btn.clicked.connect(self._finish_now)

        bot = QHBoxLayout()
        bot.setSpacing(8)
        bot.addWidget(self.disable_chk)
        bot.addStretch()
        bot.addWidget(self.back_btn)
        bot.addWidget(self.spotlight_btn)
        bot.addWidget(self.next_btn)
        bot.addWidget(self.finish_btn)
        outer.addLayout(bot)

        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)

        self.go_step(start_step)

    def go_step(self, index):
        idx = max(0, min(len(SCENES) - 1, int(index)))
        sc = SCENES[idx]
        self.stage.set_scene(idx)
        self.step_tag.setText(f"ANIMATED GUIDE  ·  STEP {idx + 1} OF {len(SCENES)}")
        self.title_lbl.setText(sc["title"])
        self.body_lbl.setText(sc["body"])
        self.tip_lbl.setText(sc["tip"])
        for i, b in enumerate(self.step_btns):
            b.blockSignals(True)
            b.setChecked(i == idx)
            b.blockSignals(False)
        self.back_btn.setEnabled(idx > 0)
        is_last = idx == len(SCENES) - 1
        self.next_btn.setVisible(not is_last)
        self.finish_btn.setVisible(is_last)
        self.spotlight_btn.setVisible(self.studio is not None)

    def _toggle_pause(self):
        paused = self.stage.toggle_pause()
        self.pause_btn.setText("▶ Play motion" if paused else "⏸ Pause motion")

    def _skip_now(self):
        save_state(skipped=True, disabled=self.disable_chk.isChecked())
        self.stage.stop()
        self.reject()

    def _finish_now(self):
        save_state(completed=True, disabled=self.disable_chk.isChecked())
        self.stage.stop()
        self.accept()

    def _start_spotlight(self):
        save_state(completed=True, disabled=self.disable_chk.isChecked())
        self.launch_spotlight = True
        self.stage.stop()
        self.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._skip_now()
            return
        if event.key() in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter):
            if self.stage.scene_index < len(SCENES) - 1:
                self.go_step(self.stage.scene_index + 1)
            else:
                self._finish_now()
            return
        if event.key() == Qt.Key_Left and self.stage.scene_index > 0:
            self.go_step(self.stage.scene_index - 1)
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self.stage.stop()
        super().closeEvent(event)


class SpotlightOverlay(QWidget):
    """Animated translucent spotlight tour highlighting real widgets directly inside Studio."""

    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.steps = self._collect_steps()
        self.index = 0
        self._pulse = 0.0
        self._hole = QRectF(40, 40, 120, 44)

        self.setGeometry(studio.rect())
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.StrongFocus)
        studio.installEventFilter(self)

        # Floating white coach-mark card
        self.card = QFrame(self)
        self.card.setObjectName("Paper")
        self.card.setFixedWidth(360)
        self.card.setStyleSheet(
            "QFrame#Paper { background: #FFFFFF; border: 2px solid #6047DB; border-radius: 16px; }"
        )
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        self.step_lbl = QLabel("")
        self.step_lbl.setObjectName("Tag")
        skip_btn = QPushButton("Skip tour")
        skip_btn.setObjectName("Quiet")
        skip_btn.clicked.connect(self.finish_tour)
        top = QHBoxLayout()
        top.addWidget(self.step_lbl)
        top.addStretch()
        top.addWidget(skip_btn)
        lay.addLayout(top)

        self.title_lbl = QLabel("")
        self.title_lbl.setObjectName("Title")
        self.title_lbl.setWordWrap(True)
        self.desc_lbl = QLabel("")
        self.desc_lbl.setWordWrap(True)
        lay.addWidget(self.title_lbl)
        lay.addWidget(self.desc_lbl)

        self.disable_chk = QCheckBox("Don't show tutorial on startup")
        self.disable_chk.setChecked(is_disabled())
        self.disable_chk.toggled.connect(lambda checked: set_disabled(checked))
        lay.addWidget(self.disable_chk)

        self.back_btn = QPushButton("← Back")
        self.back_btn.clicked.connect(lambda: self.go(self.index - 1))
        self.next_btn = QPushButton("Next →")
        self.next_btn.setObjectName("Primary")
        self.next_btn.clicked.connect(self._advance)
        nav = QHBoxLayout()
        nav.addWidget(self.back_btn)
        nav.addStretch()
        nav.addWidget(self.next_btn)
        lay.addLayout(nav)

        # Smooth animated hole glide between widgets
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(320)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_hole_anim)

        # Gentle focus halo pulse
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(24)
        self._pulse_timer.timeout.connect(self._on_pulse)
        self._pulse_timer.start()

        if self.steps:
            self._hole = self._target_rect(self.steps[0][0])
            self.go(0, animate=False)

    def _collect_steps(self):
        s = self.studio
        candidates = []
        if s.book is None:
            candidates = [
                (s.open_button, "1. Open or drop any PDF",
                 "Click Open PDF (or simply drag a PDF onto the center of the window) to load your first book."),
                (s.setup_button, "2. Models & storage",
                 "Pick which drive holds your books and AI models, and download optional GPU models with pause/resume."),
                (s.tutorial_button, "3. Replay or disable anytime",
                 "Click Tutorial anytime (or press Ctrl+H) to replay this guide or launch the Live Button Tour again."),
            ]
        else:
            candidates = [
                (s.list, "1. Pick chapters to narrate",
                 "Check any chapters you want. Chapters already live on YouTube show a green ✓ YT badge — click 'Unpublished' to select the rest."),
                (s.terms_button, "2. Fix any tricky pronunciation",
                 "Highlight any word in the script and click Pronunciations to test and apply a correction across the entire book."),
                (s.music_button, "3. Automatic local background music",
                 "Turn on ACE-Step 1.5 (GPU) or Ambient Synth (CPU) music that automatically ducks under speech so words stay clear."),
                (s.video_button, "4. YouTube videos & auto-publish",
                 "Generate 1080p study videos with synced PDF diagrams, local AI study notes & thumbnails, and publish straight to your playlist."),
                (s.setup_button, "5. Models & storage",
                 "Download local AI models to any drive, keep C: clear, or move your library later with byte verification."),
                (s.create, "6. One click builds it all!",
                 "Click here to render your audiobook (plus YouTube video & channel publish when Auto modes are enabled)."),
            ]
        return [(w, t, d) for w, t, d in candidates if w is not None and w.isVisible()]

    def _target_rect(self, widget):
        tl = widget.mapTo(self.studio, widget.rect().topLeft())
        return QRectF(tl.x() - 7, tl.y() - 7, widget.width() + 14, widget.height() + 14)

    def go(self, idx, animate=True):
        if not self.steps:
            self.finish_tour()
            return
        self.index = max(0, min(len(self.steps) - 1, int(idx)))
        widget, title, desc = self.steps[self.index]
        self.step_lbl.setText(f"LIVE BUTTON TOUR  ·  {self.index + 1} OF {len(self.steps)}")
        self.title_lbl.setText(title)
        self.desc_lbl.setText(desc)
        self.back_btn.setEnabled(self.index > 0)
        self.next_btn.setText("Got it! ✓" if self.index == len(self.steps) - 1 else "Next →")
        self.card.adjustSize()

        dest = self._target_rect(widget)
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._hole)
            self._anim.setEndValue(dest)
            self._anim.start()
        else:
            self._hole = dest
            self._place_card()
            self.update()

    def _advance(self):
        if self.index < len(self.steps) - 1:
            self.go(self.index + 1)
        else:
            self.finish_tour()

    def _on_hole_anim(self, val):
        self._hole = val
        self._place_card()
        self.update()

    def _on_pulse(self):
        self._pulse = (self._pulse + 0.09) % math.tau
        self.update()

    def _place_card(self):
        cw, ch = self.card.width(), self.card.sizeHint().height()
        sw, sh = self.width(), self.height()
        h = self._hole
        gap = 16
        # Prefer below, then above, then right, then left — clamped cleanly inside window!
        if h.bottom() + gap + ch <= sh - 16:
            x = h.center().x() - cw / 2
            y = h.bottom() + gap
        elif h.top() - gap - ch >= 16:
            x = h.center().x() - cw / 2
            y = h.top() - gap - ch
        elif h.right() + gap + cw <= sw - 16:
            x = h.right() + gap
            y = h.center().y() - ch / 2
        else:
            x = h.left() - gap - cw
            y = h.center().y() - ch / 2
        x = max(16, min(sw - cw - 16, int(x)))
        y = max(16, min(sh - ch - 16, int(y)))
        self.card.move(x, y)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        outer = QPainterPath()
        outer.addRect(QRectF(self.rect()))
        cut = QPainterPath()
        cut.addRoundedRect(self._hole, 12, 12)
        scrim = outer.subtracted(cut)
        p.fillPath(scrim, QColor(11, 17, 33, 168))

        # Pulsing cyan/indigo focus ring around the spotlighted real button
        glow = 2.0 + 2.5 * (0.5 + 0.5 * math.sin(self._pulse))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(124, 239, 224, 230), 2.5))
        p.drawRoundedRect(self._hole.adjusted(-glow, -glow, glow, glow), 14, 14)
        p.setPen(QPen(QColor(143, 123, 255, 220), 2.0))
        p.drawRoundedRect(self._hole, 12, 12)
        p.end()

    def finish_tour(self):
        save_state(completed=True, disabled=self.disable_chk.isChecked())
        self._pulse_timer.stop()
        self._anim.stop()
        self.studio.removeEventFilter(self)
        self.hide()
        self.deleteLater()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.finish_tour()
            return
        if event.key() in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter):
            self._advance()
            return
        if event.key() == Qt.Key_Left and self.index > 0:
            self.go(self.index - 1)
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.studio and event.type() == QEvent.Resize:
            self.setGeometry(self.studio.rect())
            if self.steps:
                self._hole = self._target_rect(self.steps[self.index][0])
                self._place_card()
        return super().eventFilter(watched, event)

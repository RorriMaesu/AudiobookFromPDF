"""YouTube Channel Sign-In, AI Metadata Editor, 4-Card Vision Thumbnail Picker & Publisher Tab."""
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import storage
from storage import read
import video
import youtube_auth
import youtube_publish
from window import button, label, line, paper


class _SignInThread(QThread):
    status = Signal(str)
    finished_auth = Signal(bool, object, str)

    def __init__(self):
        super().__init__()
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            ch = youtube_auth.sign_in(
                progress=lambda m: self.status.emit(m),
                cancelled=lambda: self._cancelled,
            )
            self.finished_auth.emit(True, ch, "")
        except Exception as exc:
            self.finished_auth.emit(False, None, str(exc))


class _PlaylistsThread(QThread):
    loaded = Signal(list, str)

    def run(self):
        try:
            pls = youtube_auth.list_playlists()
            self.loaded.emit(pls, "")
        except Exception as exc:
            self.loaded.emit([], str(exc))


def _copy_with_feedback(btn, text):
    QGuiApplication.clipboard().setText(text)
    orig = btn.text()
    btn.setText("Copied!")
    QTimer.singleShot(1400, lambda: btn.setText(orig))


class OAuthGuideDialog(QDialog):
    """Non-technical 5-step interactive YouTube setup wizard with deep links & Downloads auto-detect."""

    _STEPS = (
        "1. Free Project",
        "2. Enable API",
        "3. Channel Email",
        "4. Key File",
        "5. Connect",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.imported = False
        self.start_sign_in_after = False
        self._detected_json = None
        self.setAcceptDrops(True)
        self.setWindowTitle("Guided YouTube Channel Setup")
        self.resize(780, 580)
        self.setMinimumSize(720, 530)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(10)
        outer.addLayout(line(label("Set up YouTube publishing (2 minutes)", "Large"), None, label("100% FREE · DPAPI ENCRYPTED", "Tag")))

        # Clickable 5-step progress pill bar
        pills = QHBoxLayout()
        pills.setSpacing(6)
        self.step_btns = []
        for idx, title in enumerate(self._STEPS):
            b = button(title, lambda _=False, i=idx: self.go_step(i))
            b.setCheckable(True)
            self.step_btns.append(b)
            pills.addWidget(b)
        outer.addLayout(pills)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_step1_project())
        self.pages.addWidget(self._build_step2_api())
        self.pages.addWidget(self._build_step3_audience())
        self.pages.addWidget(self._build_step4_import())
        self.pages.addWidget(self._build_step5_ready())
        outer.addWidget(self.pages, 1)

        # Global client status strip
        self.client_status = label("", "Mint")
        self.client_status.setWordWrap(True)
        outer.addWidget(self.client_status)

        # Footer navigation
        self.back_btn = button("← Back", lambda: self.go_step(self.pages.currentIndex() - 1))
        self.next_btn = button("Next step →", lambda: self.go_step(self.pages.currentIndex() + 1), "Primary")
        self.connect_btn = button("Sign in with YouTube →", self._finish_and_sign_in, "Primary")
        self.connect_btn.hide()
        self.done_btn = button("Done", self.accept)
        outer.addLayout(line(self.back_btn, None, self.done_btn, self.next_btn, self.connect_btn))

        # Background watcher automatically spots client_secret*.json as soon as user downloads it!
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(1500)
        self._watch_timer.timeout.connect(self._scan_downloads)
        self._watch_timer.start()

        self._refresh_client_status()
        self._scan_downloads()
        # Start on Step 5 if already configured, else Step 1
        self.go_step(4 if youtube_auth.load_oauth_client() else 0)

    def _build_step1_project(self):
        card, c = paper(16)
        c.addWidget(label("Step 1 of 5  ·  Create a free Google Cloud project", "Title"))
        intro = label(
            "Google requires each creator to have a free personal YouTube API key so AudiobookFromPDF can "
            "upload directly from your PC without monthly subscriptions or middleman servers.\n\n"
            "• Click the button below to open Google's New Project page (sign in with any Google account).\n"
            "• Type AudiobookFromPDF as the Project Name and click Create.\n"
            "• Wait ~10 seconds until the top bar switches to AudiobookFromPDF."
        )
        intro.setWordWrap(True)
        c.addWidget(intro)

        copy_name = button("Copy 'AudiobookFromPDF'", lambda: _copy_with_feedback(copy_name, "AudiobookFromPDF"), "Quiet")
        open_proj = button(
            "Open Google 'New Project' Page ↗",
            lambda: QDesktopServices.openUrl(QUrl("https://console.cloud.google.com/projectcreate")),
            "Primary",
        )
        c.addLayout(line(open_proj, copy_name, None))

        tip = label(
            "Good to know: YouTube Data API v3 is 100% free (there are no paid charges). "
            "If Google asks you to pick a billing account because you already have one, you can select it to create the "
            "project and optionally unlink billing afterward.",
            "Hint",
        )
        tip.setWordWrap(True)
        c.addWidget(tip)
        c.addStretch()
        return card

    def _build_step2_api(self):
        card, c = paper(16)
        c.addWidget(label("Step 2 of 5  ·  Turn on YouTube Data API v3", "Title"))
        intro = label(
            "Now give your new AudiobookFromPDF project permission to talk to YouTube:\n\n"
            "1. Click the button below to open the YouTube Data API v3 page.\n"
            "2. Check the top-left dropdown to confirm AudiobookFromPDF is selected.\n"
            "3. Click the blue Enable button and wait a few seconds until it finishes."
        )
        intro.setWordWrap(True)
        c.addWidget(intro)

        open_api = button(
            "Open YouTube Data API v3 Page ↗",
            lambda: QDesktopServices.openUrl(QUrl("https://console.cloud.google.com/apis/library/youtube.googleapis.com")),
            "Primary",
        )
        c.addLayout(line(open_api, None))
        c.addStretch()
        return card

    def _build_step3_audience(self):
        card, c = paper(16)
        c.addWidget(label("Step 3 of 5  ·  Add your YouTube channel's email", "Title"))
        intro = label(
            "Tell Google which email address is allowed to upload through your private key:\n\n"
            "1. Click 'Open Google Auth Setup' → click Get Started.\n"
            "2. Set App name to AudiobookFromPDF, pick External audience, enter your email, agree to policy, and click Create.\n"
            "3. Click 'Open Test Users Page' → under Test users, click + Add users and add the EXACT Gmail address "
            "that owns your YouTube channel (especially important if your channel uses a different Gmail!) → click Save."
        )
        intro.setWordWrap(True)
        c.addWidget(intro)

        copy_app = button("Copy 'AudiobookFromPDF'", lambda: _copy_with_feedback(copy_app, "AudiobookFromPDF"), "Quiet")
        open_auth = button(
            "1. Open Google Auth Setup ↗",
            lambda: QDesktopServices.openUrl(QUrl("https://console.cloud.google.com/auth/overview")),
            "Primary",
        )
        open_aud = button(
            "2. Open Test Users Page ↗",
            lambda: QDesktopServices.openUrl(QUrl("https://console.cloud.google.com/auth/audience")),
            "Quiet",
        )
        c.addLayout(line(open_auth, open_aud, copy_app, None))

        tip = label(
            "Why this matters: While your personal project is in 'Testing' mode, Google blocks any Gmail address that "
            "isn't listed under Test users. Adding your YouTube channel's Gmail here prevents 'Error 403: access_denied'.",
            "Hint",
        )
        tip.setWordWrap(True)
        c.addWidget(tip)
        c.addStretch()
        return card

    def _build_step4_import(self):
        card, c = paper(14)
        c.addWidget(label("Step 4 of 5  ·  Download & auto-import your Desktop key", "Title"))
        intro = label(
            "1. Click 'Open Clients Page' → click + Create client → Application type: Desktop app → Name: AudiobookFromPDF Desktop → Create.\n"
            "2. Click Download JSON right away in the popup! (Tip: Google hides secrets once you close the popup; if you missed it, click the client → (i) Additional information → + Add secret → Download JSON.)\n"
            "3. Come right back here — AudiobookFromPDF automatically watches your Downloads folder, or drop the file onto this window."
        )
        intro.setWordWrap(True)
        c.addWidget(intro)

        open_cl = button(
            "Open Clients Page ↗",
            lambda: QDesktopServices.openUrl(QUrl("https://console.cloud.google.com/auth/clients")),
            "Primary",
        )
        copy_cl = button("Copy 'AudiobookFromPDF Desktop'", lambda: _copy_with_feedback(copy_cl, "AudiobookFromPDF Desktop"), "Quiet")
        c.addLayout(line(open_cl, copy_cl, None))

        # Auto-detect banner for Downloads folder
        self.detect_box = QFrame()
        self.detect_box.setObjectName("DetectBox")
        self.detect_box.setStyleSheet(
            "QFrame#DetectBox { background: #ECFDF5; border: 1px solid #6EE7B7; border-radius: 10px; }"
        )
        dl_lay = QVBoxLayout(self.detect_box)
        dl_lay.setContentsMargins(12, 10, 12, 10)
        dl_lay.setSpacing(6)
        self.detect_lbl = label("", "Mint")
        self.detect_lbl.setWordWrap(True)
        self.delete_plain = QCheckBox("Delete plaintext file from Downloads after encrypting")
        self.delete_plain.setChecked(True)
        self.auto_import_btn = button("✦ Import && Encrypt Now", self._import_detected, "Primary")
        dl_lay.addWidget(self.detect_lbl)
        dl_lay.addLayout(line(self.delete_plain, None, self.auto_import_btn))
        self.detect_box.hide()
        c.addWidget(self.detect_box)

        browse_btn = button("Browse JSON…", self._import_json, "Quiet")
        rescan_btn = button("Scan Downloads", self._scan_downloads, "Quiet")
        self.paste_toggle = button("Paste ID && Secret ▾", self._toggle_paste_box, "Quiet")
        clear_btn = button("Clear key", self._clear_client)
        c.addLayout(line(browse_btn, rescan_btn, self.paste_toggle, None, clear_btn))

        # Optional manual paste fallback
        self.paste_box = QWidget()
        pl = QGridLayout(self.paste_box)
        pl.setContentsMargins(0, 4, 0, 0)
        pl.setHorizontalSpacing(8)
        pl.setVerticalSpacing(6)
        self.cid_input = QLineEdit()
        self.cid_input.setPlaceholderText("123456789-xxxx.apps.googleusercontent.com")
        self.csec_input = QLineEdit()
        self.csec_input.setPlaceholderText("GOCSPX-…")
        self.csec_input.setEchoMode(QLineEdit.Password)
        save_paste = button("Save && Encrypt", self._save_pasted, "Primary")
        pl.addWidget(label("Client ID"), 0, 0)
        pl.addWidget(self.cid_input, 0, 1)
        pl.addWidget(label("Client Secret"), 1, 0)
        pl.addLayout(line((self.csec_input, 1), save_paste), 1, 1)
        pl.setColumnStretch(1, 1)
        self.paste_box.hide()
        c.addWidget(self.paste_box)
        c.addStretch()
        return card

    def _build_step5_ready(self):
        card, c = paper(16)
        c.addWidget(label("Step 5 of 5  ·  Quick YouTube Studio check & Sign In", "Title"))
        intro = label(
            "You're ready to sign in! Before uploading your first full-length chapter, keep two YouTube rules in mind:\n\n"
            "1. Videos over 15 minutes & Custom AI Thumbnails: Make sure your YouTube channel has completed "
            "YouTube's free one-time phone verification under YouTube Studio → Settings → Channel → Feature eligibility → Intermediate features.\n\n"
            "2. Private vs Public uploads: New personal Google Cloud projects upload videos as Private at first "
            "(with your full 1080p video, AI thumbnail, title, description, chapters, captions & playlist attached!). "
            "You can flip Private → Public in 1 click inside YouTube Studio, or submit Google's free YouTube API Audit "
            "whenever you want 100% hands-free Public publishing."
        )
        intro.setWordWrap(True)
        c.addWidget(intro)

        yt_studio = button(
            "Open YouTube Studio ↗",
            lambda: QDesktopServices.openUrl(QUrl("https://studio.youtube.com/")),
            "Quiet",
        )
        audit_info = button(
            "Free YouTube Audit Info ↗",
            lambda: QDesktopServices.openUrl(QUrl("https://support.google.com/youtube/contact/yt_api_form")),
            "Quiet",
        )
        c.addLayout(line(yt_studio, audit_info, None))
        c.addStretch()
        return card

    def go_step(self, index):
        idx = max(0, min(self.pages.count() - 1, int(index)))
        self.pages.setCurrentIndex(idx)
        for i, b in enumerate(self.step_btns):
            b.blockSignals(True)
            b.setChecked(i == idx)
            b.blockSignals(False)
        self.back_btn.setEnabled(idx > 0)
        is_last = idx == self.pages.count() - 1
        self.next_btn.setVisible(not is_last)
        has_client = bool(youtube_auth.load_oauth_client())
        self.connect_btn.setVisible(is_last and has_client)
        self.done_btn.setVisible(not (is_last and has_client))

    def _toggle_paste_box(self):
        show = self.paste_box.isHidden()
        self.paste_box.setVisible(show)
        self.paste_toggle.setText("Hide paste ▴" if show else "Paste ID && Secret ▾")

    def _scan_downloads(self):
        found = youtube_auth.find_latest_downloaded_client_json()
        self._detected_json = found
        if found:
            self.detect_lbl.setText(f"✦  Auto-detected in {found.parent.name}: {found.name}")
            self.detect_box.show()
        else:
            self.detect_box.hide()

    def _import_path(self, path, delete_source=False):
        try:
            youtube_auth.import_client_secret(path)
            if delete_source:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass
            self.imported = True
            self._refresh_client_status()
            self._scan_downloads()
            self.go_step(4)
        except Exception as exc:
            QMessageBox.warning(self, "Could not import OAuth JSON", str(exc))

    def _import_detected(self):
        if self._detected_json and Path(self._detected_json).is_file():
            self._import_path(self._detected_json, delete_source=self.delete_plain.isChecked())

    def _import_json(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Google OAuth Desktop client JSON", str(Path.home() / "Downloads"), "JSON files (*.json)"
        )
        if path:
            self._import_path(path, delete_source=False)

    def _save_pasted(self):
        try:
            youtube_auth.import_client_id_and_secret(self.cid_input.text(), self.csec_input.text())
            self.cid_input.clear()
            self.csec_input.clear()
            self.imported = True
            self._refresh_client_status()
            self.go_step(4)
        except Exception as exc:
            QMessageBox.warning(self, "Could not save Client ID & Secret", str(exc))

    def _clear_client(self):
        youtube_auth.clear_custom_client()
        self._refresh_client_status()

    def _refresh_client_status(self):
        cl = youtube_auth.load_oauth_client()
        if cl:
            self.client_status.setObjectName("Mint")
            self.client_status.setText(f"●  Desktop OAuth key encrypted with Windows DPAPI ({cl['client_id'][:26]}…)")
        else:
            self.client_status.setObjectName("Hint")
            self.client_status.setText("○  Waiting for Desktop OAuth key file (Step 4 — drag & drop or auto-detect from Downloads).")
        self.client_status.style().polish(self.client_status)
        self.go_step(self.pages.currentIndex())

    def _finish_and_sign_in(self):
        self.start_sign_in_after = True
        self.accept()

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if urls and any(u.toLocalFile().lower().endswith(".json") for u in urls):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for u in event.mimeData().urls():
            p = u.toLocalFile()
            if p.lower().endswith(".json"):
                self._import_path(p, delete_source=False)
                break

    def closeEvent(self, event):
        self._watch_timer.stop()
        super().closeEvent(event)


class _ThumbCard(QFrame):
    clicked = Signal(str)

    def __init__(self, cand, is_winner=False, parent=None):
        super().__init__(parent)
        self.cand_id = cand["id"]
        self.cand_image = cand["image"]
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedWidth(164)
        self.setToolTip(
            f"{cand['name']}  ·  Score {cand.get('score', 0):.1f}/10\n"
            f"Mobile readability: {cand.get('mobile_legibility', '?')}/10  ·  "
            f"Visual appeal: {cand.get('visual_appeal', '?')}/10\n\n"
            f"{cand.get('verdict', '')}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        self.img_lbl = QLabel()
        self.img_lbl.setFixedSize(150, 84)
        self.img_lbl.setAlignment(Qt.AlignCenter)
        pix = QPixmap(cand["image"])
        if not pix.isNull():
            self.img_lbl.setPixmap(pix.scaled(150, 84, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(self.img_lbl)

        title = QLabel(cand["name"])
        title.setStyleSheet("font-size: 11px; font-weight: 700; color: #1E1B4B;")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)

        badge_txt = f"★ {cand.get('score', 0):.1f}/10 AI Pick" if is_winner else f"{cand.get('score', 0):.1f}/10"
        self.score_lbl = QLabel(badge_txt)
        self.score_lbl.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #5B21B6;" if is_winner
            else "font-size: 10px; color: #64748B;"
        )
        self.score_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.score_lbl)
        self.set_selected(is_winner)

    def set_selected(self, selected):
        if selected:
            self.setStyleSheet(
                "_ThumbCard { background: #F5F3FF; border: 2px solid #6D28D9; border-radius: 10px; }"
            )
        else:
            self.setStyleSheet(
                "_ThumbCard { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; }"
            )

    def mousePressEvent(self, event):
        self.clicked.emit(self.cand_id)
        super().mousePressEvent(event)


class ChannelPublishTab(QWidget):
    """Tab 2 inside YouTube Video Studio: YouTube sign-in, AI copywriter, 4-card thumbnail picker & uploader."""

    def __init__(self, dialog, studio):
        super().__init__(dialog)
        self.dialog = dialog
        self.studio = studio
        self.pub_cfg = youtube_publish.defaults(studio.prefs)
        self.package = None
        self.thumb_cards = {}
        self.selected_thumb_id = ""
        self.selected_thumb_path = ""
        self.sign_in_thread = None
        self.pl_thread = None
        self.last_upload = None

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 6, 0, 0)
        root_layout.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body_host = QWidget()
        body_host.setObjectName("ScrollBody")
        body = QVBoxLayout(body_host)
        body.setContentsMargins(4, 2, 10, 4)
        body.setSpacing(10)

        # Card 1: YouTube Channel Account
        acc_card, ac = paper(12)
        self.avatar_lbl = QLabel()
        self.avatar_lbl.setFixedSize(42, 42)
        self.avatar_lbl.setAlignment(Qt.AlignCenter)
        self.avatar_lbl.setStyleSheet("background: #EDE9FE; border-radius: 21px; font-weight: 700; color: #5B21B6;")
        self.channel_title = label("Not signed in to YouTube", "Title")
        self.channel_sub = label("Sign in to publish videos, thumbnails, captions, and playlists from inside the app.", "Hint")
        self.channel_sub.setWordWrap(True)

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        info_col.addWidget(self.channel_title)
        info_col.addWidget(self.channel_sub)

        self.oauth_btn = button("Guided setup…", self._open_oauth_guide, "Quiet")
        self.signin_btn = button("Sign in with YouTube", self._start_sign_in, "Primary")
        self.signout_btn = button("Sign out", self._sign_out)
        self.signout_btn.hide()

        acc_row = QHBoxLayout()
        acc_row.setSpacing(10)
        acc_row.addWidget(self.avatar_lbl)
        acc_row.addLayout(info_col, 1)
        acc_row.addWidget(self.oauth_btn)
        acc_row.addWidget(self.signin_btn)
        acc_row.addWidget(self.signout_btn)
        ac.addLayout(acc_row)
        body.addWidget(acc_card)

        # Card 2: Automation, Privacy, Playlist & Compliance
        cfg_card, cc = paper(12)
        self.auto_publish = QCheckBox("Automatically publish to YouTube right after creating a video (Full Auto)")
        self.auto_publish.setChecked(bool(self.pub_cfg.get("auto_publish", False)))
        cc.addWidget(self.auto_publish)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)

        self.privacy = QComboBox()
        self.privacy.addItem("Private (Safe review · works before YouTube Audit)", "private")
        self.privacy.addItem("Unlisted (Share via link)", "unlisted")
        self.privacy.addItem("Public (Immediate · requires YouTube Audit)", "public")
        self.privacy.addItem("Scheduled drip (1 chapter every N days)", "scheduled")
        self.privacy.setCurrentIndex(max(0, self.privacy.findData(self.pub_cfg.get("privacy", "private"))))
        self.privacy.currentIndexChanged.connect(self._toggle_drip)

        self.drip_days = QSpinBox()
        self.drip_days.setRange(1, 30)
        self.drip_days.setValue(int(self.pub_cfg.get("drip_days", 1)))
        self.drip_days.setPrefix("Every ")
        self.drip_days.setSuffix(" day(s)")
        self.drip_hour = QSpinBox()
        self.drip_hour.setRange(0, 23)
        self.drip_hour.setValue(int(self.pub_cfg.get("drip_hour", 9)))
        self.drip_hour.setPrefix("at ")
        self.drip_hour.setSuffix(":00")
        self.drip_wrap = QWidget()
        dw_lay = QHBoxLayout(self.drip_wrap)
        dw_lay.setContentsMargins(0, 0, 0, 0)
        dw_lay.setSpacing(6)
        dw_lay.addWidget(self.drip_days)
        dw_lay.addWidget(self.drip_hour)
        dw_lay.addStretch()

        self.playlist = QComboBox()
        self._populate_default_playlist_options()
        self.refresh_pl_btn = button("Refresh", self._load_playlists, "Quiet")

        self.schedule_lbl = label("Schedule")
        grid.addWidget(label("Visibility"), 0, 0)
        grid.addWidget(self.privacy, 0, 1)
        grid.addWidget(self.schedule_lbl, 1, 0)
        grid.addWidget(self.drip_wrap, 1, 1)
        grid.addWidget(label("Playlist"), 2, 0)
        grid.addLayout(line((self.playlist, 1), self.refresh_pl_btn), 2, 1)
        grid.setColumnStretch(1, 1)
        cc.addLayout(grid)

        self.upload_captions = QCheckBox("Automatically upload synced English closed captions (.srt)")
        self.upload_captions.setChecked(bool(self.pub_cfg.get("upload_captions", True)))
        self.require_qa_pass = QCheckBox("Block upload automatically if Automated QA Report flags FAIL")
        self.require_qa_pass.setChecked(bool(self.pub_cfg.get("require_qa_pass", True)))
        cc.addWidget(self.upload_captions)
        cc.addWidget(self.require_qa_pass)

        self.cc_banner = label("", "Mint")
        self.cc_banner.setWordWrap(True)
        self.cc_banner.hide()
        cc.addWidget(self.cc_banner)
        body.addWidget(cfg_card)

        # Card 3: AI Metadata & 4-Candidate Vision Thumbnail Lab
        ai_card, mc = paper(12)
        self.ai_badge = label("AI Copywriter & Vision Thumbnails", "Title")
        self.ai_badge.setWordWrap(True)
        self.prep_btn = button("✦ Regenerate AI copy && thumbnails", self._run_prepare, "Quiet")
        self.prep_btn.setEnabled(bool(dialog.edition))
        mc.addLayout(line((self.ai_badge, 1), self.prep_btn))

        self.title_picker = QComboBox()
        self.title_picker.setEditable(True)
        self.title_picker.setPlaceholderText("Click 'Generate AI copy & 4 thumbnails' or type a YouTube title…")
        self.title_count = label("0 / 100", "Hint")
        self.title_picker.editTextChanged.connect(self._update_counts)

        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setPlaceholderText("AI-generated YouTube description, study bullets, timestamps, Osteon link & attribution…")
        self.desc_edit.setFixedHeight(108)
        self.desc_edit.textChanged.connect(self._update_counts)
        self.desc_count = label("0 / 5000", "Hint")

        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("AI-generated comma-separated search tags…")

        mgrid = QGridLayout()
        mgrid.setHorizontalSpacing(10)
        mgrid.setVerticalSpacing(6)
        mgrid.addWidget(label("Title"), 0, 0)
        mgrid.addLayout(line((self.title_picker, 1), self.title_count), 0, 1)
        mgrid.addWidget(label("Description"), 1, 0, Qt.AlignTop)
        mgrid.addWidget(self.desc_edit, 1, 1)
        mgrid.addWidget(label(""), 2, 0)
        mgrid.addLayout(line(None, self.desc_count), 2, 1)
        mgrid.addWidget(label("Tags"), 3, 0)
        mgrid.addWidget(self.tags_edit, 3, 1)
        mgrid.setColumnStretch(1, 1)
        mc.addLayout(mgrid)

        self.thumbs_header = label("AI Vision Thumbnail Candidates (click any card to choose):", "Hint")
        mc.addWidget(self.thumbs_header)
        self.thumbs_row = QHBoxLayout()
        self.thumbs_row.setSpacing(8)
        self.thumbs_row.addStretch()
        mc.addLayout(self.thumbs_row)
        body.addWidget(ai_card)

        scroll.setWidget(body_host)
        root_layout.addWidget(scroll, 1)

        # Action bar
        act_card, act = paper(10)
        self.pub_status = label(
            "Sign in and click 'Generate AI copy & 4 thumbnails' or 'Publish to YouTube now'."
            if dialog.edition else
            "Create a YouTube video first, or turn on Full Auto above to render + publish in one click."
        )
        self.pub_status.setWordWrap(True)
        act.addWidget(self.pub_status)

        self.publish_btn = button("Publish to YouTube now", self._run_publish, "Primary")
        self.update_meta_btn = button("Update metadata && thumbnail", self._update_existing, "Quiet")
        self.update_meta_btn.hide()
        self.open_studio_btn = button("Open in YouTube Studio ↗", self._open_studio, "Quiet")
        self.open_studio_btn.hide()
        self.stop_btn = button("Stop", studio.cancel)
        self.stop_btn.hide()

        act.addLayout(line(self.publish_btn, self.update_meta_btn, self.open_studio_btn, self.stop_btn, None))
        root_layout.addWidget(act_card)

        self._toggle_drip()
        self._refresh_account_ui()
        self._load_existing_package()

    def _populate_default_playlist_options(self):
        saved_series = youtube_publish.load_series_playlist(self.studio.root)
        raw_book = ((self.studio.prefs or {}).get("export") or {}).get("title") or (self.studio.book or {}).get("title") or "Book"
        import re
        clean_book = re.split(r"\s+[—–-]\s+Chapter\b", raw_book, maxsplit=1, flags=re.I)[0].strip() or raw_book
        if saved_series and saved_series.get("title"):
            auto_lbl = f"● Series playlist (auto-linked): {saved_series['title']}"
        else:
            auto_lbl = f"Auto-create series playlist on 1st video ({clean_book} — Full Audiobook)"
        self.playlist.clear()
        self.playlist.addItem(auto_lbl, "auto")
        self.playlist.addItem("Do not add to a playlist", "none")

    def _toggle_drip(self):
        vis = self.privacy.currentData() == "scheduled"
        self.schedule_lbl.setVisible(vis)
        self.drip_wrap.setVisible(vis)

    def _update_counts(self):
        tlen = len(self.title_picker.currentText())
        dlen = len(self.desc_edit.toPlainText())
        self.title_count.setText(f"{tlen} / 100")
        self.desc_count.setText(f"{dlen} / 5000")

    def _refresh_account_ui(self):
        ch = youtube_auth.connected_channel()
        cl = youtube_auth.load_oauth_client()
        if ch:
            self.channel_title.setText(f"●  {ch.get('title', 'YouTube Channel')}")
            sub_bits = []
            if ch.get("custom_url"):
                sub_bits.append(ch["custom_url"])
            sub_bits.append(f"{ch.get('video_count', 0)} videos")
            q = youtube_publish.quota_stats()
            sub_bits.append(f"Today: {q['uploads']} upload(s)")
            self.channel_sub.setText("  ·  ".join(sub_bits))
            av = ch.get("avatar_path")
            if av and Path(av).is_file():
                pix = QPixmap(av).scaled(42, 42, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                self.avatar_lbl.setPixmap(pix)
            else:
                self.avatar_lbl.setText((ch.get("title") or "YT")[:2].upper())
            self.signin_btn.setText("Switch channel")
            self.signout_btn.show()
            self.publish_btn.setEnabled(bool(self.dialog.edition))
        else:
            self.avatar_lbl.setPixmap(QPixmap())
            self.avatar_lbl.setText("YT")
            self.channel_title.setText("Not signed in to YouTube")
            if cl:
                self.channel_sub.setText("OAuth client ready — click 'Sign in with YouTube' to connect your channel.")
            else:
                self.channel_sub.setText("Click 'Guided setup…' (2-minute step-by-step wizard) to link your free YouTube API key.")
            self.signin_btn.setText("Sign in with YouTube")
            self.signout_btn.hide()
            self.publish_btn.setEnabled(False)

    def _open_oauth_guide(self):
        dlg = OAuthGuideDialog(self)
        dlg.exec()
        go_sign_in = dlg.start_sign_in_after
        dlg.deleteLater()
        self._refresh_account_ui()
        if go_sign_in and youtube_auth.load_oauth_client():
            self._start_sign_in()

    def _start_sign_in(self):
        if not youtube_auth.load_oauth_client():
            self._open_oauth_guide()
            if not youtube_auth.load_oauth_client():
                return
        self.signin_btn.setEnabled(False)
        self.pub_status.setText("Opening Google sign-in in your browser…")
        self.sign_in_thread = _SignInThread()
        self.sign_in_thread.status.connect(self.pub_status.setText)
        self.sign_in_thread.finished_auth.connect(self._sign_in_done)
        self.sign_in_thread.start()

    def _sign_in_done(self, ok, ch, err):
        self.signin_btn.setEnabled(True)
        if ok and ch:
            self._refresh_account_ui()
            self.pub_status.setText(f"Connected to YouTube channel: {ch.get('title')}. Loading playlists…")
            self._load_playlists()
        else:
            self.pub_status.setText(err or "Sign-in did not complete.")

    def _sign_out(self):
        youtube_auth.sign_out()
        self._refresh_account_ui()
        self.pub_status.setText("Signed out of YouTube and removed local encrypted tokens.")

    def _load_playlists(self):
        if not youtube_auth.connected_channel():
            return
        self.refresh_pl_btn.setEnabled(False)
        self.pl_thread = _PlaylistsThread()
        self.pl_thread.loaded.connect(self._playlists_loaded)
        self.pl_thread.start()

    def _playlists_loaded(self, playlists, err):
        self.refresh_pl_btn.setEnabled(True)
        if err:
            self.pub_status.setText(f"Could not refresh playlists: {err}")
            return
        prev = self.pub_cfg.get("playlist_id") if self.pub_cfg.get("playlist_mode") == "existing" else self.pub_cfg.get("playlist_mode", "auto")
        self._populate_default_playlist_options()
        for pl in playlists:
            self.playlist.addItem(f"{pl['title']} ({pl['item_count']} videos)", f"pl:{pl['id']}")
        idx = self.playlist.findData(f"pl:{prev}") if prev and prev not in ("auto", "none") else self.playlist.findData(prev)
        self.playlist.setCurrentIndex(max(0, idx))
        self.pub_status.setText(f"Loaded {len(playlists)} YouTube playlist(s).")

    def _load_existing_package(self):
        if not self.dialog.edition:
            return
        exp_dir = Path(self.studio.root) / "exports" / self.dialog.edition
        if not exp_dir.is_dir():
            return
        pkgs = sorted(exp_dir.glob("* - Publish-Package.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if pkgs:
            pkg = read(pkgs[0], None)
            if isinstance(pkg, dict):
                self._apply_package(pkg)
        # Check publish ledger for existing upload link
        ledger = youtube_publish.load_ledger(self.studio.root)
        for key, entry in ledger.items():
            if key.startswith(f"{self.dialog.edition}/") and entry.get("video_id"):
                self.last_upload = entry
                self.open_studio_btn.show()
                self.update_meta_btn.show()
                self.pub_status.setText(
                    f"Already uploaded ({entry.get('privacy', 'private')}): {entry.get('watch_url')} — "
                    "edit fields above and click 'Update metadata & thumbnail' anytime."
                )
                break

    def _apply_package(self, pkg):
        self.package = dict(pkg)
        self.title_picker.blockSignals(True)
        self.title_picker.clear()
        for opt in (pkg.get("title_options") or [pkg.get("title", "")]):
            if opt:
                self.title_picker.addItem(opt)
        self.title_picker.setCurrentText(pkg.get("title", ""))
        self.title_picker.blockSignals(False)

        self.desc_edit.setPlainText(pkg.get("description", ""))
        self.tags_edit.setText(", ".join(pkg.get("tags") or []))
        self._update_counts()

        if pkg.get("is_noncommercial"):
            self.cc_banner.setText(
                f"●  {pkg.get('license_name') or 'CC BY-NC-SA 4.0'} detected — required attribution is locked "
                "into the description. Remember to keep monetization OFF on this channel."
            )
            self.cc_banner.show()
        else:
            self.cc_banner.hide()

        # Render 4 clickable AI thumbnail cards
        while self.thumbs_row.count():
            item = self.thumbs_row.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self.thumb_cards.clear()

        thumbs = pkg.get("thumbnails") or {}
        cands = thumbs.get("candidates") or []
        winner_id = pkg.get("selected_thumbnail_id") or thumbs.get("winner_id") or ""
        if cands:
            judge = thumbs.get("judge", "Vision AI")
            self.thumbs_header.setText(f"AI Vision Thumbnail Lab ({judge}) — click any thumbnail to override:")
            for c in cands:
                card = _ThumbCard(c, is_winner=(c["id"] == winner_id), parent=self)
                card.clicked.connect(self._select_thumb)
                self.thumb_cards[c["id"]] = card
                self.thumbs_row.addWidget(card)
            self.thumbs_row.addStretch()
            self._select_thumb(winner_id or cands[0]["id"])

        qa_str = f" · QA {pkg.get('qa_overall')} ({pkg.get('qa_passed')}/{pkg.get('qa_total')})" if pkg.get("qa_total") else ""
        self.ai_badge.setText(f"AI Copy & Thumbnails Ready{qa_str}")

    def _select_thumb(self, cand_id):
        self.selected_thumb_id = cand_id
        for cid, card in self.thumb_cards.items():
            card.set_selected(cid == cand_id)
            if cid == cand_id:
                self.selected_thumb_path = card.cand_image
        if self.package is not None:
            self.package["selected_thumbnail_id"] = cand_id
            self.package["selected_thumbnail"] = self.selected_thumb_path

    def collect_cfg(self):
        pl_data = self.playlist.currentData() or "auto"
        if pl_data.startswith("pl:"):
            pl_mode, pl_id, pl_title = "existing", pl_data[3:], self.playlist.currentText().rsplit(" (", 1)[0]
        else:
            pl_mode, pl_id, pl_title = pl_data, "", ""
        return {
            "auto_publish": self.auto_publish.isChecked(),
            "privacy": self.privacy.currentData() or "private",
            "drip_days": self.drip_days.value(),
            "drip_hour": self.drip_hour.value(),
            "playlist_mode": pl_mode,
            "playlist_id": pl_id,
            "playlist_title": pl_title,
            "upload_captions": self.upload_captions.isChecked(),
            "require_qa_pass": self.require_qa_pass.isChecked(),
        }

    def edited_package(self):
        if not self.package:
            return None
        pkg = dict(self.package)
        pkg["title"] = self.title_picker.currentText().strip()[:100]
        pkg["description"] = self.desc_edit.toPlainText().strip()[:5000]
        raw_tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        pkg["tags"] = raw_tags
        if self.selected_thumb_path:
            pkg["selected_thumbnail"] = self.selected_thumb_path
            pkg["selected_thumbnail_id"] = self.selected_thumb_id
        return pkg

    def set_busy(self, busy):
        self.prep_btn.setEnabled((not busy) and bool(self.dialog.edition))
        self.publish_btn.setEnabled((not busy) and bool(self.dialog.edition) and bool(youtube_auth.connected_channel()))
        self.update_meta_btn.setEnabled((not busy) and bool(self.last_upload))
        self.stop_btn.setVisible(busy)

    def _run_prepare(self):
        if self.dialog.running or not self.dialog.edition:
            return
        self.dialog.apply_to_studio()
        self.dialog.set_running(True)
        self.pub_status.setText("Running AI Copywriter & 4-Candidate Vision Thumbnail Lab…")
        self.studio.start_youtube_prepare(self.dialog.edition, dialog=self.dialog)

    def _run_publish(self):
        if self.dialog.running or not self.dialog.edition:
            return
        if not youtube_auth.connected_channel():
            QMessageBox.information(self, "Sign in required", "Sign in to your YouTube channel first.")
            return
        self.dialog.apply_to_studio()
        self.dialog.set_running(True)
        self.pub_status.setText("Starting QA-gated resumable YouTube upload…")
        self.studio.start_youtube_publish(
            self.dialog.edition,
            package=self.edited_package(),
            publish_cfg=self.collect_cfg(),
            dialog=self.dialog,
        )

    def _update_existing(self):
        if not self.last_upload or not self.last_upload.get("video_id"):
            return
        pkg = self.edited_package()
        if not pkg:
            return
        try:
            token = youtube_auth.get_valid_access_token()
            priv = self.privacy.currentData()
            youtube_publish.update_video_metadata(
                token, self.last_upload["video_id"], pkg,
                privacy=priv if priv in ("private", "unlisted", "public") else None,
            )
            self.pub_status.setText(f"Updated title, description, tags & thumbnail on YouTube ({self.last_upload['video_id']})!")
        except Exception as exc:
            QMessageBox.warning(self, "Update failed", str(exc))

    def _open_studio(self):
        if self.last_upload and self.last_upload.get("studio_url"):
            QDesktopServices.openUrl(QUrl(self.last_upload["studio_url"]))

    def on_job_done(self, action, result, message):
        self.pub_status.setText(message)
        if action == "youtube_prepare" and isinstance(result, dict):
            self._apply_package(result)
        elif action == "youtube_publish" and isinstance(result, dict):
            self.last_upload = result
            self.open_studio_btn.show()
            self.update_meta_btn.show()
            self._populate_default_playlist_options()
            self._refresh_account_ui()
            pl = result.get("playlist") or {}
            pl_note = ""
            if pl.get("ok") and pl.get("title"):
                verb = "Created & linked series playlist" if pl.get("created") else "Added to series playlist"
                pl_note = f" · {verb}: {pl['title']}"
            warns = result.get("warnings") or []
            if warns:
                self.pub_status.setText(f"Uploaded {result.get('watch_url')} ({result.get('privacy')}){pl_note} · Note: {warns[0]}")
            elif pl_note:
                self.pub_status.setText(f"Published {result.get('watch_url')} ({result.get('privacy')}){pl_note}")

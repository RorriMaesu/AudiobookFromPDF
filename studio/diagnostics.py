"""Rotating redacted diagnostic logging and crash capture for non-technical support.

Writes each entry with an immediate open-append-close so no open file handles
block Windows library moves, cleanups, or folder removal.
"""
from datetime import datetime
import os
from pathlib import Path
import platform
import re
import sys
import threading
import traceback

import storage

_LOCK = threading.Lock()
_MAX_BYTES = 2 * 1024 * 1024
_BACKUPS = 3
_USER_RE = re.compile(r"(?i)([A-Z]:\\Users\\)[^\\/\s]+")
_SECRET_RE = re.compile(r"(ya29\.[A-Za-z0-9\-_]+|1//[A-Za-z0-9\-_]+|GOCSPX-[A-Za-z0-9\-_]+|Bearer\s+[A-Za-z0-9\-_.]+)")


def redact(text):
    """Strip local Windows usernames and any OAuth tokens from diagnostic logs."""
    out = _USER_RE.sub(r"\1<user>", str(text))
    return _SECRET_RE.sub("<redacted-token>", out)


def log_path():
    return storage.DATA / "logs" / "studio.log"


def _rotate_if_needed(target):
    try:
        if not target.is_file() or target.stat().st_size < _MAX_BYTES:
            return
        for idx in range(_BACKUPS, 0, -1):
            src = target.with_name(f"{target.name}.{idx - 1}") if idx > 1 else target
            dst = target.with_name(f"{target.name}.{idx}")
            if src.is_file():
                os.replace(src, dst)
    except OSError:
        pass


def _append(level, message):
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  {level:<5}  {redact(message)}\n"
    with _LOCK:
        try:
            target = log_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed(target)
            with target.open("a", encoding="utf8") as fh:
                fh.write(line)
        except OSError:
            pass


def info(message):
    _append("INFO", message)


def error(message):
    _append("ERROR", message)


def log_worker_stderr(text):
    cleaned = text.strip()
    if cleaned:
        for line in cleaned.splitlines()[-25:]:
            _append("WARN", f"worker | {line}")


def diagnostic_summary():
    """Return a privacy-safe diagnostic summary suitable for sharing in a GitHub issue."""
    lines = [
        f"OS: {platform.platform()}",
        f"Python: {platform.python_version()} (frozen={getattr(sys, 'frozen', False)})",
        f"App root: {redact(storage.ROOT)}",
        f"Data drive: {storage.DATA.drive or 'n/a'}",
        f"Models drive: {storage.MODELS_DIR.drive or 'n/a'}",
    ]
    p = log_path()
    if p.is_file():
        try:
            tail = p.read_text("utf8", errors="replace").splitlines()[-40:]
            lines.append("--- Recent studio.log ---")
            lines.extend(redact(l) for l in tail)
        except OSError:
            pass
    return "\n".join(lines)


def install_excepthook():
    """Log uncaught UI exceptions and show a clear error dialog instead of vanishing silently."""
    original = sys.excepthook

    def handle(exc_type, exc_value, exc_tb):
        formatted = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        error("Uncaught exception:\n" + formatted)
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is not None:
                box = QMessageBox()
                box.setIcon(QMessageBox.Critical)
                box.setWindowTitle("AudiobookFromPDF error")
                box.setText("Something unexpected went wrong, but your saved recordings are safe.")
                box.setInformativeText(str(exc_value))
                box.setDetailedText(redact(formatted))
                box.exec()
                return
        except Exception:
            pass
        original(exc_type, exc_value, exc_tb)

    sys.excepthook = handle

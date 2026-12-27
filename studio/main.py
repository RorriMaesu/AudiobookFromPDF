import sys
from pathlib import Path

from storage import DATA, StudioError, prepare


def main():
    if "--worker" in sys.argv[1:]:
        import jobs
        return jobs.main([arg for arg in sys.argv[1:] if arg != "--worker"])
    try:
        prepare()
    except (OSError, StudioError) as exc:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, str(exc), "AudiobookFromPDF storage", 16)
        return 1
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtCore import QLockFile
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("AudiobookFromPDF")
    app.setApplicationDisplayName("AudiobookFromPDF")
    lock = QLockFile(str(DATA / "studio.lock"))
    if not lock.tryLock(0):
        QMessageBox.warning(None, "Listening studio", "This data folder is already in use. Check the other studio window.")
        return 1
    from theme import app_icon
    app.setWindowIcon(app_icon())
    import music
    from window import Studio
    window = Studio()
    if sys.argv[1:] == ["--check"]:
        from PySide6.QtCore import Qt
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        window.show()
        app.processEvents()
        print("Listening Studio is ready.", window.voice.count(), "local voices,",
              len(music.engines()), "music engines detected.")
        window.close()
        return 0
    window.show()
    if len(sys.argv) > 1:
        window.open_pdf(Path(sys.argv[1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

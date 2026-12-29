import sys
from pathlib import Path

import storage


def main():
    if "--worker" in sys.argv[1:]:
        import jobs
        return jobs.main([arg for arg in sys.argv[1:] if arg != "--worker"])
    if len(sys.argv) == 3 and sys.argv[1] == "--create-shortcut":
        from PySide6.QtCore import QFile
        lnk = Path(sys.argv[2]).resolve()
        lnk.parent.mkdir(parents=True, exist_ok=True)
        lnk.unlink(missing_ok=True)
        return 0 if QFile.link(str(Path(sys.executable).resolve()), str(lnk)) else 1
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    from PySide6.QtCore import QLockFile
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("AudiobookFromPDF")
    app.setApplicationDisplayName("AudiobookFromPDF")
    from theme import app_icon
    app.setWindowIcon(app_icon())

    check_mode = sys.argv[1:] == ["--check"]
    if storage.NEEDS_ONBOARDING and not check_mode:
        from onboarding_ui import OnboardingDialog
        wizard = OnboardingDialog()
        if wizard.exec() != QDialog.Accepted:
            return 0
    else:
        try:
            storage.prepare()
        except (OSError, storage.StudioError) as exc:
            if check_mode:
                print(str(exc), file=sys.stderr)
                return 1
            from onboarding_ui import OnboardingDialog
            QMessageBox.warning(None, "Choose storage location", str(exc))
            wizard = OnboardingDialog()
            if wizard.exec() != QDialog.Accepted:
                return 1

    import diagnostics
    diagnostics.install_excepthook()
    diagnostics.info(f"Starting Listening Studio (data={storage.DATA}, models={storage.MODELS_DIR})")

    lock = QLockFile(str(storage.DATA / "studio.lock"))
    if not lock.tryLock(0):
        QMessageBox.warning(None, "Listening studio", "This data folder is already in use. Check the other studio window.")
        return 1
    import music
    from window import Studio
    window = Studio()
    if check_mode:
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
    else:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(350, window.maybe_show_tutorial)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

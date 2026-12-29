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
    args = sys.argv[1:]
    book_key = None
    auto_queue_spec = None
    pdf_arg = None
    i = 0
    while i < len(args):
        if args[i] == "--book" and i + 1 < len(args):
            book_key = args[i + 1]
            i += 2
        elif args[i] == "--auto-queue" and i + 1 < len(args):
            auto_queue_spec = args[i + 1]
            i += 2
        elif not args[i].startswith("--") and pdf_arg is None:
            pdf_arg = Path(args[i])
            i += 1
        else:
            i += 1

    from PySide6.QtCore import QTimer
    if book_key:
        window.loaded(book_key)
        if auto_queue_spec:
            def _kick_queue():
                import queue_engine, youtube_auth
                ch_indices = None
                if auto_queue_spec.lower() != "all":
                    ch_indices = [int(x.strip()) for x in auto_queue_spec.split(",") if x.strip().isdigit()]
                plan = queue_engine.build_chapter_queue(
                    window.root, window.book, window.prefs,
                    yt_connected=bool(youtube_auth.connected_channel()),
                    chapter_indices=ch_indices, skip_completed=True,
                )
                diagnostics.info(f"Auto-queue launch: spec={auto_queue_spec} goal={plan['goal']} to_run={plan['to_run_count']} skipped={plan['skipped_count']}")
                window.start_chapter_queue(plan, keep_rendering_on_quota=True)
            QTimer.singleShot(450, _kick_queue)
    elif pdf_arg is not None:
        window.open_pdf(pdf_arg)
    else:
        QTimer.singleShot(350, window.maybe_show_tutorial)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

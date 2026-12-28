"""Qt lifecycle for one local worker, including the idle Qwen preview process."""
import json
from pathlib import Path
import sys

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal, Qt

import diagnostics
import storage
from storage import DATA, ROOT, safe


class Worker(QObject):
    progress = Signal(int, int, str)
    completed = Signal(object, str)
    ready = Signal(bool)

    def __init__(self, parent, idle_ms=120_000):
        super().__init__(parent)
        self.process = self.request = self.key = None
        self.retiring = False
        self.idle = QTimer(self, singleShot=True)
        self.idle.setTimerType(Qt.PreciseTimer)
        self.idle.setInterval(idle_ms)
        self.idle.timeout.connect(self.release)
        self.deadline = QTimer(self, singleShot=True)
        self.deadline.timeout.connect(self._force_close)

    def start(self, program, job, key):
        # Exactly one request can be in flight. A replacement waits for the
        # old GPU process to exit before allocating another model.
        if self.request is not None:
            raise RuntimeError("A job is already running.")
        self.idle.stop()
        self.ready.emit(False)
        self.result, self.error = None, ""
        self.cancelled = False
        self.reused_process = False
        self.request = (str(program), job, key)
        if self.retiring:
            return
        if self.process is None:
            self._launch()
        elif key is not None and key == self.key and self.process.state() == QProcess.Running:
            self.reused_process = True
            self._dispatch()
        else:
            self._retire()

    def _launch(self):
        program, _, self.key = self.request
        self.reused_process = False
        proc = self.process = QProcess(self)
        proc.setWorkingDirectory(str(storage.DATA))
        env = QProcessEnvironment.systemEnvironment()
        env.insert("AUDIOBOOK_DATA", str(storage.DATA))
        env.insert("AUDIOBOOK_MODELS", str(storage.MODELS_DIR))
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(self._receive)
        proc.readyReadStandardError.connect(self._receive_stderr)
        proc.finished.connect(self._exit)
        proc.errorOccurred.connect(self._failed)
        if getattr(sys, "frozen", False) and Path(program).resolve() == Path(sys.executable).resolve():
            args = ["--worker"]
        else:
            args = ["-B", "-u", str(ROOT / "studio/jobs.py")]
        if self.key is not None:
            args.append("--session")
            proc.started.connect(self._dispatch)
        proc.start(program, args)

    def _dispatch(self):
        # Newline-delimited JSON is private to this child. No listening socket.
        payload = json.dumps(self.request[1], separators=(",", ":")).encode("ascii") + b"\n"
        if self.process.write(payload) != len(payload):
            self.process.kill()

    def _receive_stderr(self):
        if self.process is None:
            return
        raw = bytes(self.process.readAllStandardError()).decode("utf8", "replace")
        if raw:
            diagnostics.log_worker_stderr(raw)

    def _receive(self):
        proc = self.process
        while proc.canReadLine():
            line = bytes(proc.readLine())
            if self.request is None or self.retiring or not line.startswith(b"STUDIO "):
                continue
            try:
                data = json.loads(line[7:])
            except (ValueError, UnicodeError):
                self.error = "The narrator returned an invalid response. Try this recording again."
                proc.kill()
                return
            if "result" in data:
                self.result = data["result"]
                if data.get("ready") and self.key is not None:
                    if self.cancelled:
                        self.result = None
                        self._retire()
                    else:
                        self.idle.start()
                        self.ready.emit(True)
                        self._complete()
                    return
            elif "error" in data:
                self.error = data["error"]
            elif "status" in data and not self.cancelled:
                self.progress.emit(data["done"], data["total"], data["status"])

    def _complete(self):
        self.request = None
        self.completed.emit(self.result, self.error)

    def _failed(self, error):
        if error == QProcess.FailedToStart:
            self.error = "Could not start the worker. Check the selected voice installation."
            self._exit(1)
        elif error == QProcess.WriteError:
            self.process.kill()

    def _exit(self, code, *_):
        self._receive()
        self.process.deleteLater()
        self.process = self.key = None
        self.idle.stop()
        self.deadline.stop()
        self.ready.emit(False)
        closing, self.retiring = self.retiring, False
        if self.request is None:
            return
        if not self.cancelled:
            if closing:
                self._launch()
                return
            if self.reused_process and self.result is None and not self.error:
                # The idle worker died as the next request arrived. Retry once
                # in a clean process. Existing valid takes are still reusable.
                self.progress.emit(0, 0, "Restarting the narrator…")
                self._launch()
                return
        if code:
            self.result = None
        self._complete()

    def cancel(self):
        self.cancelled = True
        if self.retiring:
            return
        if self.request[1]["action"] == "scan":
            self.process.kill()
        else:
            safe(DATA / "stop").touch()

    def release(self):
        if self.request is None and self.process is not None and not self.retiring:
            self._retire()

    def _retire(self):
        self.retiring = True
        self.idle.stop()
        self.ready.emit(False)
        self.deadline.start(4000)
        self.process.closeWriteChannel()

    def _force_close(self):
        if self.process is not None and self.retiring:
            self.process.kill()

    def shutdown(self):
        # The window only closes between jobs. Never interrupt an active write.
        self.release()
        proc = self.process
        if proc is not None and self.retiring and not proc.waitForFinished(1500):
            self._force_close()
            proc.waitForFinished(1000)

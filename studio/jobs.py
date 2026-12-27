"""One-shot jobs on disk or sequential Qwen requests over a private stdin pipe."""
import json
from pathlib import Path
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
from storage import DATA, StudioError, prepare, project, read
from reader import read_book, scan


def send(**values):
    print("STUDIO " + json.dumps(values, ensure_ascii=True), flush=True)


def progress(done, total, text):
    send(done=done, total=total, status=text)


def execute(job, session=None):
    if job["action"] == "scan":
        return dict(key=scan(Path(job["pdf"]), progress))
    if job["action"] == "verify":
        import check_audio
        root = project(job["key"])
        return check_audio.verify(root, read_book(root), job["edition"], progress,
                                  lambda: (DATA / "stop").exists(), full=job.get("full", False))
    if job["action"] == "render":
        import audio
        root = project(job["key"])
        book = read_book(root) if job.get("trial") is None else None
        return audio.render(root, book, job["prefs"], job["voice"], progress, job.get("only"),
                            lambda: (DATA / "stop").exists(), session=session, trial=job.get("trial"))
    raise StudioError("Unknown job type.")


class Session:
    """One model per child. Nothing is loaded until a take actually needs synthesis."""
    def __init__(self):
        self.engine = None
        self.key = None

    def acquire(self, voice, fingerprint, accelerate):
        import speaker
        if self.engine is None:
            self.engine = speaker.load(voice, accelerate=accelerate)
        else:
            self.engine.select(voice, fingerprint)
        return self.engine

    def run(self, stream):
        import speaker
        for line in stream:
            job = json.loads(line)
            key = speaker.session_key(job)
            if key is None or (self.key is not None and key != self.key):
                raise StudioError("The narrator setup changed. Try the recording again.")
            self.key = key
            result = execute(job, self)
            keep = (self.engine is not None and job.get("only") is not None
                    and not (DATA / "stop").exists())
            send(result=result, ready=keep)
            if not keep:
                return


if __name__ == "__main__":
    try:
        prepare()
        if sys.argv[1:] == ["--session"]:
            # EOF on parent exit also releases a resident GPU model.
            Session().run(sys.stdin.buffer)
        else:
            send(result=execute(read(DATA / "request.json")))
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        message = "The job stopped. Check that the file is readable and the selected voice is available."
        if isinstance(exc, StudioError):
            message = str(exc)
        elif isinstance(exc, OSError):
            message = "Could not read or write a file. Check free space and close any open output file."
        elif "out of memory" in str(exc).lower():
            message = "The GPU ran out of memory. Close other GPU jobs or choose a Windows voice."
        send(error=message)
        sys.exit(1)

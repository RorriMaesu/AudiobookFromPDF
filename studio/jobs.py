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
    if job["action"] == "summarize_tables":
        import director
        root = project(job["key"])
        book = read_book(root)
        pdf_path = read(root / "source.json", {}).get("pdf", "")
        chosen = set(job.get("chapters") or range(len(book["chapters"])))
        edits = (job.get("prefs") or {}).get("edits", {})
        all_res = {}
        for i, ch in enumerate(book["chapters"]):
            if i not in chosen or not ch.get("tables"):
                continue
            res = director.summarize_chapter_tables(
                pdf_path, book["title"], ch["title"], ch,
                root=root, use_llm=True, skip_ids=edits.keys(),
                progress=progress, cancelled=lambda: (DATA / "stop").exists(),
            )
            all_res.update(res)
        return dict(count=len(all_res), summaries=all_res)
    if job["action"] == "music_bed":
        import music
        root = project(job["key"])
        book = read_book(root)
        return music.ensure_bed(book, job["prefs"], progress, lambda: (DATA / "stop").exists(),
                                chapter_index=job.get("chapter_index"))
    if job["action"] == "youtube_video":
        import video
        root = project(job["key"])
        book = read_book(root)
        return video.generate_youtube_video(
            root, book, job["prefs"], job["edition"], progress,
            lambda: (DATA / "stop").exists(),
            preview_seconds=job.get("preview_seconds"),
        )
    if job["action"] == "youtube_prepare":
        import youtube_ai
        root = project(job["key"])
        book = read_book(root)
        return youtube_ai.build_publish_package(
            root, book, job["prefs"], job["edition"], progress,
            lambda: (DATA / "stop").exists(),
            regenerate_thumbnails=bool(job.get("regenerate_thumbnails", True)),
        )
    if job["action"] == "youtube_publish":
        import youtube_publish
        root = project(job["key"])
        book = read_book(root)
        return youtube_publish.publish_edition(
            root, book, job["prefs"], job["edition"],
            package=job.get("package"),
            publish_cfg=job.get("publish_cfg"),
            progress=progress,
            cancelled=lambda: (DATA / "stop").exists(),
            allow_duplicate=bool(job.get("allow_duplicate", False)),
            schedule_slot=int(job.get("schedule_slot", 0)),
        )
    if job["action"] == "render":
        import audio
        root = project(job["key"])
        book = read_book(root) if job.get("trial") is None else None
        return audio.render(root, book, job["prefs"], job["voice"], progress, job.get("only"),
                            lambda: (DATA / "stop").exists(), session=session, trial=job.get("trial"),
                            mix_music=bool(job.get("mix_music", False)))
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

    def release(self):
        if self.engine is not None:
            import gc
            self.engine = None
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except ImportError:
                pass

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


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        prepare()
        if "--session" in argv:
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
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

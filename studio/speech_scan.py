"""Decode a chapter once and checkpoint local transcriptions, one passage at a time."""
from contextlib import closing, contextmanager
from hashlib import sha256
from itertools import groupby
import sqlite3
import subprocess

from storage import DATA, StudioError, safe

RATE = 16000


def checkpoint(cancelled):
    if cancelled():
        raise StudioError("Audio check stopped. Run it again to reuse completed comparisons.")


def track(folder, item):
    path = safe(folder / item["file"])
    if (path.parent != folder or path.suffix != ".mp3" or not path.is_file()
            or not 0 < item["duration"] <= 241 or item["start"] < 0):
        raise StudioError("A chapter track is missing or its timing is invalid. Export the book again.")
    return path


def chapter_pcm(folder, items, cancelled):
    """Full scans use one sequential decoder per track. Round absolute sample positions."""
    import imageio_ffmpeg
    for _, records in groupby(items, key=lambda item: item["file"]):
        group = list(records)
        path = track(folder, group[0])
        args = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-xerror",
                "-i", str(path), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"]
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            try:
                intro_samples = round(float(group[0].get("intro", 0.0)) * RATE)
                if intro_samples < 0 or intro_samples > RATE * 30:
                    raise StudioError("The chapter timeline has a gap or overlap. Export the book again.")
                if intro_samples:
                    lead = proc.stdout.read(intro_samples * 2)
                    if len(lead) != intro_samples * 2:
                        raise StudioError("The chapter audio ends early. Export the book again.")
                cursor = intro_samples
                for item in group:
                    checkpoint(cancelled)
                    if (round(item["start"] * RATE) != cursor or not 0 < item["duration"] <= 241):
                        raise StudioError("The chapter timeline has a gap or overlap. Export the book again.")
                    end = round((item["start"] + item["duration"]) * RATE)
                    size = (end - cursor) * 2
                    pcm = proc.stdout.read(size)
                    # A resampler can differ by one sample at the very end.
                    if len(pcm) != size and (item is not group[-1] or len(pcm) < size - 2):
                        raise StudioError("The chapter audio ends early. Export the book again.")
                    cursor = end
                    yield item, pcm
                # Drain any small amount of encoder padding or configured outro before waiting.
                tail_budget = max(RATE, round(float(group[0].get("outro", 0.0)) * RATE) + RATE)
                if len(proc.stdout.read(tail_budget * 2 + 1)) > tail_budget * 2 or proc.wait(timeout=30):
                    raise StudioError("The chapter audio does not match the timeline. Export it again.")
            finally:
                if proc.poll() is None:
                    proc.kill()


def recognize(model, pcm, gpu):
    import numpy as np
    data = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.
    return model.transcribe(data, language="en", temperature=0., fp16=gpu,
                            condition_on_previous_text=False, verbose=None)["text"].strip()


@contextmanager
def transcripts(root, model_path):
    """A cache hit requires identical PCM and the same local transcription configuration."""
    import torch
    import whisper

    gpu = torch.cuda.is_available() and torch.cuda.mem_get_info()[0] >= 3 * 2**30
    device = "cuda" if gpu else "cpu"
    stat = model_path.stat()
    version = (str(model_path), stat.st_mtime_ns, stat.st_size, device,
               getattr(whisper, "__version__", ""), "en-16k-1")
    prefix = sha256(repr(version).encode("utf8"))
    model = None
    with closing(sqlite3.connect(safe(root / "speech-check.sqlite"))) as db:
        db.execute("CREATE TABLE IF NOT EXISTS clips (key TEXT PRIMARY KEY, heard TEXT NOT NULL)")

        def transcribe(pcm):
            nonlocal model
            fingerprint = prefix.copy()
            fingerprint.update(pcm)
            key = fingerprint.hexdigest()
            row = db.execute("SELECT heard FROM clips WHERE key=?", (key,)).fetchone()
            if row is not None:
                return row[0], True
            if not pcm.strip(b"\0"):
                text = ""
            else:
                if model is None:
                    model = whisper.load_model(str(model_path), device=device, download_root=str(DATA / "cache"))
                text = recognize(model, pcm, gpu)
            with db:
                db.execute("INSERT OR REPLACE INTO clips VALUES (?, ?)", (key, text))
            return text, False

        yield transcribe

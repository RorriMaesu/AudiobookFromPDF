"""One voice per job. Reuse complete WAVs by exact input, never by chapter index."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from time import perf_counter
import wave

from narration import compile_chapter
from pacing import margins, pcm_stream, timeline
from policy import selection, parts, speech
from storage import StudioError, capacity, directory, safe, write
import speaker


def signature(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf8")).hexdigest()


def inspect_wav(path):
    try:
        with wave.open(str(path), "rb") as stream:
            n, rate = stream.getnframes(), stream.getframerate()
            if (stream.getnchannels() != 1 or stream.getsampwidth() != 2 or rate < 8000
                    or n < rate // 12 or n > 240 * rate):
                return None
            audio = stream.readframes(n)
            if len(audio) != n * 2 or not audio.strip(b"\0"):
                return None
            return n, rate, *margins(audio, rate)
    except (OSError, EOFError, wave.Error):
        return None


def playable(chunks, target, rate):
    tmp = safe(target.with_suffix(".writing"))
    with wave.open(str(tmp), "wb") as dest:
        dest.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        for pcm in chunks:
            dest.writeframesraw(pcm)
    os.replace(tmp, target)


def ffmpeg(args, chunks=None):
    from imageio_ffmpeg import get_ffmpeg_exe
    command = [get_ffmpeg_exe(), "-y", "-nostdin", "-v", "error"]
    # FFmpeg resolves ffconcat entries relative to forward slashes, even on Windows.
    command.extend(arg.as_posix() if isinstance(arg, Path) else str(arg) for arg in args)
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if chunks is None:
            subprocess.run(command, check=True, timeout=3600, stdin=subprocess.DEVNULL, creationflags=flags)
            return
        with subprocess.Popen(command, stdin=subprocess.PIPE, creationflags=flags) as child:
            try:
                for block in chunks:
                    child.stdin.write(block)
                child.stdin.close()
                if child.wait(timeout=120):
                    raise subprocess.CalledProcessError(child.returncode, command)
            finally:
                if child.poll() is None:
                    child.kill()
    except (OSError, subprocess.SubprocessError) as exc:
        raise StudioError("Audio encoding failed. Check free space and FFmpeg, then resume.") from exc


def filename(text):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip(" .")[:68].rstrip(" .") or "Audiobook"


def escape(text):
    return re.sub(r"([\\;#=])", r"\\\1", " ".join(text.split()))


def encode_chapter(chunks, rate, folder, i, title, book):
    mp3 = safe(folder / f"{i:03} - {filename(title)}.mp3")
    m4a = safe(directory(folder / "staging") / f"{i:03}.m4a")
    tmp, tmp2 = safe(mp3.with_suffix(".part.mp3")), safe(m4a.with_suffix(".part.m4a"))
    ffmpeg(["-f", "s16le", "-ar", rate, "-ac", "1", "-i", "pipe:0", "-map_metadata", "-1",
            "-metadata", f"album={book}", "-metadata", f"title={title}", "-metadata", f"track={i}",
            "-c:a", "libmp3lame", "-b:a", "96k", tmp,
            "-map_metadata", "-1", "-c:a", "aac", "-b:a", "80k", tmp2], chunks)
    os.replace(tmp, mp3)
    os.replace(tmp2, m4a)
    return mp3, m4a


def finish(folder, name, tracks):
    staging = directory(folder / "staging")
    concat = safe(staging / "book.ffconcat")
    concat.write_text("".join(f"file {p.name}\nduration {samples/rate:.9f}\n"
                              for p, title, samples, rate in tracks), "ascii")
    metadata = safe(staging / "chapters.txt")
    lines = [";FFMETADATA1", "title=" + escape(name)]
    start = 0
    for _, title, samples, rate in tracks:
        end = start + samples
        lines.extend(("[CHAPTER]", f"TIMEBASE=1/{rate}", f"START={start}", f"END={end}",
                      f"title={escape(title)}"))
        start = end
    metadata.write_text("\n".join(lines) + "\n", "utf8")
    target = safe(folder / ("Book - " + filename(name) + ".m4b"))
    tmp = safe(target.with_suffix(".part.m4b"))
    ffmpeg(["-f", "concat", "-safe", "1", "-i", concat, "-f", "ffmetadata", "-i", metadata,
            "-map", "0:a:0", "-map_metadata", "1", "-map_chapters", "1", "-c:a", "copy",
            "-movflags", "+faststart", "-f", "mp4", tmp])
    os.replace(tmp, target)
    return target


def compile_work(book, prefs, identity, only=None, legacy=False):
    groups = list(selection(book, prefs))
    if only is not None:
        groups = [group for group in groups if any(r["id"] == only for r in group[2])]
        if not groups:
            groups = [(i, c["title"], [r]) for i, c in enumerate(book["chapters"])
                      for r in c["rows"] if r["id"] == only]
    workload = []
    for i, title, rows in groups:
        queue = []
        for piece in compile_chapter(book["chapters"][i], rows, prefs, book["structured"], legacy=legacy):
            if only is not None and only not in piece.ids:
                continue
            revisions = tuple(prefs["takes"].get(key, 0) for key in piece.ids)
            # Preserve v1 cache hits. Only a shared retake needs a composite revision.
            revision = revisions[0] if len(revisions) == 1 else (revisions if any(revisions) else 0)
            code = signature(identity, piece.text, revision)
            queue.append((code, piece.text, piece.pages, piece.ids, piece.after))
        if queue:
            workload.append((i, title, queue))
    if not workload:
        raise StudioError("Nothing to narrate. Check the pages, chapters and reading mode.")
    return workload


def render(root, book, prefs, voice, progress, only=None, cancelled=lambda: False, session=None, trial=None):
    def checkpoint():
        if cancelled():
            raise StudioError("Stopped. Completed passages are saved. Choose Create audiobook to resume.")

    identity = speaker.identity(voice)
    takes = directory(root / "takes")
    if trial is not None:
        if only != "pronunciation" or not isinstance(trial, str) or len(trial) > 900:
            raise StudioError("Choose a shorter pronunciation example.")
        queue = [(signature(identity, part, 0), part, (1,), (only,), "phrase")
                 for part in parts(speech(trial))]
        workload = [(0, "Pronunciation", queue)]
    else:
        workload = compile_work(book, prefs, identity, only)
    size = sum(len(queue) for _, _, queue in workload)
    pace = prefs.get("pace", "Natural")
    plan = signature("edition-2", workload, voice, pace)[:12]
    engine = None
    tracks, index = [], []
    processed = reused = 0
    rate = None
    audio_seconds = render_seconds = 0.0
    warm_start = False

    def performance():
        if engine is None:
            return "Saved recordings"
        backend = getattr(engine, "backend", "Windows")
        if render_seconds and voice.startswith("qwen:"):
            return f"{backend}  ·  {audio_seconds / render_seconds:.2f}× real time"
        return backend

    def result(path):
        return dict(path=str(path), reused=reused, total=size, performance=performance(),
                    audio_seconds=audio_seconds, render_seconds=render_seconds, warm_start=warm_start)

    if only is None:
        folder = directory(root / "exports" / plan)
        # Keep the exact script that produced this edition even after a later
        # update changes pronunciation or where the narrator takes a breath.
        write(folder / "plan.json", dict(title=book["title"], voice=voice, settings=prefs, work=workload))
    for number, (i, title, queue) in enumerate(workload, 1):
        paths, records = [], []
        for code, text, pages, ids, after in queue:
            page = pages[0]
            checkpoint()
            path = safe(takes / (code + ".wav"))
            stats = inspect_wav(path) if path.exists() else None
            if not stats:
                capacity(takes)
                if not engine:
                    warm_start = session is not None and session.engine is not None
                    progress(processed, size, "Preparing voice" if warm_start else "Loading narrator")
                    if session is not None:
                        engine = session.acquire(voice, identity, prefs.get("gpu_graphs", True))
                    else:
                        engine = speaker.load(voice, accelerate=prefs.get("gpu_graphs", True))
                checkpoint()
                label = "Trying pronunciation" if trial is not None else f"Recording page {page}"
                progress(processed, size, f"{label}  ·  {processed + 1:,} of {size:,}  ·  {performance()}")
                tmp = safe(path.with_suffix(".part.wav"))
                start = perf_counter()
                engine.speak(text, tmp, int(code[:8], 16))
                elapsed = perf_counter() - start
                stats = inspect_wav(tmp)
                if not stats:
                    raise StudioError(f"The voice produced invalid audio on page {page}. Retry this passage.")
                audio_seconds += stats[0] / stats[1]
                render_seconds += elapsed
                os.replace(tmp, path)
            else:
                reused += 1
            count, current_rate, head, tail = stats
            if rate is not None and rate != current_rate:
                raise StudioError("The voice changed sample rate. Select a consistent voice.")
            rate = current_rate
            records.append(dict(ids=ids, pages=pages, take=code, count=count, head=head, tail=tail, after=after))
            paths.append(path)
            processed += 1
            if processed % 15 == 0:
                progress(processed, size, f"Preparing audio  ·  {processed:,} of {size:,}")
        checkpoint()
        samples, timings = timeline(records, rate, pace)
        chunks = pcm_stream(paths, timings, checkpoint)
        if only is not None:
            target = safe(root / ("preview-" + plan + ".wav"))
            playable(chunks, target, rate)
            return result(target)
        progress(processed, size, f"Saving chapter {number} of {len(workload)}")
        mp3, m4a = encode_chapter(chunks, rate, folder, number, title, book["title"])
        tracks.append((m4a, title, samples, rate))
        index.append(dict(chapter=i, title=title, file=mp3.name, rate=rate, timeline=timings))
        write(folder / "index.json", index)
    checkpoint()
    progress(processed, size, "Adding audiobook chapter markers")
    target = finish(folder, book["title"], tracks)
    for m4a, *_ in tracks:
        m4a.unlink(missing_ok=True)
    return result(target)

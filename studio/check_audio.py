"""Optional local comparisons. Inspect the encoded MP3s, not the model's raw output."""
from contextlib import closing
from pathlib import Path
import re
import subprocess

from storage import DATA, StudioError, read, safe, write
from medical import active
from speech_scan import chapter_pcm, checkpoint, track, transcripts
from speech_diff import compare, matches_written_term

LIMIT = 8


def report_path(folder):
    """Prefer a completed full pass, but never hide a current quick report during a scan."""
    index = folder / "index.json"
    if index.is_file():
        modified = index.stat().st_mtime_ns
        for name in ("speech-check-full.json", "speech-check.json"):
            candidate = folder / name
            if candidate.is_file() and candidate.stat().st_mtime_ns >= modified:
                return candidate
    return None


def runtime():
    import storage as _storage
    base = read(_storage.DATA / "qwen.json", {}).get("portable") or read(_storage.DATA / "music.json", {}).get("portable")
    if not base:
        return None
    root = Path(base)
    program = root / "python_embeded/python.exe"
    if not program.is_file():
        return None
    for model in (_storage.MODELS_DIR / "whisper" / "small.en.pt", root / "ComfyUI/models/whisper/small.en.pt"):
        if model.is_file():
            return (program, model)
    return None


def choose(items):
    if len(items) <= LIMIT:
        return items
    # Mix broad coverage with boundaries and vocabulary that voices often struggle with.
    prose = [i for i, s in enumerate(items) if len(s["expected"].split()) >= 10]
    candidates = prose if len(prose) >= 2 else list(range(len(items)))
    selected = {candidates[0], candidates[-1]}
    for predicate in (
        lambda s: " equals " in s["expected"],
        lambda s: "millivolts" in s["expected"],
        lambda s: "liters per minute" in s["expected"],
        lambda s: len(set(s["pages"])) > 1,
    ):
        match = next((i for i, item in enumerate(items) if predicate(item) and i not in selected), None)
        if match is not None:
            selected.add(match)
    for pool in (candidates, range(len(items))):
        while len(selected) < LIMIT:
            # Fill the largest remaining gaps in book order.
            key = lambda i: min(abs(i - j) for j in selected)
            idx = max((i for i in pool if i not in selected), key=key, default=None)
            if idx is None:
                break
            selected.add(idx)
    return [items[i] for i in sorted(selected)]


def targets(root, book, edition, full=False):
    import audio
    import speaker
    if not re.fullmatch("[0-9a-f]{12}", edition):
        raise StudioError("Choose a completed audiobook first.")
    folder = safe(root / "exports" / edition)
    plan = read(folder / "plan.json")
    index = read(folder / "index.json")
    voice, prefs = plan["voice"], plan["settings"]
    work = plan.get("work")
    if work is None:
        work = audio.compile_work(book, prefs, speaker.identity(voice), legacy=True)
    expected_key = plan.get("edition_key") or audio.signature(
        "edition-2", work, voice, prefs.get("pace", "Natural"))[:12]
    mismatch = "The saved audio and narration plan differ. Create a fresh export before checking."
    if expected_key != edition or len(work) != len(index):
        raise StudioError(mismatch)
    items = []
    for (chapter, title, queue), record in zip(work, index):
        if (len(queue) != len(record["timeline"]) or record["chapter"] != chapter
                or Path(record["file"]).name != record["file"] or not record["file"].endswith(".mp3")):
            raise StudioError(mismatch)
        intro = record.get("intro_frames", 0) / record["rate"]
        outro = record.get("outro_frames", 0) / record["rate"]
        for (take, text, pages, ids, _), t in zip(queue, record["timeline"]):
            if take != t["take"]:
                raise StudioError(mismatch)
            items.append(dict(chapter=chapter, pages=pages, ids=ids, file=record["file"],
                              start=t["start"]/record["rate"], duration=t["frames"]/record["rate"],
                              intro=intro, outro=outro, expected=text))
    return folder, items if full else choose(items), len(items)


def clip_pcm(folder, item):
    import imageio_ffmpeg
    path = track(folder, item)
    args = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-ss", str(item["start"]),
            "-i", str(path), "-t", str(item["duration"]), "-vn", "-ac", "1", "-ar", "16000",
            "-f", "s16le", "pipe:1"]
    result = subprocess.run(args, check=True, capture_output=True, timeout=60,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return result.stdout


def verify(root, book, edition, progress, cancelled, full=False):
    setup = runtime()
    if not setup:
        raise StudioError("The local speech checker is unavailable. Check the Whisper installation.")
    folder, items, total = targets(root, book, edition, full=full)
    saved = read(folder / "plan.json")["settings"]
    rules = {**active(saved), **saved.get("replacements", {})}
    if not items:
        raise StudioError("There are no recordings to check.")
    progress(0, len(items), "Preparing the local speech checker")
    checkpoint(cancelled)
    reused = 0
    clips = (chapter_pcm(folder, items, cancelled) if full
             else ((item, clip_pcm(folder, item)) for item in items))
    try:
        with closing(clips), transcripts(root, setup[1]) as transcribe:
            for i, (item, pcm) in enumerate(clips):
                checkpoint(cancelled)
                progress(i, len(items), f"Checking {i+1:,} of {len(items):,}  ·  PDF page {item['pages'][0]}"
                         + (f"  ·  {reused:,} reused" if reused else ""))
                heard, cached = transcribe(pcm)
                reused += int(cached)
                item["heard"] = heard
                item["changes"] = compare(item["expected"], heard)
                if item["changes"] and rules and matches_written_term(item["expected"], heard, rules):
                    item["changes"] = []
                    item["written_match"] = True
    except ImportError as exc:
        raise StudioError("The local worker needs OpenAI Whisper, PyTorch and NumPy to check audio.") from exc
    checkpoint(cancelled)
    result = dict(edition=edition, reviewed=len(items), total=total, reused=reused, full=full,
                  flagged=sum(bool(item["changes"]) for item in items))
    name = "speech-check-full.json" if full else "speech-check.json"
    write(folder / name, dict(**result, samples=items, model="small.en"))
    return result

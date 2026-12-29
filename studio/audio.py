"""One voice per job. Reuse complete WAVs by exact input, never by chapter index."""
import gc
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from time import perf_counter
import wave

import check_audio
import mixing
import music
from narration import compile_chapter
import narration_qa
from pacing import margins, pcm_stream, timeline
from policy import selection, parts, speech
from storage import StudioError, capacity, directory, read, safe, write
import director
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


def export_options(prefs, book):
    saved = prefs.get("export", {}) if isinstance(prefs.get("export"), dict) else {}
    return dict(
        title=str(saved.get("title") or (book["title"] if book else "Audiobook")).strip()[:180] or "Audiobook",
        author=str(saved.get("author") or "").strip()[:120],
        narrator=str(saved.get("narrator") or "").strip()[:120],
        year=str(saved.get("year") or "").strip()[:10],
        cover=str(saved.get("cover") or "").strip(),
        normalize=bool(saved.get("normalize", False)),
        target_lufs=float(saved.get("target_lufs", -19.0)),
        mp3_bitrate=str(saved.get("mp3_bitrate") or "128k"),
        aac_bitrate=str(saved.get("aac_bitrate") or "96k"),
        flac=bool(saved.get("flac", False)),
        transcript=bool(saved.get("transcript", False)),
        copy_to=str(saved.get("copy_to") or "").strip(),
    )


def _has_custom_export(prefs):
    saved = prefs.get("export")
    if not isinstance(saved, dict) or not saved:
        return False
    return any(saved.get(k) for k in ("title", "author", "narrator", "year", "cover",
                                      "normalize", "flac", "transcript")) or (
        saved.get("mp3_bitrate", "96k") not in ("", "96k")
        or saved.get("aac_bitrate", "80k") not in ("", "80k")
    )


def _format_vtt_time(seconds):
    ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02}:{m:02}:{s:02}.{ms:03}"


def _format_srt_time(seconds):
    return _format_vtt_time(seconds).replace(".", ",")


def write_transcripts(folder, number, title, queue, timings, rate):
    """Write sample-accurate WebVTT and SRT reading companions for a chapter."""
    base = f"{number:03} - {filename(title)}"
    vtt_lines = ["WEBVTT", f"NOTE {title}", ""]
    srt_lines = []
    for idx, ((_, text, *_), t) in enumerate(zip(queue, timings), 1):
        start = t["start"] / rate
        end = (t["start"] + t["audio_frames"]) / rate
        if end <= start:
            end = start + 0.1
        vtt_lines.extend((f"{_format_vtt_time(start)} --> {_format_vtt_time(end)}", text, ""))
        srt_lines.extend((str(idx), f"{_format_srt_time(start)} --> {_format_srt_time(end)}", text, ""))
    safe(folder / (base + ".vtt")).write_text("\n".join(vtt_lines), "utf8")
    safe(folder / (base + ".srt")).write_text("\n".join(srt_lines), "utf8")


def encode_chapter(chunks, rate, folder, i, title, book, opts=None):
    mp3 = safe(folder / f"{i:03} - {filename(title)}.mp3")
    m4a = safe(directory(folder / "staging") / f"{i:03}.m4a")
    tmp, tmp2 = safe(mp3.with_suffix(".part.mp3")), safe(m4a.with_suffix(".part.m4a"))
    if not opts:
        ffmpeg(["-f", "s16le", "-ar", rate, "-ac", "1", "-i", "pipe:0", "-map_metadata", "-1",
                "-metadata", f"album={book}", "-metadata", f"title={title}", "-metadata", f"track={i}",
                "-c:a", "libmp3lame", "-b:a", "96k", tmp,
                "-map_metadata", "-1", "-c:a", "aac", "-b:a", "80k", tmp2], chunks)
        os.replace(tmp, mp3)
        os.replace(tmp2, m4a)
        return mp3, m4a

    staging = directory(folder / "staging")
    voice_wav = safe(staging / f"{i:03}.voice.wav")
    flac = safe(folder / f"{i:03} - {filename(title)}.flac") if opts.get("flac") else None
    tmp_flac = safe(flac.with_suffix(".part.flac")) if flac else None
    cover = Path(opts["cover"]) if opts.get("cover") and Path(opts["cover"]).is_file() else None
    try:
        playable(chunks, voice_wav, rate)
        af = []
        if opts.get("normalize"):
            target_lufs = float(opts.get("target_lufs", -19.0))
            target_tp = -1.5 if target_lufs >= -16.5 else -2.0
            stats = mixing.measure_loudness(voice_wav, target_i=target_lufs, target_tp=target_tp)
            af = ["-af", mixing._loudnorm_filter(stats, target_lufs, target_tp)]
        tags = ["-map_metadata", "-1",
                "-metadata", f"album={opts['title']}", "-metadata", f"title={title}",
                "-metadata", f"track={i}"]
        if opts.get("author"):
            tags.extend(["-metadata", f"artist={opts['author']}", "-metadata", f"album_artist={opts['author']}"])
        if opts.get("narrator"):
            tags.extend(["-metadata", f"composer={opts['narrator']}"])
        if opts.get("year"):
            tags.extend(["-metadata", f"date={opts['year']}"])

        args = ["-i", voice_wav]
        if cover:
            args.extend(["-i", cover])
        args.extend(["-map", "0:a"])
        if cover:
            args.extend(["-map", "1:v", "-c:v", "mjpeg", "-id3v2_version", "3",
                         "-metadata:s:v", "title=Cover", "-metadata:s:v", "comment=Cover (front)"])
        args.extend([*tags, *af, "-c:a", "libmp3lame", "-b:a", opts.get("mp3_bitrate", "128k"), tmp])
        args.extend(["-map", "0:a", "-map_metadata", "-1", *af,
                     "-c:a", "aac", "-b:a", opts.get("aac_bitrate", "96k"), tmp2])
        if tmp_flac:
            args.extend(["-map", "0:a", *tags, *af, "-c:a", "flac", tmp_flac])
        ffmpeg(args)
        os.replace(tmp, mp3)
        os.replace(tmp2, m4a)
        if tmp_flac and flac:
            os.replace(tmp_flac, flac)
    finally:
        voice_wav.unlink(missing_ok=True)
        for p in (tmp, tmp2, tmp_flac):
            if p and p.exists():
                p.unlink(missing_ok=True)
    return mp3, m4a


def _remap_timings(timings, src_rate, dst_rate, intro_frames):
    """Translate mono take timings cleanly into a 48 kHz music-mixed chapter timeline."""
    scale = dst_rate / src_rate
    out = []
    for entry in timings:
        start = intro_frames + round(entry["start"] * scale)
        end = intro_frames + round((entry["start"] + entry["frames"]) * scale)
        frames = max(1, end - start)
        audio_frames = min(frames, round(entry["audio_frames"] * scale))
        gap_frames = max(0, frames - audio_frames)
        out.append(dict(entry, start=start, frames=frames, audio_frames=audio_frames,
                        gap_frames=gap_frames))
    return out


def section_marks(chapter, timings):
    """Use only headings present in the audio, in their exact playback order."""
    number = re.match(r"(?i)^chapter\s+(\d+)\b", chapter["title"])
    if not number:
        return []
    section = re.compile(rf"^{number[1]}\.(\d+)\s+[A-Z]")
    rows = {r["id"]: r for r in chapter["rows"]}
    marks = []
    last = 0
    for take in timings:
        row = rows[take["id"]]
        title = row["text"].strip()
        if row["kind"] == "recap" and title.casefold() in {"chapter review", "chapter summary"}:
            if marks:
                marks.append((take["start"], title))
            break
        match = section.match(title)
        if (row["kind"] == "lesson" and match and int(match[1]) > last
                and len(title) <= 110 and not title.endswith((".", "?", "!"))):
            last = int(match[1])
            marks.append((take["start"], title))
    if marks and marks[0][0]:
        marks.insert(0, (0, chapter["title"]))
    return marks if len(marks) > 1 else []


def finish(folder, name, tracks, marks=None, opts=None):
    staging = directory(folder / "staging")
    concat = safe(staging / "book.ffconcat")
    concat.write_text("".join(f"file {p.name}\nduration {samples/rate:.9f}\n"
                              for p, title, samples, rate in tracks), "ascii")
    metadata = safe(staging / "chapters.txt")
    book_name = opts["title"] if opts else name
    display_title = tracks[0][1] if marks and len(tracks) == 1 else book_name
    lines = [";FFMETADATA1", "title=" + escape(display_title), "album=" + escape(book_name)]
    if opts:
        if opts.get("author"):
            lines.append("artist=" + escape(opts["author"]))
            lines.append("album_artist=" + escape(opts["author"]))
        if opts.get("narrator"):
            lines.append("composer=" + escape(opts["narrator"]))
        if opts.get("year"):
            lines.append("date=" + escape(opts["year"]))
    start = 0
    for _, title, samples, rate in tracks:
        points = marks if marks and len(tracks) == 1 else [(0, title)]
        for i, (offset, label) in enumerate(points):
            end = points[i+1][0] if i+1 < len(points) else samples
            lines.extend(("[CHAPTER]", f"TIMEBASE=1/{rate}", f"START={start + offset}",
                          f"END={start + end}", f"title={escape(label)}"))
        start += samples
    metadata.write_text("\n".join(lines) + "\n", "utf8")
    target = safe(folder / ("Book - " + filename(book_name) + ".m4b"))
    tmp = safe(target.with_suffix(".part.m4b"))
    cover = Path(opts["cover"]) if opts and opts.get("cover") and Path(opts["cover"]).is_file() else None
    args = ["-f", "concat", "-safe", "1", "-i", concat, "-f", "ffmetadata", "-i", metadata]
    if cover:
        args.extend(["-i", cover, "-map", "0:a:0", "-map", "2:v:0",
                     "-c:a", "copy", "-c:v", "mjpeg", "-disposition:v:0", "attached_pic"])
    else:
        args.extend(["-map", "0:a:0", "-c:a", "copy"])
    args.extend(["-map_metadata", "1", "-map_chapters", "1", "-movflags", "+faststart", "-f", "mp4", tmp])
    ffmpeg(args)
    os.replace(tmp, target)
    return target


def _copy_deliverables(folder, dest_dir, title):
    dest_root = Path(dest_dir)
    if not dest_root.is_dir():
        return None
    sub = dest_root / filename(title)
    sub.mkdir(parents=True, exist_ok=True)
    for ext in ("*.m4b", "*.mp3", "*.flac", "*.vtt", "*.srt"):
        for src in folder.glob(ext):
            shutil.copy2(src, sub / src.name)
    return sub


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


def _prepare_ai_table_summaries(root, book, prefs, only, progress, cancelled, session):
    """Upgrade selected table_summary rows via cached local Qwen3-VL before compiling narration."""
    if not book or prefs.get("table_summaries") is False:
        return
    if only is not None and not str(only).startswith("table:"):
        return
    chosen = set(prefs.get("chapters", []))
    edits = prefs.get("edits", {})
    targets = []
    for i, ch in enumerate(book.get("chapters", [])):
        if only is None and i not in chosen:
            continue
        if not ch.get("tables"):
            continue
        has_active = any(
            r.get("kind") == "table_summary"
            and (only is None or r["id"] == only)
            and r["id"] not in edits
            and prefs["first"] <= r["page"] <= prefs["last"]
            and (only is not None or r["id"] in prefs.get("overrides", {}) or prefs.get("table_summaries", True))
            for r in ch.get("rows", [])
        )
        if has_active:
            targets.append(ch)
    if not targets:
        return
    pdf_path = read(root / "source.json", {}).get("pdf", "")
    # Unload warm GPU TTS session before running local VLM subprocess so VRAM never collides
    llm = director.discover_director_llm()
    if llm and session is not None and session.engine is not None and hasattr(session, "release"):
        session.release()
    for ch in targets:
        if cancelled():
            raise StudioError("Stopped.")
        summaries = director.summarize_chapter_tables(
            pdf_path, book["title"], ch["title"], ch,
            root=root, use_llm=True, skip_ids=edits.keys(),
            progress=progress, cancelled=cancelled,
        )
        if summaries:
            for r in ch.get("rows", []):
                if r.get("kind") == "table_summary" and r["id"] in summaries:
                    r["text"] = summaries[r["id"]]
                    r["words"] = len(r["text"].split())
                    r["ai_summary"] = True


def _whisper_gpu_model_path():
    """Return local Whisper small.en path if in-process GPU Whisper is ready, else None."""
    setup = check_audio.runtime()
    if not setup:
        return None
    try:
        import torch
        import whisper  # noqa: F401
        if not torch.cuda.is_available() or torch.cuda.mem_get_info()[0] < 3 * 2**30:
            return None
    except Exception:
        return None
    return setup[1]


def _synthesize_verified_take(engine, text, target_wav, base_seed, voice, page,
                              checkpoint, retry_offset=0, prefer_split=False):
    """Synthesize one take with Layer 1 Acoustic QA and up to 3 self-healing attempts (salted seeds + split)."""
    target_wav = Path(target_wav)
    best_tmp = None
    best_qa = None
    best_stats = None
    total_elapsed = 0.0
    retries_used = 0
    last_err = None

    sub_parts = narration_qa.split_for_retry(text)
    can_split = len(sub_parts) >= 2
    strategies = (
        ("split", "seed_a", "seed_b") if (prefer_split and can_split)
        else ("seed_0", "seed_a", "split" if can_split else "seed_b")
    )
    seed_salts = {
        "seed_0": (base_seed + retry_offset * 7919) & 0x7FFFFFFF,
        "seed_a": (base_seed ^ 0x4E3779B9 ^ (retry_offset * 104729)) & 0x7FFFFFFF,
        "seed_b": (base_seed ^ 0x217CC1B7 ^ (retry_offset * 224737)) & 0x7FFFFFFF,
    }

    temp_files = []
    try:
        for attempt_idx, mode in enumerate(strategies):
            checkpoint()
            cand = safe(target_wav.with_suffix(f".try{attempt_idx}.wav"))
            temp_files.append(cand)
            t0 = perf_counter()
            try:
                if mode == "split":
                    part_wavs = []
                    for p_idx, sub_txt in enumerate(sub_parts):
                        checkpoint()
                        sub_p = safe(target_wav.with_suffix(f".try{attempt_idx}.p{p_idx}.wav"))
                        temp_files.append(sub_p)
                        sub_seed = (seed_salts["seed_a"] + (p_idx + 1) * 31337) & 0x7FFFFFFF
                        engine.speak(sub_txt, sub_p, sub_seed)
                        if not inspect_wav(sub_p):
                            raise StudioError("Sub-passage produced invalid WAV.")
                        part_wavs.append(sub_p)
                    narration_qa.concat_wavs(part_wavs, cand)
                else:
                    engine.speak(text, cand, seed_salts[mode])
            except StudioError as exc:
                last_err = exc
                retries_used += 1
                continue
            finally:
                total_elapsed += perf_counter() - t0

            stats = inspect_wav(cand)
            if not stats:
                last_err = StudioError(f"The voice produced invalid audio on page {page}. Retry this passage.")
                retries_used += 1
                continue

            qa = narration_qa.inspect_take_audio(cand, text, voice=voice)
            if qa["ok"]:
                os.replace(cand, target_wav)
                return stats, qa, total_elapsed, retries_used, mode

            retries_used += 1
            # Keep the strictly best fallback candidate (fewest issues, then duration ratio closest to 1.0)
            score = (len(qa["issues"]), abs(qa["ratio"] - 1.0))
            best_score = (len(best_qa["issues"]), abs(best_qa["ratio"] - 1.0)) if best_qa else (999, 999.0)
            if score < best_score:
                best_tmp, best_qa, best_stats = cand, qa, stats

        if best_tmp and best_stats:
            os.replace(best_tmp, target_wav)
            return best_stats, best_qa, total_elapsed, retries_used, "best_fallback"
        if last_err:
            raise last_err
        raise StudioError(f"The voice produced invalid audio on page {page}. Retry this passage.")
    finally:
        for tf in temp_files:
            if tf.exists():
                tf.unlink(missing_ok=True)


def _release_engine(engine, session):
    """Unload any resident GPU TTS model so Whisper ASR or ACE-Step never collides on VRAM."""
    if session is not None and hasattr(session, "release"):
        session.release()
    if engine is not None:
        del engine
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass
    return None


def _run_chapter_whisper_qa_and_heal(
    root, queue, paths, records, voice, identity, prefs, session,
    progress, checkpoint, cancelled, acoustic_retried=0,
):
    """Layer 2: Audit all chapter takes with local Whisper GPU and automatically re-record any failed takes."""
    qa_enabled = bool(prefs.get("narration_qa", True))
    takes_dir = directory(root / "takes")
    healed_details = []
    whisper_model = _whisper_gpu_model_path() if (qa_enabled and voice.startswith("qwen:")) else None

    if not whisper_model:
        # Fast Layer 1 summary when Whisper GPU isn't active in this process
        remaining = []
        for idx, ((code, text, pages, ids, after), wav_p) in enumerate(zip(queue, paths)):
            res = narration_qa.inspect_take_audio(wav_p, text, voice=voice)
            if not res["ok"]:
                remaining.append(dict(
                    index=idx, code=code, pages=list(pages or []),
                    expected=text[:160], duration=res["duration"],
                    expected_duration=res["expected"], issues=res["issues"],
                ))
        return dict(
            mode="acoustic_only",
            overall="FAIL" if remaining else "PASS",
            total_takes=len(queue),
            whisper_audited=0,
            acoustic_retried=acoustic_retried,
            whisper_healed=0,
            failed_count=len(remaining),
            healed_details=[],
            remaining_issues=remaining,
        )

    takes_info = [
        dict(index=idx, code=code, path=str(wav_p), text=text, pages=list(pages or []))
        for idx, ((code, text, pages, ids, after), wav_p) in enumerate(zip(queue, paths))
    ]
    audit = narration_qa.audit_takes_whisper(
        root, takes_info, whisper_model, voice=voice, progress=progress, cancelled=cancelled,
    )
    failed = list(audit["issues"])
    healed_count = 0

    if failed:
        # Cap automatic heal batch to 20 takes per chapter so a corrupted model never loops endlessly
        to_heal = failed[:20]
        progress(0, len(to_heal), f"Whisper QA flagged {len(failed)} passage(s) — auto-healing with Mira…")
        heal_engine = None
        recheck_infos = []
        staged_heals = {}
        try:
            if session is not None:
                heal_engine = session.acquire(voice, identity, prefs.get("gpu_graphs", True))
            else:
                heal_engine = speaker.load(voice, accelerate=prefs.get("gpu_graphs", True))

            for h_i, item in enumerate(to_heal):
                checkpoint()
                idx = item["index"]
                code, text, pages, ids, after = queue[idx]
                pg = (pages or ["?"])[0]
                rsn = "; ".join(iss.get("code", "glitch") for iss in item.get("issues", []))
                progress(h_i, len(to_heal), f"Auto-healing passage {h_i + 1}/{len(to_heal)} (p.{pg}: {rsn})…")
                cand_wav = safe(takes_dir / f"{code}.heal.wav")
                try:
                    stats, qa1, _, _, mode_used = _synthesize_verified_take(
                        heal_engine, text, cand_wav, int(code[:8], 16), voice, pg,
                        checkpoint, retry_offset=7, prefer_split=True,
                    )
                    staged_heals[idx] = (cand_wav, stats, rsn, mode_used)
                    recheck_infos.append(dict(
                        index=idx, code=code, path=str(cand_wav), text=text, pages=list(pages or []),
                    ))
                except Exception as exc:
                    if cand_wav.exists():
                        cand_wav.unlink(missing_ok=True)
                    healed_details.append(dict(
                        index=idx, page=pg, reason=rsn, outcome=f"heal synthesis error: {exc}",
                    ))
        finally:
            heal_engine = _release_engine(heal_engine, session)

        if recheck_infos:
            progress(0, len(recheck_infos), f"Re-verifying {len(recheck_infos)} healed passage(s) with Whisper…")
            re_audit = narration_qa.audit_takes_whisper(
                root, recheck_infos, whisper_model, voice=voice, progress=progress, cancelled=cancelled,
            )
            re_by_idx = {e["index"]: e for e in re_audit["entries"]}
            orig_by_idx = {e["index"]: e for e in failed}
            still_failed = {e["index"]: e for e in failed}

            for idx, (cand_wav, stats, rsn, mode_used) in staged_heals.items():
                orig_e = orig_by_idx[idx]
                new_e = re_by_idx.get(idx)
                pg = (orig_e.get("pages") or ["?"])[0]
                improved = new_e is not None and (
                    new_e["ok"]
                    or len(new_e["issues"]) < len(orig_e["issues"])
                    or (len(new_e["issues"]) == len(orig_e["issues"])
                        and new_e["untranscribed_tail_s"] < orig_e["untranscribed_tail_s"] - 1.0)
                )
                if improved:
                    dst = paths[idx]
                    os.replace(cand_wav, dst)
                    count, current_rate, head, tail = stats
                    records[idx]["count"] = count
                    records[idx]["head"] = head
                    records[idx]["tail"] = tail
                    healed_count += 1
                    if new_e["ok"]:
                        still_failed.pop(idx, None)
                        healed_details.append(dict(
                            index=idx, page=pg, reason=rsn, outcome=f"PASS ({mode_used})",
                        ))
                    else:
                        still_failed[idx] = new_e
                        healed_details.append(dict(
                            index=idx, page=pg, reason=rsn, outcome=f"improved ({mode_used})",
                        ))
                else:
                    if cand_wav.exists():
                        cand_wav.unlink(missing_ok=True)
                    healed_details.append(dict(
                        index=idx, page=pg, reason=rsn, outcome="kept original (retry did not improve)",
                    ))
            failed = list(still_failed.values())

    return dict(
        mode=audit["mode"],
        model=audit.get("model", ""),
        overall="FAIL" if failed else "PASS",
        total_takes=len(queue),
        whisper_audited=audit["audited"],
        whisper_cached=audit["cached"],
        acoustic_retried=acoustic_retried,
        whisper_healed=healed_count,
        failed_count=len(failed),
        healed_details=healed_details,
        remaining_issues=failed,
    )


def _merge_chapter_qa_reports(reports):
    """Aggregate per-chapter narration QA dicts into one export-level summary."""
    if not reports:
        return dict(mode="acoustic_only", overall="PASS", total_takes=0,
                    whisper_audited=0, acoustic_retried=0, whisper_healed=0,
                    failed_count=0, healed_details=[], remaining_issues=[])
    modes = [r.get("mode", "acoustic_only") for r in reports]
    mode = next((m for m in modes if m.startswith("whisper")), modes[0])
    remaining = [iss for r in reports for iss in (r.get("remaining_issues") or [])]
    healed = [h for r in reports for h in (r.get("healed_details") or [])]
    return dict(
        mode=mode,
        overall="FAIL" if remaining else "PASS",
        total_takes=sum(int(r.get("total_takes", 0)) for r in reports),
        whisper_audited=sum(int(r.get("whisper_audited", 0)) for r in reports),
        whisper_cached=sum(int(r.get("whisper_cached", 0)) for r in reports),
        acoustic_retried=sum(int(r.get("acoustic_retried", 0)) for r in reports),
        whisper_healed=sum(int(r.get("whisper_healed", 0)) for r in reports),
        failed_count=len(remaining),
        healed_details=healed,
        remaining_issues=remaining,
    )


def render(root, book, prefs, voice, progress, only=None, cancelled=lambda: False,
           session=None, trial=None, mix_music=False):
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
        _prepare_ai_table_summaries(root, book, prefs, only, progress, cancelled, session)
        workload = compile_work(book, prefs, identity, only)
    size = sum(len(queue) for _, _, queue in workload)
    pace = prefs.get("pace", "Natural")
    music_cfg = music.defaults(prefs)
    use_music = bool(music_cfg["enabled"]) if only is None else bool(mix_music)
    custom_export = _has_custom_export(prefs) if only is None else False
    opts = export_options(prefs, book) if (use_music or custom_export) else None

    # Pre-resolve and generate any needed background music beds BEFORE loading the GPU narrator
    # so ACE-Step 1.5 and Qwen3-TTS never compete for GPU VRAM.
    beds = {}
    music_summary = None
    if use_music:
        bed_keys = ([i for i, _, _ in workload] if (only is None and music_cfg["vary_chapters"])
                    else [workload[0][0] if (only is not None and music_cfg["vary_chapters"]) else None])
        # If an uncached GPU music bed is needed while a GPU TTS session is warm, unload TTS first.
        if session is not None and session.engine is not None and music_cfg["engine"] == "acestep":
            needs_gen = any(
                not music.inspect_music_wav(safe(directory(root.parents[1] / "music") /
                                                 f"{music.resolve_spec(book, prefs, ci)['cache_key']}.wav"))
                for ci in bed_keys
            )
            if needs_gen and hasattr(session, "release"):
                session.release()
        for ci in dict.fromkeys(bed_keys):
            checkpoint()
            beds[ci] = music.ensure_bed(book, prefs, progress, cancelled, chapter_index=ci)
        first_bed = next(iter(beds.values()))
        music_summary = dict(
            engine=first_bed["engine"],
            mood=first_bed["mood_title"],
            balance=music_cfg["balance"],
            target_lufs=music_cfg["target_lufs"],
            cached=all(b["cached"] for b in beds.values()),
        )

    if not use_music and not custom_export:
        plan = signature("edition-2", workload, voice, pace)[:12]
    else:
        bed_sig = [(ci, b["spec"]["cache_key"]) for ci, b in sorted(beds.items(), key=lambda kv: -1 if kv[0] is None else kv[0])]
        plan = signature("edition-3", workload, voice, pace, bed_sig,
                         music_cfg if use_music else None, opts)[:12]

    engine = None
    tracks, index = [], []
    processed = reused = 0
    rate = None
    audio_seconds = render_seconds = 0.0
    warm_start = False

    def performance():
        base = "Saved recordings" if engine is None else getattr(engine, "backend", "Windows")
        if engine is not None and render_seconds and voice.startswith("qwen:"):
            base = f"{base}  ·  {audio_seconds / render_seconds:.2f}× real time"
        if music_summary:
            return f"{base}  ·  {music_summary['mood']} ({music_summary['balance']})"
        return base

    def result(path, copied_to=None):
        payload = dict(path=str(path), reused=reused, total=size, performance=performance(),
                       audio_seconds=audio_seconds, render_seconds=render_seconds, warm_start=warm_start)
        if music_summary:
            payload["music"] = music_summary
        if chapter_qa_reports:
            payload["narration_qa"] = _merge_chapter_qa_reports(chapter_qa_reports)
        if copied_to:
            payload["copied_to"] = str(copied_to)
        return payload

    if only is None:
        folder = directory(root / "exports" / plan)
        # Keep the exact script and edition key that produced this export even after later edits.
        write(folder / "plan.json", dict(
            title=(opts["title"] if opts else book["title"]),
            voice=voice, settings=prefs, work=workload, edition_key=plan,
            music=music_summary,
        ))
    narration_qa_enabled = bool(prefs.get("narration_qa", True))
    chapter_qa_reports = []
    for number, (i, title, queue) in enumerate(workload, 1):
        paths, records = [], []
        ch_acoustic_retried = 0
        for code, text, pages, ids, after in queue:
            page = pages[0]
            checkpoint()
            path = safe(takes / (code + ".wav"))
            stats = inspect_wav(path) if path.exists() else None
            # Reject previously cached takes that fail Layer 1 Acoustic QA (e.g. legacy 70s gargles!)
            if stats and narration_qa_enabled and voice.startswith("qwen:"):
                cached_qa = narration_qa.inspect_take_audio(path, text, voice=voice)
                if not cached_qa["ok"]:
                    stats = None
                    ch_acoustic_retried += 1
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
                if narration_qa_enabled and voice.startswith("qwen:"):
                    stats, _, elapsed, retries_used, _ = _synthesize_verified_take(
                        engine, text, tmp, int(code[:8], 16), voice, page, checkpoint,
                    )
                    ch_acoustic_retried += retries_used
                else:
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

        # Layer 2: Automatic Whisper GPU audit + self-healing pass BEFORE mixing music & encoding!
        if only is None and narration_qa_enabled:
            if voice.startswith("qwen:") and _whisper_gpu_model_path() is not None:
                engine = _release_engine(engine, session)
            ch_qa = _run_chapter_whisper_qa_and_heal(
                root, queue, paths, records, voice, identity, prefs, session,
                progress, checkpoint, cancelled, acoustic_retried=ch_acoustic_retried,
            )
            ch_qa["chapter"] = title
            chapter_qa_reports.append(ch_qa)
            narration_qa.write_narration_qa_report(folder, _merge_chapter_qa_reports(chapter_qa_reports))

        samples, timings = timeline(records, rate, pace)
        chunks = pcm_stream(paths, timings, checkpoint)
        if only is not None:
            if use_music:
                voice_tmp = safe(root / ("preview-voice-" + plan + ".wav"))
                target = safe(root / ("preview-mixed-" + plan + ".wav"))
                bed = beds[i if music_cfg["vary_chapters"] else None]
                try:
                    playable(chunks, voice_tmp, rate)
                    progress(size, size, f"Balancing narration with {bed['mood_title']} music")
                    mixing.mix_preview(voice_tmp, bed["path"], target, music_cfg)
                finally:
                    voice_tmp.unlink(missing_ok=True)
                return result(target)
            target = safe(root / ("preview-" + plan + ".wav"))
            playable(chunks, target, rate)
            return result(target)

        if use_music:
            bed = beds[i if music_cfg["vary_chapters"] else None]
            progress(processed, size, f"Balancing music & saving chapter {number} of {len(workload)}")
            mp3 = safe(folder / f"{number:03} - {filename(title)}.mp3")
            staging = directory(folder / "staging")
            m4a = safe(staging / f"{number:03}.m4a")
            voice_wav = safe(staging / f"{number:03}.voice.wav")
            flac = safe(folder / f"{number:03} - {filename(title)}.flac") if opts["flac"] else None
            meta = dict(album=opts["title"], title=title, track=str(number),
                        artist=opts["author"], album_artist=opts["author"],
                        composer=opts["narrator"], date=opts["year"])
            try:
                playable(chunks, voice_wav, rate)
                mixed = mixing.mix_and_encode_chapter(
                    voice_wav, bed["path"], mp3, m4a, meta, music_cfg,
                    flac_path=flac, cover_path=opts["cover"] or None,
                    mp3_bitrate=opts["mp3_bitrate"], aac_bitrate=opts["aac_bitrate"],
                )
            finally:
                voice_wav.unlink(missing_ok=True)
            out_rate = mixed["rate"]
            out_samples = mixed["samples"]
            out_timings = _remap_timings(timings, rate, out_rate, mixed["intro_frames"])
            tracks.append((m4a, title, out_samples, out_rate))
            index.append(dict(chapter=i, title=title, file=mp3.name, rate=out_rate,
                              intro_frames=mixed["intro_frames"], outro_frames=mixed["outro_frames"],
                              music_mood=bed["mood_title"], timeline=out_timings))
        else:
            progress(processed, size, f"Saving chapter {number} of {len(workload)}")
            mp3, m4a = encode_chapter(chunks, rate, folder, number, title,
                                      opts["title"] if opts else book["title"], opts=opts)
            out_rate, out_samples, out_timings = rate, samples, timings
            tracks.append((m4a, title, out_samples, out_rate))
            index.append(dict(chapter=i, title=title, file=mp3.name, rate=out_rate, timeline=out_timings))
        if opts and opts.get("transcript"):
            write_transcripts(folder, number, title, queue, out_timings, out_rate)
        write(folder / "index.json", index)

    checkpoint()
    progress(processed, size, "Adding audiobook chapter markers")
    single = len(tracks) == 1 and book["structured"]
    marks = section_marks(book["chapters"][index[0]["chapter"]], index[0]["timeline"]) if single else []
    target = finish(folder, opts["title"] if opts else book["title"], tracks, marks, opts=opts)
    for m4a, *_ in tracks:
        m4a.unlink(missing_ok=True)
    copied = _copy_deliverables(folder, opts["copy_to"], opts["title"]) if opts and opts.get("copy_to") else None
    return result(target, copied_to=copied)

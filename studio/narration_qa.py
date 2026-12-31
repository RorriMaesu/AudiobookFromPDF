"""Automated Spoken Narration QA & Self-Healing Engine.

Three-layer defense against neural TTS glitches (runaway post-EOS gargling,
acoustic collapse/drones, silent stalls, truncated passages, dropped sentences,
and gibberish bursts):

  Layer 1 — Instant Per-Take Acoustic Guard (<2 ms/take, pure NumPy):
            Runs on every newly recorded AND cached take before acceptance.
  Layer 2 — Full-Chapter Local Whisper GPU ASR Audit + Self-Heal:
            Transcribes raw takes (cached in SQLite by WAV SHA-256), detects
            untranscribed gargle tails, skipped clauses, repetition loops, and
            low-confidence gibberish, and auto-re-records failed takes.
  Layer 3 — Export QA Report (`Narration-QA.json`) consumed by director.py to
            block broken audio from ever uploading to YouTube.
"""
from contextlib import closing
from difflib import SequenceMatcher
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import wave

import numpy as np

from policy import SPOKEN_SENTENCE, clause_cut
import speech_diff
from storage import StudioError, read, safe, write


# Empirically calibrated from >2,500 Qwen3-TTS Mira passages (median 15.8 chars/s, p5=13.5, p95=17.8)
QWEN_CHARS_PER_SEC = 15.5
DEFAULT_CHARS_PER_SEC = 14.5


def expected_duration(text, voice=""):
    """Estimate natural spoken duration in seconds for a passage."""
    clean = " ".join(str(text or "").split()).strip()
    cps = QWEN_CHARS_PER_SEC if str(voice or "").startswith("qwen:") else DEFAULT_CHARS_PER_SEC
    return max(0.75, len(clean) / cps + 0.35)


def token_budget(text, voice="qwen:Mira"):
    """Compute a tight but generous Qwen3-TTS 12.5 Hz token budget that stops 70s runaways early."""
    exp = expected_duration(text, voice=voice)
    # 2.1x expected duration + 3.0s safety margin at 12.5 tokens/sec (bounded to [120, 700])
    return max(120, min(700, int(round((exp * 2.1 + 3.0) * 12.5))))


def _read_pcm16_mono(wav_path):
    """Read a 16-bit mono WAV into float32 [-1, 1] and sample rate, or raise ValueError."""
    p = Path(wav_path)
    if not p.is_file():
        raise ValueError("WAV file missing")
    with wave.open(str(p), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("Unsupported WAV format (expected 16-bit mono)")
        sr = w.getframerate()
        n = w.getnframes()
        if sr < 8000 or n <= 0:
            raise ValueError("Empty or invalid WAV stream")
        raw = w.readframes(n)
    if len(raw) != n * 2:
        raise ValueError("Truncated WAV payload")
    arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return arr, sr


def _active_bounds(arr, sr, threshold=0.012):
    """Return (first_active_sec, last_active_sec, max_internal_silence_sec, active_rms)."""
    hop = max(1, int(sr * 0.10))
    nf = len(arr) // hop
    if nf < 1:
        rms = float(np.sqrt(np.mean(arr ** 2) + 1e-12))
        return 0.0, len(arr) / sr, 0.0, rms
    frames = arr[:nf * hop].reshape(nf, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    active = rms > threshold
    if not np.any(active):
        return 0.0, 0.0, len(arr) / sr, float(np.mean(rms))
    fa = int(np.argmax(active))
    la = int(nf - 1 - np.argmax(active[::-1]))
    cur = best = 0
    for a in active[fa:la + 1]:
        if not a:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return fa * 0.10, (la + 1) * 0.10, best * 0.10, float(np.mean(rms[active]))


def inspect_take_audio(wav_path, text, voice=""):
    """Layer 1: Fast deterministic acoustic QA check (<2 ms/take) for a single take WAV."""
    exp = expected_duration(text, voice=voice)
    words = len(str(text or "").split())
    issues = []

    try:
        arr, sr = _read_pcm16_mono(wav_path)
    except Exception as exc:
        return dict(
            ok=False, severity="FAIL", duration=0.0, expected=round(exp, 2), ratio=0.0,
            issues=[dict(code="corrupt_audio", severity="FAIL", detail=str(exc))],
            metrics={},
        )

    dur = len(arr) / float(sr)
    ratio = dur / max(0.2, exp)
    if not np.isfinite(arr).all():
        issues.append(dict(code="corrupt_audio", severity="FAIL", detail="Non-finite audio samples."))

    peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
    rms_all = float(np.sqrt(np.mean(arr ** 2) + 1e-12)) if len(arr) else 0.0
    clipped = float(np.mean(np.abs(arr) >= 0.995)) if len(arr) else 0.0
    dc_offset = abs(float(np.mean(arr))) if len(arr) else 0.0
    act_start, act_end, max_sil_s, act_rms = _active_bounds(arr, sr)

    if peak < 0.03 or rms_all < 0.004:
        issues.append(dict(
            code="near_silent", severity="FAIL",
            detail=f"Audio is silent or nearly inaudible (peak={peak:.3f}, rms={rms_all:.4f}).",
        ))
    if clipped >= 0.02:
        issues.append(dict(
            code="severe_clipping", severity="FAIL",
            detail=f"Severe digital clipping detected ({clipped * 100:.1f}% full-scale samples).",
        ))
    if dc_offset > 0.12:
        issues.append(dict(
            code="dc_offset", severity="FAIL",
            detail=f"Abnormal DC offset ({dc_offset:.2f}) indicates corrupted waveform.",
        ))

    # Runaway duration / post-EOS gargling guard (e.g. 71.9s take for an 18s sentence!)
    if words <= 5:
        if dur > max(6.0, exp * 2.4 + 2.5):
            issues.append(dict(
                code="runaway_duration", severity="FAIL",
                detail=f"Short passage ran for {dur:.1f}s (expected ~{exp:.1f}s, {ratio:.2f}x).",
            ))
    elif dur > max(9.0, exp * 1.75) and (dur - exp) > 3.5:
        issues.append(dict(
            code="runaway_duration", severity="FAIL",
            detail=f"Runaway duration {dur:.1f}s vs expected ~{exp:.1f}s ({ratio:.2f}x) — likely post-EOS noise or loop.",
        ))

    # Truncated / dropped speech guard
    if words >= 7 and dur < exp * 0.48 and (exp - dur) > 2.2:
        issues.append(dict(
            code="truncated_duration", severity="FAIL",
            detail=f"Passage cut short at {dur:.1f}s vs expected ~{exp:.1f}s ({ratio:.2f}x).",
        ))

    # Internal dead-air stall inside active speech span
    if max_sil_s >= 2.4:
        issues.append(dict(
            code="internal_silence", severity="FAIL",
            detail=f"Dead-air stall of {max_sil_s:.1f}s inside spoken passage.",
        ))

    # Sustained spectral freeze (robotic drone / frozen vowel) or periodic gargle loop
    max_stuck_s = 0.0
    max_lag_sim = 0.0
    win = max(1, int(sr * 0.25))
    nw = len(arr) // win
    if nw >= 8:
        wf = arr[:nw * win].reshape(nw, win)
        wrms = np.sqrt(np.mean(wf ** 2, axis=1) + 1e-12)
        wspec = np.abs(np.fft.rfft(wf, axis=1))
        wspec = wspec / (np.linalg.norm(wspec, axis=1, keepdims=True) + 1e-9)
        sim = np.sum(wspec[:-1] * wspec[1:], axis=1)
        stuck = (wrms[:-1] > 0.018) & (wrms[1:] > 0.018) & (sim > 0.91)
        cur = best = 0
        for s in stuck:
            cur = cur + 1 if s else 0
            if cur > best:
                best = cur
        max_stuck_s = best * 0.25
        if max_stuck_s >= 2.25:
            issues.append(dict(
                code="acoustic_collapse", severity="FAIL",
                detail=f"Sustained tonal drone/collapse lasting {max_stuck_s:.1f}s.",
            ))
        # Periodic spectral repetition (gargle/babble loop) when duration also stretched
        if dur > max(8.0, exp * 1.32) and np.sum(wrms > 0.015) >= 12:
            act_specs = wspec[wrms > 0.015]
            for lag in (2, 3, 4, 5, 6):
                if len(act_specs) > lag + 6:
                    ls = np.sum(act_specs[:-lag] * act_specs[lag:], axis=1)
                    roll = np.convolve(ls, np.ones(6) / 6.0, mode="valid")
                    max_lag_sim = max(max_lag_sim, float(np.max(roll)))
            if max_lag_sim >= 0.87:
                issues.append(dict(
                    code="acoustic_loop", severity="FAIL",
                    detail=f"Repetitive spectral loop/gargle detected (sim={max_lag_sim:.2f}, {dur:.1f}s vs ~{exp:.1f}s).",
                ))

    has_fail = any(i["severity"] == "FAIL" for i in issues)
    severity = "FAIL" if has_fail else ("WARN" if issues else "PASS")
    return dict(
        ok=not has_fail,
        severity=severity,
        duration=round(dur, 2),
        expected=round(exp, 2),
        ratio=round(ratio, 2),
        issues=issues,
        metrics=dict(
            peak=round(peak, 4), rms=round(rms_all, 4), active_rms=round(act_rms, 4),
            clipped_pct=round(clipped * 100.0, 3), max_silence_s=round(max_sil_s, 2),
            active_start_s=round(act_start, 2), active_end_s=round(act_end, 2),
            max_stuck_s=round(max_stuck_s, 2), max_lag_sim=round(max_lag_sim, 3),
        ),
    )


def split_for_retry(text):
    """Split a stubborn passage into 2 shorter natural sub-passages for self-healing retry."""
    clean = " ".join(str(text or "").split()).strip()
    if len(clean) < 70:
        return [clean]
    sents = [s.strip() for s in SPOKEN_SENTENCE.split(clean) if s.strip()]
    if len(sents) >= 2:
        # Group sentences into two balanced halves
        mid = len(clean) / 2.0
        acc = 0
        split_idx = 1
        best_dist = float("inf")
        for i in range(1, len(sents)):
            acc += len(sents[i - 1]) + 1
            dist = abs(acc - mid)
            if dist < best_dist:
                best_dist = dist
                split_idx = i
        left = " ".join(sents[:split_idx]).strip()
        right = " ".join(sents[split_idx:]).strip()
        if left and right:
            return [left, right]
    # Single long sentence: split cleanly at a natural clause boundary near the midpoint
    cut = clause_cut(clean, max(50, int(len(clean) * 0.58)))
    if cut and 25 <= cut <= len(clean) - 25:
        left = clean[:cut].strip()
        right = clean[cut:].strip()
        if left and right:
            return [left, right]
    return [clean]


def concat_wavs(wav_paths, target_path, pause_sec=0.18):
    """Concatenate validated mono 16-bit WAV sub-takes with a crisp natural speech breath."""
    chunks = []
    rate = None
    for p in wav_paths:
        arr, sr = _read_pcm16_mono(p)
        if rate is None:
            rate = sr
        elif sr != rate:
            raise StudioError("Sub-take sample rate mismatch during retry merge.")
        # Trim excessive outer dead air (>80ms) between stitched sub-takes
        act_s, act_e, _, _ = _active_bounds(arr, sr, threshold=0.008)
        lo = max(0, int((act_s - 0.05) * sr))
        hi = min(len(arr), int((act_e + 0.08) * sr))
        seg = arr[lo:hi] if hi > lo else arr
        # 5ms linear micro-fade at edges to prevent clicks
        fade = min(int(sr * 0.005), len(seg) // 4)
        if fade > 1:
            ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
            seg = seg.copy()
            seg[:fade] *= ramp
            seg[-fade:] *= ramp[::-1]
        chunks.append(seg)
    gap = np.zeros(int(rate * pause_sec), dtype=np.float32)
    merged = []
    for idx, ch in enumerate(chunks):
        if idx > 0:
            merged.append(gap)
        merged.append(ch)
    out = np.clip(np.concatenate(merged), -1.0, 1.0)
    pcm = (out * 32767.0).astype("<i2").tobytes()
    tmp = safe(Path(target_path).with_suffix(".stitch.wav"))
    with wave.open(str(tmp), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        w.writeframes(pcm)
    os.replace(tmp, target_path)


def _norm_compare_tokens(text):
    """Normalize spoken text tokens for resilient Whisper vs script comparison."""
    s = str(text or "")
    s = s.replace("%", " percent ").replace("–", " ").replace("—", " ").replace("-", " ")
    s = re.sub(r"['’]", "", s)
    return speech_diff.tokens(s)


def _filter_whisper_padding_hallucinations(segs, wav_dur):
    """Drop phantom Whisper segments hallucinated inside Whisper's 30s zero-padding past wav_dur."""
    valid = []
    for s in (segs or []):
        start = float(s.get("start", 0.0))
        end = float(s.get("end", 0.0))
        logp = float(s.get("avg_logprob", 0.0))
        # A real spoken segment cannot start after the WAV has already ended!
        if start >= wav_dur - 0.12:
            continue
        # Whisper sometimes hallucinates multi-second text overshooting the WAV end at very low logprob
        if end > wav_dur + 1.2 and logp < -0.95:
            continue
        valid.append(dict(s, end=min(end, wav_dur)))
    return valid


def evaluate_whisper_result(expected_text, wav_dur, active_start, active_end, active_arr, sr, whisper_res, voice=""):
    """Evaluate a Whisper transcription + timestamps against expected script & waveform energy."""
    raw_segs = list((whisper_res or {}).get("segments") or [])
    segs = _filter_whisper_padding_hallucinations(raw_segs, wav_dur) if raw_segs else []
    if raw_segs and len(segs) < len(raw_segs):
        heard = " ".join(str(s.get("text") or "").strip() for s in segs).strip()
    else:
        heard = str((whisper_res or {}).get("text") or "").strip()
    exp_toks = _norm_compare_tokens(expected_text)
    hrd_toks = _norm_compare_tokens(heard)

    sim = SequenceMatcher(None, exp_toks, hrd_toks).ratio() if exp_toks else 1.0
    char_sim = SequenceMatcher(None, " ".join(exp_toks), " ".join(hrd_toks)).ratio() if exp_toks else 1.0
    coverage = len(hrd_toks) / max(1, len(exp_toks))
    first_speech = float(segs[0].get("start", 0.0)) if segs else 0.0
    last_speech = float(segs[-1].get("end", 0.0)) if segs else 0.0
    min_logp = min((float(s.get("avg_logprob", 0.0)) for s in segs), default=-2.0 if not heard else 0.0)
    max_comp = max((float(s.get("compression_ratio", 1.0)) for s in segs), default=1.0)

    issues = []

    # 1. Post-speech gargling / non-speech audio tail (THE classic Qwen3-TTS failure!)
    untranscribed_tail = max(0.0, active_end - last_speech)
    tail_rms = 0.0
    if untranscribed_tail >= 2.2 and sr > 0 and active_arr is not None:
        i0 = min(len(active_arr), int((last_speech + 0.35) * sr))
        i1 = min(len(active_arr), int(active_end * sr))
        if i1 > i0:
            tail_rms = float(np.sqrt(np.mean(active_arr[i0:i1] ** 2) + 1e-12))
    if untranscribed_tail >= 2.5 and tail_rms > 0.014:
        issues.append(dict(
            code="gargle_tail", severity="FAIL",
            detail=f"{untranscribed_tail:.1f}s of audible non-speech/gargling after speech ended at {last_speech:.1f}s (rms={tail_rms:.3f}).",
        ))

    # 2. Pre-speech gargling / non-speech lead-in
    untranscribed_head = max(0.0, first_speech - active_start) if segs else 0.0
    head_rms = 0.0
    if untranscribed_head >= 2.2 and sr > 0 and active_arr is not None:
        i0 = max(0, int(active_start * sr))
        i1 = min(len(active_arr), int(max(0.0, first_speech - 0.35) * sr))
        if i1 > i0:
            head_rms = float(np.sqrt(np.mean(active_arr[i0:i1] ** 2) + 1e-12))
    if untranscribed_head >= 2.5 and head_rms > 0.014:
        issues.append(dict(
            code="gargle_head", severity="FAIL",
            detail=f"{untranscribed_head:.1f}s of audible non-speech noise before speech began at {first_speech:.1f}s.",
        ))

    # 3. Empty transcription on non-trivial passage
    if len(exp_toks) >= 3 and not hrd_toks:
        issues.append(dict(
            code="unintelligible_speech", severity="FAIL",
            detail="Whisper detected no intelligible English words in this passage.",
        ))

    # 4. Repetition / stutter loop detected by Whisper gzip compression ratio
    if len(exp_toks) >= 8 and max_comp > 2.40:
        issues.append(dict(
            code="speech_repeat_loop", severity="FAIL",
            detail=f"Repetitive speech loop detected (compression_ratio={max_comp:.2f}).",
        ))

    # 5. Dropped sentences, hallucinated text, or severe garbling (only on >= 6 words to avoid heading noise)
    if len(exp_toks) >= 6:
        if coverage < 0.68:
            issues.append(dict(
                code="dropped_words", severity="FAIL",
                detail=f"Missing spoken words ({len(hrd_toks)}/{len(exp_toks)} words heard, sim={sim:.2f}).",
            ))
        elif coverage > 1.42:
            issues.append(dict(
                code="extra_hallucinated_words", severity="FAIL",
                detail=f"Extra hallucinated/repeated speech ({len(hrd_toks)}/{len(exp_toks)} words heard, sim={sim:.2f}).",
            ))
        elif sim < 0.68 and char_sim < 0.78:
            issues.append(dict(
                code="asr_mismatch", severity="FAIL",
                detail=f"Spoken narration diverged heavily from script (word_sim={sim:.2f}, char_sim={char_sim:.2f}).",
            ))
        elif min_logp < -0.95 and sim < 0.85 and char_sim < 0.82:
            issues.append(dict(
                code="unintelligible_speech", severity="FAIL",
                detail=f"Low speech intelligibility (logprob={min_logp:.2f}, sim={sim:.2f}).",
            ))

    has_fail = any(i["severity"] == "FAIL" for i in issues)
    return dict(
        ok=not has_fail,
        severity="FAIL" if has_fail else "PASS",
        heard=heard,
        similarity=round(sim, 3),
        coverage=round(coverage, 3),
        last_speech_s=round(last_speech, 2),
        untranscribed_tail_s=round(untranscribed_tail, 2),
        min_logprob=round(min_logp, 3),
        max_compression=round(max_comp, 2),
        issues=issues,
    )


def _resample_to_16k(arr, sr):
    if sr == 16000:
        return arr.astype(np.float32, copy=False)
    new_n = max(1, int(round(len(arr) * 16000.0 / float(sr))))
    return np.interp(
        np.linspace(0.0, max(0, len(arr) - 1), new_n),
        np.arange(len(arr)),
        arr,
    ).astype(np.float32)


def audit_takes_whisper(root, takes_info, model_path, voice="", progress=lambda d, t, m: None,
                        cancelled=lambda: False):
    """Layer 2: Audit raw WAV takes with local Whisper GPU (cached in SQLite by WAV SHA-256).

    takes_info: list of dicts {code, path, text, pages, index}
    Returns dict {audited, cached, passed, failed, entries: [...]}
    """
    import torch
    import whisper

    model_path = Path(model_path)
    gpu = torch.cuda.is_available() and torch.cuda.mem_get_info()[0] >= 3 * 2**30
    device = "cuda" if gpu else "cpu"
    stat = model_path.stat()
    model_ver = f"v1|{model_path.name}|{stat.st_size}|{stat.st_mtime_ns}|{device}"
    model = None
    cached_hits = 0
    entries = []
    total = len(takes_info)

    db_path = safe(Path(root) / "narration-qa.sqlite")
    try:
        with closing(sqlite3.connect(db_path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS take_asr ("
                "key TEXT PRIMARY KEY, heard TEXT NOT NULL, segments_json TEXT NOT NULL)"
            )
            for i, info in enumerate(takes_info):
                if cancelled():
                    raise StudioError("Narration QA stopped.")
                wav_p = Path(info["path"])
                acoustic = inspect_take_audio(wav_p, info["text"], voice=voice)
                arr, sr = _read_pcm16_mono(wav_p)
                wav_dur = len(arr) / float(sr)
                act_s = acoustic["metrics"].get("active_start_s", 0.0)
                act_e = acoustic["metrics"].get("active_end_s", wav_dur)

                wav_hash = sha256(wav_p.read_bytes()).hexdigest()
                cache_key = sha256(f"{model_ver}|{wav_hash}".encode("utf8")).hexdigest()
                row = db.execute(
                    "SELECT heard, segments_json FROM take_asr WHERE key=?", (cache_key,)
                ).fetchone()
                if row is not None:
                    cached_hits += 1
                    w_res = dict(text=row[0], segments=json.loads(row[1]))
                else:
                    if model is None:
                        progress(i, total, f"Loading Whisper speech QA ({model_path.stem} on {device.upper()})…")
                        model = whisper.load_model(str(model_path), device=device)
                    if i % 5 == 0 or i == total - 1:
                        pg = (info.get("pages") or ["?"])[0]
                        progress(i, total, f"Auditing spoken narration · {i + 1:,}/{total:,} (p.{pg})")
                    arr16 = _resample_to_16k(arr, sr)
                    raw_res = model.transcribe(
                        arr16, language="en", temperature=0.0, fp16=gpu,
                        condition_on_previous_text=False, verbose=None,
                    )
                    compact_segs = [
                        dict(
                            start=round(float(s.get("start", 0.0)), 2),
                            end=round(float(s.get("end", 0.0)), 2),
                            text=str(s.get("text", "")),
                            avg_logprob=round(float(s.get("avg_logprob", 0.0)), 3),
                            compression_ratio=round(float(s.get("compression_ratio", 1.0)), 3),
                            no_speech_prob=round(float(s.get("no_speech_prob", 0.0)), 3),
                        )
                        for s in (raw_res.get("segments") or [])
                    ]
                    w_res = dict(text=str(raw_res.get("text") or "").strip(), segments=compact_segs)
                    with db:
                        db.execute(
                            "INSERT OR REPLACE INTO take_asr VALUES (?, ?, ?)",
                            (cache_key, w_res["text"], json.dumps(compact_segs)),
                        )

                asr_eval = evaluate_whisper_result(
                    info["text"], wav_dur, act_s, act_e, arr, sr, w_res, voice=voice,
                )
                # If Whisper confirmed clean speech with high match and no trailing noise,
                # downgrade borderline slow-delivery duration warnings (e.g. chemical symbols like Se2-).
                acoustic_issues = list(acoustic["issues"])
                if (asr_eval["ok"] and asr_eval["similarity"] >= 0.85
                        and asr_eval["untranscribed_tail_s"] <= 1.2
                        and acoustic["ratio"] < 2.1):
                    acoustic_issues = [i for i in acoustic_issues if i.get("code") != "runaway_duration"]
                combined_issues = acoustic_issues + list(asr_eval["issues"])
                ok = (not any(i.get("severity") == "FAIL" for i in acoustic_issues)) and asr_eval["ok"]
                entries.append(dict(
                    index=info.get("index", i),
                    code=info["code"],
                    pages=list(info.get("pages") or []),
                    expected=info["text"],
                    heard=asr_eval["heard"],
                    duration=acoustic["duration"],
                    expected_duration=acoustic["expected"],
                    similarity=asr_eval["similarity"],
                    coverage=asr_eval["coverage"],
                    untranscribed_tail_s=asr_eval["untranscribed_tail_s"],
                    ok=ok,
                    issues=combined_issues,
                ))
    finally:
        if model is not None:
            import gc
            del model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    failed = [e for e in entries if not e["ok"]]
    return dict(
        mode="whisper_gpu" if gpu else "whisper_cpu",
        model=model_path.name,
        audited=len(entries),
        cached=cached_hits,
        passed=len(entries) - len(failed),
        failed=len(failed),
        issues=failed,
        entries=entries,
    )


def audit_export_acoustic(root, folder):
    """Fast Layer 1 fallback audit for any completed export folder (even legacy ones without Narration-QA.json)."""
    folder = Path(folder)
    plan = read(folder / "plan.json", {})
    voice = plan.get("voice", "")
    work = plan.get("work") or []
    takes_dir = Path(root) / "takes"
    total = 0
    failed = []
    for _, ch_title, queue in work:
        for idx, (code, text, pages, ids, *_) in enumerate(queue):
            total += 1
            wav_p = takes_dir / f"{code}.wav"
            res = inspect_take_audio(wav_p, text, voice=voice)
            if not res["ok"]:
                failed.append(dict(
                    chapter=ch_title,
                    index=idx,
                    code=code,
                    pages=list(pages or []),
                    expected=text[:140],
                    duration=res["duration"],
                    expected_duration=res["expected"],
                    issues=res["issues"],
                ))
    return dict(
        mode="acoustic_only",
        overall="FAIL" if failed else "PASS",
        total_takes=total,
        whisper_audited=0,
        acoustic_retried=0,
        whisper_healed=0,
        failed_count=len(failed),
        remaining_issues=failed,
    )


def write_narration_qa_report(folder, report):
    """Persist machine-readable Narration-QA.json and readable Narration-QA.txt inside the export folder."""
    folder = Path(folder)
    json_path = safe(folder / "Narration-QA.json")
    txt_path = safe(folder / "Narration-QA.txt")
    # Store compact summary (omit full 'entries' list from JSON so file stays tiny and crisp)
    compact = {k: v for k, v in report.items() if k != "entries"}
    write(json_path, compact)
    lines = [
        f"=== AUTOMATED SPOKEN NARRATION QA: {compact.get('overall', 'UNKNOWN')} ===",
        f"Mode            : {compact.get('mode', 'acoustic')}",
        f"Total takes     : {compact.get('total_takes', 0)}",
        f"Whisper audited : {compact.get('whisper_audited', 0)}",
        f"Auto-retried    : {compact.get('acoustic_retried', 0)} (recording guard) + {compact.get('whisper_healed', 0)} (Whisper self-heal)",
        f"Remaining fails : {compact.get('failed_count', 0)}",
    ]
    if compact.get("healed_details"):
        lines.extend(["", "--- Auto-Healed Passages ---"])
        for h in compact["healed_details"]:
            lines.append(f"  seg #{h.get('index')} (p.{h.get('page', '?')}): {h.get('reason', '')} -> {h.get('outcome', 'healed')}")
    if compact.get("remaining_issues"):
        lines.extend(["", "--- Remaining Unresolved Issues ---"])
        for item in compact["remaining_issues"]:
            rsn = "; ".join(i.get("detail", i.get("code", "")) for i in item.get("issues", []))
            pg = (item.get("pages") or ["?"])[0]
            lines.append(f"  seg #{item.get('index')} (p.{pg}, {item.get('duration', '?')}s): {rsn}")
            lines.append(f"    Text: {str(item.get('expected', ''))[:140]}")
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf8")
    return json_path, txt_path

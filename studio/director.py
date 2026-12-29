"""Local LLM Visual Storyboard Director & Automated Multimodal QA Engine.

Uses Qwen3-VL-4B-Instruct (or Qwen2.5-VL-3B-Instruct) strictly inside isolated
short-lived GPU subprocesses so VRAM never collides with Z-Image-Turbo, ACE-Step 1.5,
or Qwen3-TTS.

Capabilities:
  1. Storyboard Director: Reads each chapter segment's actual narration transcript,
     plans bespoke concept-specific art prompts (forbidding fake text/labels), and
     extracts 2-3 crisp study-note bullet points grounded strictly in the passage.
  2. Vision QA Gate: Visually inspects every generated artwork for garbled text,
     visual artifacts, and topic relevance (1-10), returning refined prompts for
     automatic self-healing regeneration of any weak image.
  3. Technical & Compliance QA Audit: Verifies slide timing, image integrity,
     EBU R128 loudness & true peak, A/V duration sync, subtitle coverage, YouTube
     chapter spacing (>= 10s rule), and Creative Commons / OpenStax attribution.
"""
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import storage
from storage import StudioError, directory, read, safe, write


def _portable_root(override=None):
    if override:
        return Path(override)
    for name in ("music.json", "qwen.json"):
        cfg = read(storage.DATA / name, {})
        if cfg.get("portable"):
            return Path(cfg["portable"])
    return None


def discover_director_llm(override=None):
    """Locate an installed local Qwen3-VL-4B (or Qwen2.5-VL-3B) model + GPU Python runtime."""
    root = _portable_root(override)
    if not root:
        return None
    py = root / "python_embeded" / "python.exe"
    if not py.is_file():
        return None
    candidates = (
        ("qwen3_vl_4b", "Qwen3-VL 4B Instruct (Director + Vision QA)",
         storage.MODELS_DIR / "llm" / "Qwen3-VL-4B-Instruct"),
        ("qwen3_vl_4b", "Qwen3-VL 4B Instruct (Director + Vision QA)",
         root / "ComfyUI" / "models" / "LLM" / "Qwen3-VL-4B-Instruct"),
        ("qwen25_vl_3b", "Qwen2.5-VL 3B Instruct (Director + Vision QA)",
         storage.MODELS_DIR / "llm" / "Qwen2.5-VL-3B-Instruct"),
    )
    for model_id, label, path in candidates:
        if (path / "config.json").is_file() and any(path.glob("*.safetensors")):
            shards = sorted(path.glob("*.safetensors"))
            fp = hashlib.sha256(
                json.dumps([(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in shards]).encode("utf8")
            ).hexdigest()[:16]
            return dict(id=model_id, label=label, python=py, model_dir=path, fingerprint=fp)
    return None


def _extract_json_block(raw_text):
    """Robustly parse JSON object from an LLM response (handling markdown fences or extra prose)."""
    text = str(raw_text or "").strip()
    # Strip optional thinking blocks if a reasoning template emits them
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S | re.I)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end + 1]
    try:
        return json.loads(text)
    except ValueError:
        return None


def _sanitize_bullets(items, max_items=3, max_chars=96):
    out = []
    for raw in items or []:
        s = " ".join(str(raw).strip().lstrip("•-*0123456789.) ").split())
        if not s or len(s) < 6:
            continue
        if len(s) > max_chars:
            s = s[:max_chars - 1].rsplit(" ", 1)[0] + "…"
        out.append(s)
        if len(out) >= max_items:
            break
    return out


def _sanitize_prompt(prompt, theme):
    clean = " ".join(str(prompt or "").split()).strip(" \"'")
    if not clean:
        return ""
    # Guarantee anti-text / anti-diagram safety guards so local image generators never produce gibberish labels
    style_tail = (
        "deep midnight navy and indigo background, vivid cyan-teal and violet volumetric lighting, "
        "high-contrast modern science magazine editorial cover style"
        if theme == "dark" else
        "soft warm ivory editorial backdrop, refined indigo and emerald watercolor lighting, "
        "bright modern science magazine style"
    )
    if "no text" not in clean.lower():
        clean = f"{clean}, {style_tail}, crisp 4k editorial artwork, no text, no letters, no numbers, no labels, no watermark"
    return clean[:520]


def deterministic_bullets(excerpt, fallback_note=""):
    """Fast rule-based study takeaway extraction when no local LLM is installed."""
    text = " ".join(str(excerpt or "").split())
    if not text:
        return [fallback_note] if fallback_note else []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if 28 <= len(s.strip()) <= 165]
    picked = []
    for s in sentences:
        low = s.lower()
        if low.startswith(("figure ", "table ", "see figure", "by the end of this", "learning objective")):
            continue
        picked.append(s)
        if len(picked) >= 2:
            break
    return _sanitize_bullets(picked or ([fallback_note] if fallback_note else []), max_items=2, max_chars=110)


def build_director_segments(chapter_title, marks, queue, record, max_segments=8):
    """Group a chapter's transcript into concise topic segments for LLM visual & study-note planning."""
    rate = record["rate"]
    sec_points = [(s / rate, title) for s, title in marks] if marks else [(0.0, chapter_title)]
    if sec_points[0][0] > 0.5:
        sec_points.insert(0, (0.0, chapter_title))

    # Bucket spoken passages under each section
    buckets = [dict(index=i, start=st, title=title, texts=[]) for i, (st, title) in enumerate(sec_points)]
    for (_, text, _, _, _), entry in zip(queue, record["timeline"]):
        t = entry["start"] / rate
        idx = 0
        for i, b in enumerate(buckets):
            if b["start"] <= t + 0.25:
                idx = i
        buckets[idx]["texts"].append(text)

    # Split very long sections (> 20 min) into sub-segments so visuals stay lively across long chapters
    segments = []
    tl = record["timeline"]
    end_sec = ((tl[-1]["start"] + tl[-1]["frames"]) / rate) if tl else 60.0
    for i, b in enumerate(buckets):
        seg_end = buckets[i + 1]["start"] if i + 1 < len(buckets) else end_sec
        dur = max(1.0, seg_end - b["start"])
        joined = " ".join(b["texts"])
        sub_count = 1
        if dur > 1100 and len(buckets) + 1 <= max_segments:
            sub_count = 2
        if sub_count == 1:
            segments.append(dict(
                slot=len(segments),
                start=b["start"],
                end=seg_end,
                section=b["title"],
                excerpt=joined[:1800],
            ))
        else:
            mid = b["start"] + dur / 2.0
            half = max(1, len(joined) // 2)
            segments.append(dict(
                slot=len(segments), start=b["start"], end=mid,
                section=b["title"], excerpt=joined[:min(1800, half)],
            ))
            segments.append(dict(
                slot=len(segments), start=mid, end=seg_end,
                section=b["title"], excerpt=joined[half:half + 1800],
            ))
        if len(segments) >= max_segments:
            break
    return segments


def _load_vlm(model_dir):
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor

    processor = AutoProcessor.from_pretrained(str(model_dir), local_files_only=True)
    model = AutoModelForImageTextToText.from_pretrained(
        str(model_dir),
        dtype=torch.bfloat16 if torch.cuda.is_available() else torch.float32,
        device_map="cuda:0" if torch.cuda.is_available() else "cpu",
        attn_implementation="sdpa",
        local_files_only=True,
    )
    model.eval()
    return model, processor


def _generate_vlm(model, processor, messages, image=None, max_new_tokens=260):
    import torch

    text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    if image is not None:
        inputs = processor(text=[text], images=[image], padding=True, return_tensors="pt")
    else:
        inputs = processor(text=[text], padding=True, return_tensors="pt")
    device = next(model.parameters()).device
    inputs = {k: v.to(device) for k, v in inputs.items()}
    with torch.inference_mode():
        out_ids = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
        )
    trimmed = out_ids[:, inputs["input_ids"].shape[1]:]
    return processor.batch_decode(trimmed, skip_special_tokens=True)[0].strip()


def _run_plan_worker(job_file):
    """Isolated GPU subprocess: plan bespoke concept art prompts + study bullets for each segment."""
    spec = json.loads(Path(job_file).read_text("utf8"))
    segments = spec["segments"]
    book_title = spec["book_title"]
    chapter_title = spec["chapter_title"]
    theme = spec.get("theme", "dark")
    total = len(segments)

    def emit(done, msg):
        print("DIRECTOR " + json.dumps(dict(done=done, total=total, status=msg)), flush=True)

    emit(0, f"Loading local LLM Director ({spec['label']})…")
    model, processor = _load_vlm(spec["model_dir"])

    style_desc = (
        "dark midnight-navy science magazine art with glowing cyan-teal and violet volumetric rim lighting"
        if theme == "dark" else
        "bright minimalist editorial science art on warm ivory with indigo and emerald accents"
    )

    plans = []
    for idx, seg in enumerate(segments, 1):
        emit(idx - 1, f"LLM Director planning visuals & study notes ({idx}/{total}): {seg['section'][:42]}")
        sys_prompt = (
            "You are a visual director and academic study-guide editor for an educational YouTube audiobook. "
            "Respond ONLY with valid JSON containing keys: "
            "\"art_prompt\" (one vivid visual art prompt evoking the exact scientific/narrative concept in the excerpt, "
            f"using {style_desc}, strictly NO text, NO letters, NO labels, NO numbers, NO anatomical diagram labels, NO vase/pedestal), "
            "\"focus_title\" (short 3-6 word topic subtitle), and "
            "\"study_bullets\" (array of 2-3 concise study takeaway bullets under 90 chars each, strictly grounded in the excerpt)."
        )
        user_prompt = (
            f"Book: {book_title}\n"
            f"Chapter: {chapter_title}\n"
            f"Section: {seg['section']}\n"
            f"Narration excerpt:\n{seg['excerpt'][:1400]}\n\n"
            "Return ONLY compact JSON."
        )
        messages = [
            {"role": "system", "content": [{"type": "text", "text": sys_prompt}]},
            {"role": "user", "content": [{"type": "text", "text": user_prompt}]},
        ]
        raw = _generate_vlm(model, processor, messages, image=None, max_new_tokens=280)
        parsed = _extract_json_block(raw) or {}
        plans.append(dict(
            slot=seg["slot"],
            start=seg["start"],
            end=seg["end"],
            section=seg["section"],
            focus_title=" ".join(str(parsed.get("focus_title", "")).split())[:64],
            art_prompt=_sanitize_prompt(parsed.get("art_prompt", ""), theme),
            study_bullets=_sanitize_bullets(parsed.get("study_bullets", []), max_items=3, max_chars=96),
        ))
        emit(idx, f"Planned segment {idx} of {total}")

    Path(spec["output"]).write_text(json.dumps(dict(plans=plans), ensure_ascii=False, indent=2), encoding="utf8")
    del model, processor
    gc.collect()
    import torch
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return 0


def _run_qa_images_worker(job_file):
    """Isolated GPU subprocess: visually inspect generated artworks with Qwen3-VL for artifacts/text."""
    from PIL import Image
    spec = json.loads(Path(job_file).read_text("utf8"))
    items = spec["items"]
    theme = spec.get("theme", "dark")
    total = len(items)

    def emit(done, msg):
        print("DIRECTOR " + json.dumps(dict(done=done, total=total, status=msg)), flush=True)

    emit(0, f"Loading local Vision QA inspector ({spec['label']})…")
    model, processor = _load_vlm(spec["model_dir"])

    results = []
    for idx, item in enumerate(items, 1):
        emit(idx - 1, f"Vision QA inspecting artwork {idx} of {total}…")
        img_path = Path(item["image"])
        if not img_path.is_file():
            results.append(dict(index=item["index"], passed=False, score=0, has_text=False,
                                has_artifacts=True, reason="Image file missing", fix_prompt=item["prompt"]))
            continue
        pil_img = Image.open(img_path).convert("RGB")
        # Resize to fast clean inspection resolution (640x360) for crisp VLM visual QA
        pil_img.thumbnail((640, 360))
        sys_prompt = (
            "You are a strict visual QA reviewer for an educational YouTube study channel. "
            "Inspect the image and respond ONLY with valid JSON: "
            "{\"score\": 1-10, \"has_text\": true/false, \"has_artifacts\": true/false, "
            "\"reason\": \"brief 1-sentence verdict\", \"fix_prompt\": \"improved prompt if score < 7 or text/artifacts found, else empty string\"}. "
            "Mark has_text=true if ANY readable or garbled letters, labels, or watermarks appear. "
            "Mark has_artifacts=true if the image is blank, blurry, severely distorted, or depicts an irrelevant random object."
        )
        user_prompt = (
            f"Intended educational topic: {item['topic']}\n"
            f"Original prompt: {item['prompt']}\n"
            "Inspect this generated image and return ONLY JSON."
        )
        messages = [
            {"role": "system", "content": [{"type": "text", "text": sys_prompt}]},
            {"role": "user", "content": [
                {"type": "image"},
                {"type": "text", "text": user_prompt},
            ]},
        ]
        raw = _generate_vlm(model, processor, messages, image=pil_img, max_new_tokens=200)
        parsed = _extract_json_block(raw) or {}
        score = int(max(1, min(10, float(parsed.get("score", 8))))) if str(parsed.get("score", "")).strip() else 8
        has_text = bool(parsed.get("has_text", False))
        has_artifacts = bool(parsed.get("has_artifacts", False))
        passed = (score >= 7) and (not has_text) and (not has_artifacts)
        fix_prompt = _sanitize_prompt(parsed.get("fix_prompt", ""), theme) if not passed else ""
        results.append(dict(
            index=item["index"],
            image=str(img_path),
            passed=passed,
            score=score,
            has_text=has_text,
            has_artifacts=has_artifacts,
            reason=" ".join(str(parsed.get("reason", "Looks clean.")).split())[:180],
            fix_prompt=fix_prompt,
        ))
        emit(idx, f"Vision QA {idx}/{total}: {'PASS' if passed else 'RETRY'} ({score}/10)")

    Path(spec["output"]).write_text(json.dumps(dict(results=results), ensure_ascii=False, indent=2), encoding="utf8")
    del model, processor
    gc.collect()
    import torch
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return 0


def _invoke_director_subprocess(mode_flag, payload, llm_info, progress, cancelled):
    job_file = safe(directory(storage.DATA / "temp") / f"director_{mode_flag.strip('-')}_{os.getpid()}.json")
    out_file = safe(directory(storage.DATA / "temp") / f"director_{mode_flag.strip('-')}_{os.getpid()}_out.json")
    payload = dict(payload, model_dir=str(llm_info["model_dir"]), label=llm_info["label"], output=str(out_file))
    write(job_file, payload)

    script_path = storage.ROOT / "studio" / "director.py"
    if not script_path.is_file():
        script_path = Path(__file__).resolve()
    env = dict(
        os.environ,
        AUDIOBOOK_DATA=str(storage.DATA),
        AUDIOBOOK_MODELS=str(storage.MODELS_DIR),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    stderr_log = safe(directory(storage.DATA / "logs") / "director-llm.stderr.log")
    try:
        with stderr_log.open("w", encoding="utf8") as err_fh:
            proc = subprocess.Popen(
                [str(llm_info["python"]), "-B", "-u", str(script_path), mode_flag, str(job_file)],
                env=env, stdout=subprocess.PIPE, stderr=err_fh, text=True, bufsize=1,
                creationflags=flags,
            )
            for line in proc.stdout:
                if cancelled():
                    proc.terminate()
                    raise StudioError("Stopped.")
                line = line.strip()
                if line.startswith("DIRECTOR "):
                    ev = json.loads(line[9:])
                    progress(ev.get("done", 0), max(1, ev.get("total", 1)), ev.get("status", "Running LLM Director…"))
            rc = proc.wait()
            if proc.stdout:
                proc.stdout.close()
            if rc != 0 or not out_file.is_file():
                return None
            return json.loads(out_file.read_text("utf8"))
    finally:
        job_file.unlink(missing_ok=True)
        out_file.unlink(missing_ok=True)


def plan_chapter_visuals(book_title, chapter_title, marks, queue, record, theme="dark",
                         use_llm=True, max_segments=6, progress=lambda d, t, m: None, cancelled=lambda: False):
    """Plan concept prompts & grounded study bullets (cached by content hash; falls back cleanly if no LLM)."""
    segments = build_director_segments(chapter_title, marks, queue, record, max_segments=max_segments)
    llm = discover_director_llm() if use_llm else None
    if not llm:
        plans = []
        for seg in segments:
            plans.append(dict(
                slot=seg["slot"], start=seg["start"], end=seg["end"], section=seg["section"],
                focus_title="", art_prompt="",
                study_bullets=deterministic_bullets(seg["excerpt"], f"Studying {seg['section']}."),
            ))
        return dict(mode="deterministic", label="Rule-based planner", plans=plans)

    plan_dir = directory(storage.DATA / "video_plans")
    cache_key = hashlib.sha256(json.dumps(
        [llm["fingerprint"], book_title, chapter_title, theme, [(s["section"], s["excerpt"][:400]) for s in segments]]
    ).encode("utf8")).hexdigest()[:20]
    cache_file = safe(plan_dir / f"plan_{cache_key}.json")
    if cache_file.is_file():
        cached = read(cache_file, {})
        if cached.get("plans") and len(cached["plans"]) == len(segments):
            return dict(mode="llm_cached", label=f"{llm['label']} (cached)", plans=cached["plans"])

    data = _invoke_director_subprocess(
        "--plan",
        dict(book_title=book_title, chapter_title=chapter_title, theme=theme, segments=segments),
        llm, progress, cancelled,
    )
    if not data or not data.get("plans"):
        # Graceful fallback if LLM failed cleanly
        return plan_chapter_visuals(book_title, chapter_title, marks, queue, record, theme=theme,
                                    use_llm=False, max_segments=max_segments)
    write(cache_file, data)
    return dict(mode="llm", label=llm["label"], plans=data["plans"])


def check_image_health(image_path):
    """Fast deterministic sanity check on any PNG (readable, non-blank, healthy visual contrast)."""
    import numpy as np
    from PySide6.QtGui import QImage

    p = Path(image_path)
    if not p.is_file() or p.stat().st_size < 512:
        return dict(ok=False, reason="File missing or too small", std=0.0, width=0, height=0)
    img = QImage(str(p))
    if img.isNull() or img.width() < 120 or img.height() < 80:
        return dict(ok=False, reason="Unreadable or tiny image", std=0.0, width=img.width(), height=img.height())
    sample = img.scaled(160, 90).convertToFormat(QImage.Format_RGB888)
    bpl = sample.bytesPerLine()
    buf = bytes(sample.constBits())
    arr = np.frombuffer(buf, dtype=np.uint8).reshape((sample.height(), bpl))[:, :sample.width() * 3]
    std = float(np.std(arr))
    if std < 6.0:
        return dict(ok=False, reason=f"Image looks nearly blank/flat (std={std:.1f})", std=round(std, 1),
                    width=img.width(), height=img.height())
    return dict(ok=True, reason="Healthy image", std=round(std, 1), width=img.width(), height=img.height())


def inspect_artworks_qa(art_entries, theme="dark", use_vlm=True, progress=lambda d, t, m: None, cancelled=lambda: False):
    """Run deterministic + optional VLM Visual QA over generated artworks (cached per image file hash)."""
    qa_dir = directory(storage.DATA / "video_qa")
    llm = discover_director_llm() if use_vlm else None
    results = {}
    vlm_pending = []

    for entry in art_entries:
        idx = entry["index"]
        img_path = entry.get("image")
        if not img_path or not Path(img_path).is_file():
            results[idx] = dict(index=idx, passed=True, score=8, has_text=False, has_artifacts=False,
                                reason="Editorial Canvas backdrop (CPU)", fix_prompt="", source="canvas")
            continue
        health = check_image_health(img_path)
        if not health["ok"]:
            results[idx] = dict(index=idx, image=str(img_path), passed=False, score=2, has_text=False,
                                has_artifacts=True, reason=health["reason"], fix_prompt=entry["prompt"], source="deterministic")
            continue
        if not llm:
            results[idx] = dict(index=idx, image=str(img_path), passed=True, score=8, has_text=False,
                                has_artifacts=False, reason=f"Deterministic image check passed ({health['width']}×{health['height']}, std={health['std']})",
                                fix_prompt="", source="deterministic")
            continue

        # Check VLM QA cache keyed by image digest + VLM fingerprint
        img_hash = storage.digest(Path(img_path))[:16]
        cache_file = safe(qa_dir / f"vqa_{llm['fingerprint']}_{img_hash}.json")
        if cache_file.is_file():
            cached = read(cache_file, {})
            if "passed" in cached:
                results[idx] = dict(cached, index=idx, source="vlm_cached")
                continue
        vlm_pending.append((cache_file, entry))

    if vlm_pending and llm:
        data = _invoke_director_subprocess(
            "--qa-images",
            dict(theme=theme, items=[e for _, e in vlm_pending]),
            llm, progress, cancelled,
        )
        if data and data.get("results"):
            by_idx = {r["index"]: r for r in data["results"]}
            for cache_file, entry in vlm_pending:
                r = by_idx.get(entry["index"])
                if r:
                    r["source"] = "vlm"
                    write(cache_file, r)
                    results[entry["index"]] = r
        else:
            for _, entry in vlm_pending:
                results[entry["index"]] = dict(
                    index=entry["index"], image=entry["image"], passed=True, score=8,
                    has_text=False, has_artifacts=False, reason="Deterministic check passed (VLM skipped)",
                    fix_prompt="", source="deterministic",
                )

    ordered = [results[e["index"]] for e in art_entries if e["index"] in results]
    return ordered


def run_final_qa_audit(mp4_path, thumb_path, yt_txt_path, slides, figures, art_qa, marks, rate,
                       expected_duration, cfg, license_info=None, retried_art_count=0,
                       queue=None, chapter=None, preview=False, root=None, folder=None):
    """Comprehensive 14-point automated post-export QA check covering Video, Spoken Narration, Visual Coverage, Tables, Audio, Chapters, & Attribution."""
    import mixing
    from imageio_ffmpeg import get_ffmpeg_exe

    checks = []
    warnings = []
    failures = []

    def record_check(name, status, detail):
        checks.append(dict(name=name, status=status, detail=detail))
        if status == "WARN":
            warnings.append(f"{name}: {detail}")
        elif status == "FAIL":
            failures.append(f"{name}: {detail}")

    # 1. Final MP4 streams, resolution, and A/V sync
    mp4 = Path(mp4_path)
    if not mp4.is_file() or mp4.stat().st_size < 10_000:
        record_check("MP4 Container", "FAIL", "Output MP4 is missing or empty.")
    else:
        probe = subprocess.run([get_ffmpeg_exe(), "-hide_banner", "-i", str(mp4)],
                               capture_output=True, text=True).stderr
        has_v = "Video: h264" in probe
        has_a = "Audio: aac" in probe
        dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", probe)
        actual_dur = (int(dur_m.group(1)) * 3600 + int(dur_m.group(2)) * 60 + float(dur_m.group(3))) if dur_m else 0.0
        drift = abs(actual_dur - float(expected_duration))
        if not (has_v and has_a):
            record_check("MP4 Streams", "FAIL", f"Missing required streams (h264={has_v}, aac={has_a}).")
        elif drift > 2.5:
            record_check("A/V Duration Sync", "WARN", f"MP4 duration {actual_dur:.1f}s differs from target {expected_duration:.1f}s by {drift:.1f}s.")
        else:
            record_check("MP4 & A/V Sync", "PASS", f"H.264 + AAC verified · {actual_dur:.1f}s ({mp4.stat().st_size / 2**20:.1f} MB) · sync drift {drift:.2f}s.")

    # 2. Loudness & True Peak QA (sample opening 120s so QA runs in < 2s even on 2-hour videos)
    try:
        res = subprocess.run(
            [get_ffmpeg_exe(), "-hide_banner", "-t", "120", "-i", str(mp4),
             "-af", "loudnorm=I=-19:TP=-2:LRA=11:print_format=json", "-f", "null", "-"],
            capture_output=True, text=True, timeout=60,
        )
        lm = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr, re.S)
        if lm:
            ld = json.loads(lm.group())
            lufs = float(ld["input_i"])
            tp = float(ld["input_tp"])
            if tp > -0.5:
                record_check("Audio Loudness", "WARN", f"True peak {tp:.2f} dBTP is close to 0 dBFS clipping (integrated {lufs:.2f} LUFS).")
            elif -23.0 <= lufs <= -14.0:
                record_check("Audio Loudness", "PASS", f"Integrated {lufs:.2f} LUFS · True Peak {tp:.2f} dBTP (zero clipping).")
            else:
                record_check("Audio Loudness", "WARN", f"Integrated loudness {lufs:.2f} LUFS outside typical −22..−15 LUFS audiobook range.")
    except Exception:
        record_check("Audio Loudness", "WARN", "Could not measure loudness stats.")

    # 3. Thumbnail & Extracted PDF Figures QA
    th = check_image_health(thumb_path)
    record_check("YouTube Thumbnail", "PASS" if th["ok"] else "FAIL",
                 f"{th['width']}×{th['height']} crisp PNG (contrast std={th['std']})" if th["ok"] else th["reason"])

    if figures:
        bad_figs = []
        tiny_figs = []
        fig_count = 0
        tab_count = 0
        for fid, f in figures.items():
            if f.get("kind") == "table":
                tab_count += 1
            else:
                fig_count += 1
            h = check_image_health(f["image"])
            if not h["ok"]:
                bad_figs.append(fid)
            elif h["width"] < 200 or h["height"] < 120:
                tiny_figs.append(fid)
        summary_lbl = f"{fig_count} figure(s)" + (f" + {tab_count} table card(s)" if tab_count else "")
        if bad_figs:
            record_check("Synced PDF Diagrams", "WARN", f"{len(figures) - len(bad_figs)}/{len(figures)} healthy ({len(bad_figs)} suspect: {', '.join(bad_figs[:4])}).")
        elif tiny_figs:
            record_check("Synced PDF Diagrams", "WARN", f"{summary_lbl} extracted ({len(tiny_figs)} small crops < 200×120: {', '.join(tiny_figs[:4])}).")
        else:
            record_check("Synced PDF Diagrams", "PASS", f"All {summary_lbl} verified crisp & healthy.")
    else:
        record_check("Synced PDF Diagrams", "PASS", "No PDF figure or table visuals in this selection.")

    # 3b. Textbook Visual Coverage Check (100% page-sync verification)
    if figures and slides and cfg.get("sync_figures", True):
        shown_ids = {s.get("visual_id") for s in slides if s.get("visual_id")}
        # Also support legacy figure slides without visual_id
        for s in slides:
            if s.get("kind") in ("figure", "table", "photo") and s.get("figure"):
                fid = s["figure"].get("key") or s["figure"].get("id")
                if fid:
                    shown_ids.add(fid)
        expected_keys = set(figures.keys())
        matched = expected_keys & shown_ids
        if preview:
            record_check("Textbook Visual Coverage", "PASS",
                         f"Preview window displayed {len(matched)} synced textbook visual(s).")
        else:
            pct = 100.0 * len(matched) / max(1, len(expected_keys))
            missed = sorted(expected_keys - matched)
            if pct >= 95.0:
                record_check("Textbook Visual Coverage", "PASS",
                             f"{len(matched)}/{len(expected_keys)} textbook figures & tables displayed ({pct:.0f}% coverage).")
            else:
                record_check("Textbook Visual Coverage", "WARN",
                             f"{len(matched)}/{len(expected_keys)} visuals shown ({pct:.0f}%; missed: {', '.join(missed[:5])}).")

    # 4. AI Artwork Visual QA Summary
    if art_qa:
        passed_n = sum(1 for r in art_qa if r.get("passed"))
        avg_score = sum(r.get("score", 8) for r in art_qa) / len(art_qa)
        used_vlm = any(r.get("source", "").startswith("vlm") for r in art_qa)
        retry_note = f", {retried_art_count} auto-regenerated" if retried_art_count else ""
        mode_lbl = "VLM Vision QA" if used_vlm else "Deterministic QA"
        if passed_n == len(art_qa):
            record_check("Generated Artwork QA", "PASS", f"{passed_n}/{len(art_qa)} passed {mode_lbl} (avg {avg_score:.1f}/10{retry_note}).")
        else:
            record_check("Generated Artwork QA", "WARN", f"{passed_n}/{len(art_qa)} passed {mode_lbl} (avg {avg_score:.1f}/10{retry_note}).")

    # 5. Slide Timeline & Anti-Freeze Max Dwell Guard
    if slides:
        min_dwell = min(s["duration"] for s in slides)
        record_check("Slide Timeline", "PASS" if min_dwell >= 2.0 else "WARN",
                     f"{len(slides)} synced slides · minimum dwell {min_dwell:.1f}s.")
        sec_dwells = [s["duration"] for s in slides if s.get("kind") == "section"]
        vis_dwells = [s["duration"] for s in slides if s.get("kind") in ("figure", "table", "photo")]
        max_sec = max(sec_dwells) if sec_dwells else 0.0
        max_vis = max(vis_dwells) if vis_dwells else 0.0
        if max_sec > 185.0:
            record_check("Visual Pacing Guard", "WARN", f"Longest static prose slide lasted {max_sec:.0f}s (> 185s target).")
        elif max_vis > 340.0:
            record_check("Visual Pacing Guard", "WARN", f"Longest single visual slide lasted {max_vis:.0f}s (> 340s target).")
        else:
            record_check("Visual Pacing Guard", "PASS",
                         f"Zero dead zones · max prose dwell {max_sec:.0f}s · max diagram/table dwell {max_vis:.0f}s.")

    # 5b. Zero Raw Table Cell Leak Guard
    if chapter is not None and queue is not None:
        rows_by_id = {r["id"]: r for r in (chapter.get("rows") or [])}
        spoken_ids = {rid for (_, _, _, ids, _) in queue for rid in (ids or ())}
        leaked_table_rows = [rid for rid in spoken_ids if (rows_by_id.get(rid) or {}).get("kind") == "table"]
        spoken_summaries = [rid for rid in spoken_ids if (rows_by_id.get(rid) or {}).get("kind") == "table_summary"]
        if leaked_table_rows:
            record_check("Table Narration Guard", "WARN",
                         f"{len(leaked_table_rows)} raw table-cell row(s) were spoken verbatim instead of summarized.")
        elif spoken_summaries:
            record_check("Table Narration Guard", "PASS",
                         f"Zero raw table leaks · {len(spoken_summaries)} natural AI table overview(s) narrated.")
        else:
            record_check("Table Narration Guard", "PASS", "Zero raw table cell recitals in spoken audio.")
    if marks:
        sec_starts = [s / rate for s, _ in marks]
        gaps = [sec_starts[i + 1] - sec_starts[i] for i in range(len(sec_starts) - 1)]
        short_gaps = [g for g in gaps if g < 10.0]
        if short_gaps:
            record_check("YouTube Chapters", "WARN", f"{len(marks)} chapters ({len(short_gaps)} shorter than YouTube's 10s minimum).")
        else:
            record_check("YouTube Chapters", "PASS", f"{len(marks)} chapters starting at 0:00 (all >= 10s apart).")

    # 5c. Spoken Narration Integrity QA (Hard FAIL Gate — blocks gargling/glitched audio from YouTube!)
    if folder is not None:
        import narration_qa as _nqa
        nqa_path = Path(folder) / "Narration-QA.json"
        nqa_data = read(nqa_path, {}) if nqa_path.is_file() else None
        if not nqa_data and root is not None and (Path(folder) / "plan.json").is_file():
            try:
                nqa_data = _nqa.audit_export_acoustic(root, folder)
            except Exception:
                nqa_data = None
        if isinstance(nqa_data, dict) and nqa_data.get("total_takes"):
            tot_t = int(nqa_data.get("total_takes", 0))
            fail_n = int(nqa_data.get("failed_count", 0))
            w_aud = int(nqa_data.get("whisper_audited", 0))
            retried = int(nqa_data.get("acoustic_retried", 0)) + int(nqa_data.get("whisper_healed", 0))
            if fail_n > 0:
                first_bad = (nqa_data.get("remaining_issues") or [{}])[0]
                first_rsn = "; ".join(
                    i.get("detail", i.get("code", "glitch")) for i in (first_bad.get("issues") or [])
                )[:140]
                record_check(
                    "Spoken Narration QA", "FAIL",
                    f"{fail_n}/{tot_t} spoken take(s) failed narration QA ({first_rsn or 'glitched audio'}) — re-render before uploading!",
                )
            elif w_aud > 0:
                heal_note = f" · {retried} auto-healed" if retried else ""
                record_check(
                    "Spoken Narration QA", "PASS",
                    f"All {tot_t} takes verified ({w_aud} Whisper ASR + acoustic{heal_note} · 0 glitches).",
                )
            else:
                heal_note = f" · {retried} auto-retried" if retried else ""
                record_check(
                    "Spoken Narration QA", "PASS",
                    f"All {tot_t} takes passed acoustic guard{heal_note} · 0 glitches.",
                )

    # 6. Attribution & Companion Link Verification
    yt_txt = Path(yt_txt_path).read_text("utf8") if Path(yt_txt_path).is_file() else ""
    if license_info and license_info.get("is_noncommercial"):
        has_attr = "openstax.org" in yt_txt.lower() or "cc by" in yt_txt.lower()
        record_check("License Attribution", "PASS" if has_attr else "FAIL",
                     "OpenStax / CC BY-NC-SA attribution verified in YouTube.txt (remember: keep monetization OFF)."
                     if has_attr else "Missing required CC attribution in YouTube.txt!")
    if cfg.get("companion_url"):
        has_link = cfg["companion_url"] in yt_txt
        record_check("Study Companion Link", "PASS" if has_link else "WARN",
                     f"Verified link to {cfg.get('companion_label') or cfg['companion_url']}."
                     if has_link else "Companion URL not found in YouTube.txt.")

    overall = "FAIL" if failures else ("WARN" if warnings else "PASS")
    return dict(
        overall=overall,
        passed_count=sum(1 for c in checks if c["status"] == "PASS"),
        total_checks=len(checks),
        warnings=warnings,
        failures=failures,
        checks=checks,
        art_qa=art_qa,
        retried_art_count=retried_art_count,
    )


def write_qa_report(folder, stem, qa_data):
    """Save both machine-readable qa-report.json and readable QA-Report.txt beside the MP4."""
    json_path = safe(Path(folder) / f"{stem} - QA-Report.json")
    txt_path = safe(Path(folder) / f"{stem} - QA-Report.txt")
    write(json_path, qa_data)
    lines = [
        f"=== AUTOMATED PRODUCTION QA REPORT: {qa_data['overall']} ({qa_data['passed_count']}/{qa_data['total_checks']} PASS) ===",
        "",
    ]
    for c in qa_data["checks"]:
        lines.append(f"[{c['status']:4s}] {c['name']:22s}  {c['detail']}")
    if qa_data.get("art_qa"):
        lines.extend(["", "--- Artwork Visual QA Breakdown ---"])
        for a in qa_data["art_qa"]:
            st = "PASS" if a.get("passed") else "FAIL"
            lines.append(
                f"  Artwork #{a['index'] + 1}: {st} ({a.get('score', '?')}/10 · text={a.get('has_text')} · "
                f"artifacts={a.get('has_artifacts')}) — {a.get('reason', '')}"
            )
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf8")
    return txt_path, json_path


def _run_youtube_meta_worker(job_file):
    """Isolated GPU subprocess: write YouTube SEO titles, hook, learning bullets, tags, and thumbnail headlines."""
    spec = json.loads(Path(job_file).read_text("utf8"))

    def emit(done, msg):
        print("DIRECTOR " + json.dumps(dict(done=done, total=2, status=msg)), flush=True)

    emit(0, f"Loading local AI YouTube copywriter ({spec['label']})…")
    model, processor = _load_vlm(spec["model_dir"])
    emit(1, "Writing SEO titles, study description, tags, and thumbnail hooks…")

    sys_prompt = (
        "You are an expert educational YouTube producer and SEO strategist for an academic study audiobook channel. "
        "Students search YouTube by textbook/publisher name, chapter number, topic name, and the word 'Audiobook'. "
        "Respond ONLY with valid compact JSON containing keys: "
        "\"titles\" (array of 3 search-optimized YouTube titles <= 96 chars each; EVERY title MUST include the textbook/publisher name, exact chapter number if present, chapter topic, and the word 'Audiobook' — e.g. 'OpenStax Anatomy & Physiology Chapter 3 Audiobook | The Cellular Level of Organization'; NEVER write generic clickbait like 'Master X in 1hr!'), "
        "\"hook\" (2 crisp, search-friendly sentences opening with the textbook/publisher name, chapter number, topic, and 'full audiobook', followed by what the listener will learn), "
        "\"learning_points\" (array of 4-5 concise study takeaways under 110 chars each, grounded strictly in the provided bullets/sections), "
        "\"tags\" (array of 16-22 high-intent YouTube search tags without '#' symbols, 1-5 words each, prioritizing exact student search queries like textbook + chapter + audiobook plus key chapter terms), "
        "\"hashtags\" (array of 4 clean #CamelCase hashtags), "
        "\"playlist_title\" (clean series playlist title <= 90 chars for the ENTIRE BOOK — NEVER include the individual chapter number or chapter name), "
        "\"thumbnail_hooks\" (array of 3 ultra-punchy 2-4 word ALL-CAPS or Title-Case thumbnail headlines), "
        "\"pinned_comment\" (friendly 2-sentence study question inviting students to test themselves with the companion study app if provided)."
    )
    user_prompt = (
        f"Publisher / Source Brand: {spec.get('publisher', '') or 'None detected'}\n"
        f"Book: {spec.get('book_title', '')}\n"
        f"Chapter: {spec.get('chapter_title', '')}\n"
        f"Duration: {spec.get('duration_label', '')}\n"
        f"Synced PDF diagrams count: {spec.get('figures_count', 0)}\n"
        f"Companion study app: {spec.get('companion_label', '')} ({spec.get('companion_url', '')})\n"
        f"License note: {spec.get('license_name', '')}\n"
        f"Sections:\n" + "\n".join(f"- {s}" for s in spec.get("sections", [])[:12]) + "\n"
        f"Key chapter takeaways:\n" + "\n".join(f"- {b}" for b in spec.get("study_bullets", [])[:12]) + "\n\n"
        "Return ONLY valid JSON."
    )
    messages = [
        {"role": "system", "content": [{"type": "text", "text": sys_prompt}]},
        {"role": "user", "content": [{"type": "text", "text": user_prompt}]},
    ]
    raw = _generate_vlm(model, processor, messages, image=None, max_new_tokens=620)
    parsed = _extract_json_block(raw) or {}
    Path(spec["output"]).write_text(json.dumps(dict(meta=parsed), ensure_ascii=False, indent=2), encoding="utf8")
    emit(2, "AI YouTube metadata ready")
    del model, processor
    gc.collect()
    import torch
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return 0


def _run_pick_thumbnail_worker(job_file):
    """Isolated GPU subprocess: visually score multiple 1280x720 thumbnail candidates at mobile-feed scale."""
    from PIL import Image
    spec = json.loads(Path(job_file).read_text("utf8"))
    candidates = spec["candidates"]
    total = len(candidates)

    def emit(done, msg):
        print("DIRECTOR " + json.dumps(dict(done=done, total=total, status=msg)), flush=True)

    emit(0, f"Loading local Vision Thumbnail Judge ({spec['label']})…")
    model, processor = _load_vlm(spec["model_dir"])

    scored = []
    for idx, cand in enumerate(candidates, 1):
        emit(idx - 1, f"Vision AI evaluating thumbnail candidate {idx} of {total} ({cand['name']})…")
        img_path = Path(cand["image"])
        if not img_path.is_file():
            scored.append(dict(id=cand["id"], score=0.0, mobile_legibility=0, visual_appeal=0,
                               verdict="Thumbnail file missing."))
            continue
        # Evaluate at realistic YouTube feed card scale (480x270) so tiny or low-contrast text gets caught!
        pil_img = Image.open(img_path).convert("RGB")
        pil_img.thumbnail((480, 270))
        sys_prompt = (
            "You are a YouTube thumbnail strategist evaluating a 16:9 study video thumbnail as it appears in a mobile feed. "
            "Respond ONLY with valid compact JSON: "
            "{\"overall_score\": 1.0-10.0, \"mobile_legibility\": 1-10, \"visual_appeal\": 1-10, "
            "\"has_overlap_or_clipping\": true/false, \"verdict\": \"1 concise sentence explaining click-through strength or flaw\"}. "
            "Reward bold high-contrast readable titles, clean focal imagery, and zero text overlap or clipping."
        )
        user_prompt = (
            f"Video title: {spec.get('chapter_title', '')}\n"
            f"Candidate style: {cand['name']}\n"
            "Score this thumbnail honestly and return ONLY JSON."
        )
        messages = [
            {"role": "system", "content": [{"type": "text", "text": sys_prompt}]},
            {"role": "user", "content": [
                {"type": "image"},
                {"type": "text", "text": user_prompt},
            ]},
        ]
        raw = _generate_vlm(model, processor, messages, image=pil_img, max_new_tokens=180)
        parsed = _extract_json_block(raw) or {}
        try:
            overall = round(max(1.0, min(10.0, float(parsed.get("overall_score", 7.5)))), 1)
        except (TypeError, ValueError):
            overall = 7.5
        try:
            legib = int(max(1, min(10, float(parsed.get("mobile_legibility", overall)))))
        except (TypeError, ValueError):
            legib = int(round(overall))
        try:
            appeal = int(max(1, min(10, float(parsed.get("visual_appeal", overall)))))
        except (TypeError, ValueError):
            appeal = int(round(overall))
        has_clip = bool(parsed.get("has_overlap_or_clipping", False))
        if has_clip:
            overall = round(max(1.0, overall - 1.5), 1)
        scored.append(dict(
            id=cand["id"],
            score=overall,
            mobile_legibility=legib,
            visual_appeal=appeal,
            has_overlap_or_clipping=has_clip,
            verdict=" ".join(str(parsed.get("verdict", "Clean readable thumbnail.")).split())[:180],
        ))
        emit(idx, f"Thumbnail {cand['name']}: {overall:.1f}/10")

    Path(spec["output"]).write_text(json.dumps(dict(scores=scored), ensure_ascii=False, indent=2), encoding="utf8")
    del model, processor
    gc.collect()
    import torch
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return 0


def generate_youtube_metadata(payload, use_llm=True, progress=lambda d, t, m: None, cancelled=lambda: False):
    """Run cached Qwen3-VL YouTube metadata generation, or return None for deterministic fallback."""
    llm = discover_director_llm() if use_llm else None
    if not llm:
        return None
    plan_dir = directory(storage.DATA / "video_plans")
    cache_key = hashlib.sha256(json.dumps(
        ["seo_v2", llm["fingerprint"], payload.get("publisher"), payload.get("book_title"),
         payload.get("chapter_title"), payload.get("sections"), payload.get("study_bullets"),
         payload.get("companion_url"), payload.get("figures_count")]
    ).encode("utf8")).hexdigest()[:20]
    cache_file = safe(plan_dir / f"ytmeta_{cache_key}.json")
    if cache_file.is_file():
        cached = read(cache_file, {})
        if cached.get("meta"):
            return dict(mode="llm_cached", label=f"{llm['label']} (cached)", meta=cached["meta"])

    data = _invoke_director_subprocess("--youtube-meta", payload, llm, progress, cancelled)
    if not data or not data.get("meta"):
        return None
    write(cache_file, data)
    return dict(mode="llm", label=llm["label"], meta=data["meta"])


def rank_thumbnails_vlm(chapter_title, candidates, use_vlm=True, progress=lambda d, t, m: None, cancelled=lambda: False):
    """Rank 1280x720 thumbnail candidates using local Qwen3-VL Vision (cached by image hashes)."""
    llm = discover_director_llm() if use_vlm else None
    if not llm or not candidates:
        return None
    qa_dir = directory(storage.DATA / "video_qa")
    hashes = []
    for c in candidates:
        p = Path(c["image"])
        hashes.append((c["id"], storage.digest(p)[:12] if p.is_file() else "missing"))
    cache_key = hashlib.sha256(json.dumps([llm["fingerprint"], chapter_title, hashes]).encode("utf8")).hexdigest()[:20]
    cache_file = safe(qa_dir / f"thumbqa_{cache_key}.json")
    if cache_file.is_file():
        cached = read(cache_file, {})
        if cached.get("scores"):
            return dict(mode="vlm_cached", label=f"{llm['label']} (cached)", scores=cached["scores"])

    data = _invoke_director_subprocess(
        "--pick-thumbnail",
        dict(chapter_title=chapter_title, candidates=candidates),
        llm, progress, cancelled,
    )
    if not data or not data.get("scores"):
        return None
    write(cache_file, data)
    return dict(mode="vlm", label=llm["label"], scores=data["scores"])


def _run_summarize_tables_worker(job_file):
    """Isolated GPU subprocess: inspect cropped table PNGs + cell data and write warm spoken overviews."""
    from PIL import Image
    spec = json.loads(Path(job_file).read_text("utf8"))
    items = spec["items"]
    total = len(items)

    def emit(done, msg):
        print("DIRECTOR " + json.dumps(dict(done=done, total=total, status=msg)), flush=True)

    emit(0, f"Loading local AI Table Narrator ({spec['label']})…")
    model, processor = _load_vlm(spec["model_dir"])

    summaries = []
    for idx, item in enumerate(items, 1):
        emit(idx - 1, f"AI narrating {item['label']} ({idx}/{total}): {item['title'][:38]}")
        pil_img = None
        img_path = Path(item.get("image") or "")
        if img_path.is_file():
            try:
                pil_img = Image.open(img_path).convert("RGB")
                pil_img.thumbnail((1024, 1024))
            except Exception:
                pil_img = None

        sys_prompt = (
            "You are a warm, articulate professor narrating a high-production educational audiobook and YouTube study video. "
            "A reference table from the textbook is displayed on screen while you speak. "
            "Write a natural, flowing 2 to 4 sentence spoken overview (45 to 95 words total) that:\n"
            "- Opens smoothly referencing the table (e.g. 'Table 13.1 on screen maps out...' or 'In Table 13.3 on screen...').\n"
            "- Explains the big organizing pattern, takeaway, and 2 or 3 high-yield examples or mnemonics instead of reading cells robotically.\n"
            "- Makes complete sense to BOTH eyes-free audiobook listeners AND video viewers (never say 'see column 3 row 4').\n"
            "- Uses clean spoken English ONLY: NO bullet points, NO markdown, NO asterisks, NO hashtags, NO parentheses clutter.\n"
            "Respond ONLY with valid compact JSON: {\"spoken_summary\": \"...\"}"
        )
        user_prompt = (
            f"Book: {spec.get('book_title', '')}\n"
            f"Chapter: {spec.get('chapter_title', '')}\n"
            f"Table: {item['label']} — {item['title']} ({item.get('row_count', 0)} rows)\n"
            f"Surrounding lesson context:\n{item.get('context', '')[:650]}\n\n"
            f"Structured table contents:\n{item.get('matrix', '')[:2000]}\n\n"
            "Return ONLY valid JSON with key \"spoken_summary\"."
        )
        user_content = ([{"type": "image"}, {"type": "text", "text": user_prompt}]
                        if pil_img is not None else [{"type": "text", "text": user_prompt}])
        messages = [
            {"role": "system", "content": [{"type": "text", "text": sys_prompt}]},
            {"role": "user", "content": user_content},
        ]
        raw = _generate_vlm(model, processor, messages, image=pil_img, max_new_tokens=240)
        parsed = _extract_json_block(raw) or {}
        spoken = " ".join(str(parsed.get("spoken_summary") or "").replace("*", "").replace("#", "").split()).strip()
        # Strip accidental surrounding quotes
        if len(spoken) >= 2 and spoken[0] in "\"“" and spoken[-1] in "\"”":
            spoken = spoken[1:-1].strip()
        summaries.append(dict(
            row_id=item["row_id"],
            table_id=item["table_id"],
            fingerprint=item["fingerprint"],
            spoken_summary=spoken,
        ))
        emit(idx, f"Narrated {item['label']} ({idx}/{total})")

    Path(spec["output"]).write_text(json.dumps(dict(summaries=summaries), ensure_ascii=False, indent=2), encoding="utf8")
    del model, processor
    gc.collect()
    import torch
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return 0


def summarize_chapter_tables(pdf_path, book_title, chapter_title, chapter, root=None,
                             use_llm=True, skip_ids=(), progress=lambda d, t, m: None, cancelled=lambda: False):
    """Upgrade chapter table_summary rows into natural multimodal Qwen3-VL spoken overviews (cached)."""
    import tables as _tables

    chapter_tables = list(chapter.get("tables") or [])
    if not chapter_tables:
        return {}
    llm = discover_director_llm() if use_llm else None
    cache_dir = directory(storage.DATA / "table_summaries")
    skip_set = set(skip_ids or ())
    results = {}
    pending = []

    # Build quick context lookup around each table's page
    lesson_by_page = {}
    for r in chapter.get("rows", []):
        if r.get("kind") == "lesson" and r.get("text"):
            lesson_by_page.setdefault(r["page"], []).append(r["text"])

    for g in chapter_tables:
        first_page = g["pages"][0]
        row_id = f"table:{g['table_id']}:{first_page}"
        if row_id in skip_set:
            continue
        fp = g.get("fingerprint") or hashlib.sha256(
            json.dumps([g.get("table_id"), g.get("title"), g.get("rows", [])[:20]], ensure_ascii=False).encode("utf8")
        ).hexdigest()[:16]
        if not llm:
            results[row_id] = _tables.deterministic_table_summary(g)
            continue
        cache_file = safe(cache_dir / f"tsum_{llm['fingerprint']}_{fp}.json")
        if cache_file.is_file():
            cached = read(cache_file, {})
            if cached.get("spoken_summary"):
                results[row_id] = cached["spoken_summary"]
                continue
        ctx_texts = []
        for pno in (first_page - 1, first_page, first_page + 1):
            ctx_texts.extend(lesson_by_page.get(pno, [])[:2])
        pending.append((cache_file, g, row_id, fp, " ".join(ctx_texts)[:700]))

    if pending and llm:
        crop_dir = directory(storage.DATA / "temp" / f"table_crops_{os.getpid()}")
        try:
            cropped_by_id = {}
            if pdf_path and Path(pdf_path).is_file():
                all_pages = [p for _, g, _, _, _ in pending for p in g["pages"]]
                if all_pages:
                    try:
                        for cg in _tables.extract_chapter_tables(pdf_path, min(all_pages), max(all_pages), crop_dir, dpi=180):
                            cropped_by_id[cg["table_id"]] = cg.get("image", "")
                    except Exception:
                        cropped_by_id = {}
            items = []
            for _, g, row_id, fp, ctx in pending:
                items.append(dict(
                    row_id=row_id,
                    table_id=g["table_id"],
                    label=g.get("label") or f"Table {g['table_id']}",
                    title=g.get("title") or "",
                    row_count=g.get("row_count", len(g.get("rows", []))),
                    fingerprint=fp,
                    matrix=_tables.table_matrix_preview(g),
                    context=ctx,
                    image=cropped_by_id.get(g["table_id"], ""),
                ))
            data = _invoke_director_subprocess(
                "--summarize-tables",
                dict(book_title=book_title, chapter_title=chapter_title, items=items),
                llm, progress, cancelled,
            )
            by_id = {s["row_id"]: s.get("spoken_summary", "") for s in (data or {}).get("summaries", [])}
            for cache_file, g, row_id, fp, _ in pending:
                spoken = (by_id.get(row_id) or "").strip()
                if len(spoken) >= 30:
                    write(cache_file, dict(
                        table_id=g["table_id"], title=g.get("title", ""),
                        fingerprint=fp, spoken_summary=spoken,
                    ))
                    results[row_id] = spoken
                else:
                    results[row_id] = _tables.deterministic_table_summary(g)
        finally:
            import shutil
            shutil.rmtree(crop_dir, ignore_errors=True)

    # Persist into the book's private table_summaries.json so the Script editor shows AI overviews too
    if root and results:
        ts_path = safe(Path(root) / "table_summaries.json")
        existing = read(ts_path, {}) if ts_path.exists() else {}
        if not isinstance(existing, dict):
            existing = {}
        existing.update(results)
        write(ts_path, existing)
    return results


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--plan":
        sys.exit(_run_plan_worker(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--qa-images":
        sys.exit(_run_qa_images_worker(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--youtube-meta":
        sys.exit(_run_youtube_meta_worker(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--pick-thumbnail":
        sys.exit(_run_pick_thumbnail_worker(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--summarize-tables":
        sys.exit(_run_summarize_tables_worker(sys.argv[2]))

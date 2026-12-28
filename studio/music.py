"""Local background music generation, mood intelligence, seamless looping, and caching.

Runs heavy neural models (ACE-Step 1.5) strictly in an isolated child process with
stage-by-stage VRAM unloading so speech synthesis and music generation never collide
in GPU memory.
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
from time import perf_counter
import wave

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from storage import DATA, ROOT, StudioError, capacity, digest, directory, prepare, read, safe, write

MUSIC_RATE = 48000

MOODS = {
    "auto": {
        "title": "Auto (Match book)",
        "summary": "Automatically chooses an instrumental mood from the book structure and text.",
        "prompt": "",
        "bpm": 72,
        "keyscale": "D major",
        "synth": dict(root=146.83, intervals=(1.0, 1.25, 1.5, 1.875, 2.0), cutoff=900, lfo=0.07),
    },
    "focus": {
        "title": "Focus Study",
        "summary": "Warm felt piano and airy ambient pad designed for textbooks and deep learning.",
        "prompt": (
            "calm warm solo felt piano, soft airy ambient synth pad, gentle low cello sustain, "
            "minimalist study underscore, spacious midrange, relaxed steady pulse, "
            "pure instrumental, no vocals, no drums, no harsh percussion"
        ),
        "bpm": 70,
        "keyscale": "D major",
        "synth": dict(root=146.83, intervals=(1.0, 1.25, 1.5, 2.0, 2.25), cutoff=820, lfo=0.06),
    },
    "documentary": {
        "title": "Warm Documentary",
        "summary": "Intimate chamber strings and soft piano for non-fiction, history, and biography.",
        "prompt": (
            "intimate acoustic piano, soft warm chamber strings, gentle acoustic guitar harmonics, "
            "subtle warm bass drone, thoughtful documentary underscore, open sparse arrangement, "
            "pure instrumental, no vocals, no drums"
        ),
        "bpm": 74,
        "keyscale": "C major",
        "synth": dict(root=130.81, intervals=(1.0, 1.25, 1.5, 1.875, 2.25), cutoff=950, lfo=0.08),
    },
    "cinematic": {
        "title": "Cinematic Wonder",
        "summary": "Sweeping soft orchestral strings and harp for fantasy, sci-fi, and adventure.",
        "prompt": (
            "warm atmospheric orchestral strings, gentle harp arpeggios, airy cinematic ambient pads, "
            "soft French horn sustain, expansive wonder underscore, spacious mix, "
            "pure instrumental, no vocals, no choir, no percussion"
        ),
        "bpm": 76,
        "keyscale": "G major",
        "synth": dict(root=196.00, intervals=(0.5, 1.0, 1.25, 1.5, 2.0), cutoff=1050, lfo=0.05),
    },
    "suspense": {
        "title": "Suspense Underscore",
        "summary": "Subtle atmospheric tension and muted low piano for mystery and thriller prose.",
        "prompt": (
            "subtle dark ambient pads, muted low felt piano notes, soft tense cello drone, "
            "atmospheric mystery underscore, restrained quiet dynamics, spacious arrangement, "
            "pure instrumental, no vocals, no drums"
        ),
        "bpm": 66,
        "keyscale": "D minor",
        "synth": dict(root=146.83, intervals=(0.5, 1.0, 1.1892, 1.5, 1.7818), cutoff=700, lfo=0.045),
    },
    "calm": {
        "title": "Calm Ambient",
        "summary": "Slow, serene pads and warm Rhodes chords for mindfulness, nature, and reflection.",
        "prompt": (
            "serene slow warm ambient synth pads, soft mellow Rhodes chords, gentle acoustic warmth, "
            "peaceful meditative soundscape, unobtrusive steady texture, "
            "pure instrumental, no vocals, no percussion"
        ),
        "bpm": 62,
        "keyscale": "F major",
        "synth": dict(root=174.61, intervals=(0.5, 1.0, 1.25, 1.5, 1.875), cutoff=760, lfo=0.04),
    },
    "lofi": {
        "title": "Warm Lo-Fi Study",
        "summary": "Cozy Rhodes electric piano and warm soft chords for relaxed listening.",
        "prompt": (
            "cozy mellow Rhodes electric piano, warm soft jazz chords, gentle sub bass warmth, "
            "soft lo-fi ambient underscore, understated relaxed groove, "
            "pure instrumental, no vocals, no loud drums"
        ),
        "bpm": 76,
        "keyscale": "A minor",
        "synth": dict(root=110.00, intervals=(1.0, 1.1892, 1.5, 1.7818, 2.25), cutoff=880, lfo=0.09),
    },
}

MOOD_KEYWORDS = {
    "focus": (
        "anatomy", "physiology", "biology", "chemistry", "physics", "calculus", "equation",
        "theorem", "cell", "tissue", "organ", "cardiac", "neuron", "molecule", "protein",
        "chapter review", "key terms", "algorithm", "engineering", "clinical", "medicine",
        "experiment", "hypothesis", "mitochondria", "ventricle", "atrium", "artery", "valve",
    ),
    "suspense": (
        "murder", "detective", "shadow", "secret", "suspect", "blood", "scream", "whisper",
        "mystery", "thriller", "corridor", "midnight", "danger", "trap", "clue", "escape",
        "conspiracy", "fear", "weapon", "vanished", "stranger", "darkness",
    ),
    "cinematic": (
        "galaxy", "starship", "dragon", "kingdom", "magic", "quest", "planet", "orbit",
        "voyage", "realm", "sword", "empire", "prophecy", "horizon", "expedition", "cosmos",
        "ancient", "portal", "castle", "fleet", "frontier", "nebula",
    ),
    "documentary": (
        "century", "history", "historical", "biography", "memoir", "war", "treaty", "nation",
        "president", "economy", "society", "culture", "revolution", "archive", "letter",
        "journal", "government", "industrial", "democracy", "constitution", "civilization",
    ),
    "calm": (
        "forest", "ocean", "mountain", "garden", "meditation", "breath", "mindfulness", "peace",
        "tranquil", "meadow", "sunlight", "river", "stillness", "harmony", "philosophy",
        "solitude", "gentle", "nature", "season", "morning", "calm",
    ),
    "lofi": (
        "coffee", "cafe", "rain", "apartment", "subway", "notebook", "late night", "city",
        "walk", "window", "train", "bookstore", "evening", "vinyl", "headphones", "desk",
    ),
}

KEYSCALES = [f"{root} {quality}" for quality in ("major", "minor")
             for root in ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")]

VOCAL_BLOCKLIST = re.compile(
    r"(?i)\b(?:vocals?|singing|singer|lyrics?|choir|chorus|humming|rap|rapping|spoken|speech|voice|chant)\b"
)


def portable_root(override=None):
    import storage as _storage
    if override:
        return Path(override)
    for name in ("music.json", "qwen.json"):
        cfg = read(_storage.DATA / name, {})
        if cfg.get("portable"):
            return Path(cfg["portable"])
    return None


def discover_acestep(override=None):
    """Locate local ACE-Step 1.5 weights in the managed models folder or a linked ComfyUI install."""
    import storage as _storage
    root = portable_root(override)
    if not root:
        return None
    py = root / "python_embeded" / "python.exe"
    comfy = root / "ComfyUI"
    if not (py.is_file() and (comfy / "comfy" / "ldm" / "ace" / "ace_step15.py").is_file()):
        return None

    def pick(sub, patterns):
        search_roots = [_storage.MODELS_DIR / "acestep", _storage.MODELS_DIR, comfy / "models"]
        for base in search_roots:
            folder = base / sub
            if not folder.is_dir():
                continue
            for pat in patterns:
                matches = sorted(folder.glob(pat))
                if matches:
                    return matches[0]
        return None

    unet = pick("diffusion_models", (
        "acestep_v1.5_xl_turbo*.safetensors",
        "acestep_v1.5_turbo*.safetensors",
        "acestep_v1.5*.safetensors",
    ))
    clip1 = pick("text_encoders", ("qwen_0.6b_ace15*.safetensors",))
    clip2 = pick("text_encoders", (
        "qwen_1.7b_ace15*.safetensors",
        "qwen_4b_ace15*.safetensors",
    ))
    vae = pick("vae", ("ace_1.5_vae*.safetensors", "ace*vae*.safetensors"))
    if not (unet and clip1 and vae):
        return None

    is_turbo = "turbo" in unet.name.lower()
    is_xl = "xl" in unet.name.lower()
    variant = ("XL Turbo" if is_xl and is_turbo else "Turbo" if is_turbo else "XL" if is_xl else "Base")
    files = [f for f in (unet, clip1, clip2, vae) if f is not None]
    fp = hashlib.sha256(
        json.dumps([(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in files]).encode("utf8")
    ).hexdigest()[:16]
    return dict(
        python=py,
        comfy=comfy,
        unet=unet,
        clip1=clip1,
        clip2=clip2,
        vae=vae,
        turbo=is_turbo,
        variant=variant,
        label=f"ACE-Step 1.5 {variant}   ·   Local GPU",
        fingerprint=fp,
    )


def engines():
    available = {}
    ace = discover_acestep()
    if ace:
        available["acestep"] = ace["label"]
    available["ambient"] = "Ambient Synth   ·   Local CPU (zero VRAM)"
    available["file"] = "Custom Audio File   ·   Local track"
    return available


def defaults(prefs=None):
    ace = discover_acestep()
    base = dict(
        enabled=False,
        engine="acestep" if ace else "ambient",
        mood="auto",
        custom_prompt="",
        bpm=0,
        keyscale="",
        duration=60,
        seed=1001,
        vary_chapters=False,
        balance="Balanced",
        gain_offset_db=0.0,
        target_lufs=-19.0,
        intro_outro=True,
        custom_file="",
    )
    if prefs and isinstance(prefs.get("music"), dict):
        saved = prefs["music"]
        for key in base:
            if key in saved:
                base[key] = saved[key]
    if base["mood"] not in MOODS:
        base["mood"] = "auto"
    if base["engine"] not in {"acestep", "ambient", "file"}:
        base["engine"] = "acestep" if ace else "ambient"
    base["duration"] = max(20, min(120, int(base["duration"])))
    base["seed"] = max(0, int(base["seed"]))
    base["gain_offset_db"] = max(-6.0, min(6.0, float(base["gain_offset_db"])))
    base["target_lufs"] = float(base["target_lufs"])
    return base


def analyze_mood(book, chapter_index=None):
    """Deterministically detect the best unobtrusive audiobook underscore mood from text & structure."""
    if not book:
        return "documentary", "General reading default"
    parts = [book.get("title", "")]
    chapters = book.get("chapters", [])
    if chapter_index is not None and 0 <= chapter_index < len(chapters):
        target_chapters = [chapters[chapter_index]]
    else:
        target_chapters = chapters[:6]
    char_budget = 6000
    for ch in target_chapters:
        parts.append(ch.get("title", ""))
        for row in ch.get("rows", []):
            if row.get("kind") in {"lesson", "recap"} and row.get("text"):
                parts.append(row["text"])
                char_budget -= len(row["text"])
                if char_budget <= 0:
                    break
        if char_budget <= 0:
            break
    blob = " ".join(parts).casefold()
    scores = {}
    hits = {}
    for mood, words in MOOD_KEYWORDS.items():
        matched = [w for w in words if re.search(r"\b" + re.escape(w) + r"\b", blob)]
        scores[mood] = len(matched)
        hits[mood] = matched
    if book.get("structured"):
        scores["focus"] += 4
    best = max(scores, key=lambda k: (scores[k], k == "focus", k == "documentary"))
    if scores[best] == 0:
        return "documentary", "Warm default underscore for general prose"
    if book.get("structured") and best == "focus":
        sample_hits = ", ".join(hits["focus"][:3])
        extra = f" ({sample_hits})" if sample_hits else ""
        return "focus", f"Structured textbook detected{extra}"
    sample_hits = ", ".join(hits[best][:3])
    return best, f"Matched {MOODS[best]['title'].lower()} cues ({sample_hits})"


def sanitize_instrumental_prompt(text):
    """Strip vocal descriptors and enforce pure instrumental tags."""
    cleaned = " ".join(text.replace("\r", " ").replace("\n", " ").split()).strip()
    cleaned = VOCAL_BLOCKLIST.sub("", cleaned)
    cleaned = re.sub(r"\s*,\s*,+", ", ", cleaned).strip(" ,")
    if not cleaned:
        cleaned = MOODS["documentary"]["prompt"]
    if "instrumental" not in cleaned.casefold():
        cleaned += ", pure instrumental, no vocals"
    return cleaned[:420]


def resolve_spec(book, prefs, chapter_index=None):
    cfg = defaults(prefs)
    mood_id = cfg["mood"]
    if mood_id == "auto":
        resolved_mood, reason = analyze_mood(book, chapter_index if cfg["vary_chapters"] else None)
    else:
        resolved_mood, reason = mood_id, f"Selected {MOODS[mood_id]['title']}"
    preset = MOODS[resolved_mood]
    raw_prompt = cfg["custom_prompt"].strip() or preset["prompt"]
    prompt = sanitize_instrumental_prompt(raw_prompt)
    bpm = int(cfg["bpm"]) if 40 <= int(cfg["bpm"]) <= 180 else preset["bpm"]
    keyscale = cfg["keyscale"] if cfg["keyscale"] in KEYSCALES else preset["keyscale"]
    seed = int(cfg["seed"]) + (int(chapter_index) * 7919 if cfg["vary_chapters"] and chapter_index is not None else 0)
    engine = cfg["engine"]
    fp = "ambient-v1"
    custom_file = ""
    if engine == "acestep":
        ace = discover_acestep()
        fp = f"acestep-1.5:{ace['fingerprint']}" if ace else "acestep-missing"
    elif engine == "file":
        custom_file = cfg["custom_file"].strip()
        if custom_file and Path(custom_file).is_file():
            fp = "file-v1:" + digest(Path(custom_file))
        else:
            fp = "file-missing"
    cache_key = hashlib.sha256(json.dumps(
        [engine, fp, resolved_mood, prompt, bpm, keyscale, cfg["duration"], seed],
        ensure_ascii=False,
    ).encode("utf8")).hexdigest()[:24]
    return dict(
        engine=engine,
        fingerprint=fp,
        mood=resolved_mood,
        mood_title=preset["title"],
        reason=reason,
        prompt=prompt,
        bpm=bpm,
        keyscale=keyscale,
        duration=cfg["duration"],
        seed=seed,
        custom_file=custom_file,
        cache_key=cache_key,
    )


def inspect_music_wav(path):
    try:
        with wave.open(str(path), "rb") as stream:
            ch, sw, rate, n = (stream.getnchannels(), stream.getsampwidth(),
                               stream.getframerate(), stream.getnframes())
            if ch not in (1, 2) or sw != 2 or rate < 16000 or n < rate * 4:
                return None
            head = stream.readframes(min(n, rate * 2))
            if not head or not head.strip(b"\0"):
                return None
            return dict(channels=ch, rate=rate, frames=n, seconds=n / rate)
    except (OSError, EOFError, wave.Error):
        return None


def make_seamless_loop(samples, sr, crossfade_sec=4.0, trim_sec=1.5):
    """Convert stereo float32 audio (frames, 2) into a seamless equal-power loop."""
    import numpy as np
    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    elif arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.shape[1] > 2:
        arr = arr[:, :2]
    if not len(arr) or not np.isfinite(arr).all():
        raise StudioError("Generated music contained invalid audio samples. Try generating another track.")
    arr = arr - np.mean(arr, axis=0, keepdims=True)
    trim = int(sr * trim_sec)
    if len(arr) > int(sr * (trim_sec * 2 + crossfade_sec * 2 + 4)):
        arr = arr[trim:len(arr) - trim]
    xf = min(int(sr * crossfade_sec), len(arr) // 3)
    if xf > 128:
        t = np.linspace(0.0, 1.0, xf, dtype=np.float32)[:, None]
        fade_in = np.sin(0.5 * math.pi * t)
        fade_out = np.cos(0.5 * math.pi * t)
        seam = arr[:xf] * fade_in + arr[-xf:] * fade_out
        loop = np.concatenate([seam, arr[xf:-xf]], axis=0)
    else:
        loop = arr
    peak = float(np.max(np.abs(loop)))
    if peak < 1e-5:
        raise StudioError("Generated music was silent. Try a different seed or mood.")
    # Normalize loop safely to -3 dBFS peak (0.707) to maximize 16-bit precision without clipping.
    loop = np.clip(loop * (0.707 / peak), -0.98, 0.98)
    return loop


def write_stereo_wav(path, samples, sr=MUSIC_RATE):
    import numpy as np
    pcm = np.clip(np.round(samples * 32767.0), -32768, 32767).astype("<i2")
    tmp = safe(path.with_suffix(".part.wav"))
    with wave.open(str(tmp), "wb") as dest:
        dest.setparams((2, 2, sr, 0, "NONE", "not compressed"))
        dest.writeframes(pcm.tobytes())
    os.replace(tmp, path)


def generate_ambient(spec, target, progress, cancelled):
    """Zero-VRAM local ambient harmonic bed synthesizer (stereo 48 kHz, seamless loop)."""
    import numpy as np
    progress(0, 4, f"Synthesizing {spec['mood_title']} ambient bed (CPU)")
    if cancelled():
        raise StudioError("Stopped background music generation.")
    sr = MUSIC_RATE
    # Generate a clean musical period so loop wrap is mathematically seamless!
    dur = float(max(20, min(90, spec["duration"])))
    n = int(round(dur * sr))
    rng = np.random.default_rng(int(spec["seed"]) & 0xFFFFFFFF)
    synth = MOODS[spec["mood"]]["synth"]
    root = float(synth["root"])
    intervals = synth["intervals"]
    t = np.arange(n, dtype=np.float64) / sr
    # Quantize modulation frequencies to exact integer cycles over dur for perfect seamless wrap!
    cycles = max(1, int(round(synth["lfo"] * dur)))
    lfo1 = 0.5 + 0.5 * np.sin(2.0 * math.pi * cycles * t / dur)
    lfo2 = 0.5 + 0.5 * np.cos(2.0 * math.pi * max(1, cycles + 1) * t / dur)

    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)
    chord_progression = (1.0, 1.122462, 0.890899, 1.0)  # I - II - bVII/VI gentle drift
    prog_len = len(chord_progression)
    # Smooth chord crossfade mask across exact integer periods
    phase = (t / dur) * prog_len
    seg = np.floor(phase).astype(int) % prog_len
    frac = phase - np.floor(phase)
    smooth = 0.5 - 0.5 * np.cos(math.pi * np.clip(frac * 4.0, 0.0, 1.0))
    prev_mult = np.array([chord_progression[(i - 1) % prog_len] for i in range(prog_len)])
    cur_mult = np.array(chord_progression)
    shift_curve = prev_mult[seg] * (1.0 - smooth) + cur_mult[seg] * smooth
    phase_acc = np.cumsum(shift_curve) / sr

    progress(1, 4, "Layering warm harmonic pads")
    for idx, ratio in enumerate(intervals):
        if cancelled():
            raise StudioError("Stopped background music generation.")
        base_f = root * ratio
        detune_l = 1.0 + rng.uniform(-0.0022, 0.0022)
        detune_r = 1.0 + rng.uniform(-0.0022, 0.0022)
        p0 = rng.uniform(0.0, 2.0 * math.pi)
        amp = 0.24 / (1.0 + 0.35 * idx)
        mod = (0.65 + 0.35 * (lfo1 if idx % 2 == 0 else lfo2))
        # Warm fundamental + gentle 2nd harmonic (kept low to leave vocal pocket open!)
        wl = np.sin(2.0 * math.pi * base_f * detune_l * phase_acc + p0)
        wl += 0.22 * np.sin(4.0 * math.pi * base_f * detune_l * phase_acc + p0 * 0.7)
        wr = np.sin(2.0 * math.pi * base_f * detune_r * phase_acc + p0 + 0.4)
        wr += 0.22 * np.sin(4.0 * math.pi * base_f * detune_r * phase_acc + p0 * 0.7 + 0.3)
        pan = 0.35 + 0.30 * (idx / max(1, len(intervals) - 1))
        left += amp * mod * wl * (1.0 - pan * 0.35)
        right += amp * mod * wr * (0.65 + pan * 0.35)

    progress(2, 4, "Shaping gentle acoustic warmth")
    # Subtle soft piano-like bell pulses at gentle intervals (kept soft and warm)
    step_sec = 60.0 / max(50, spec["bpm"]) * 4.0  # one gentle chord note per bar
    pulse_times = np.arange(0.5, dur - 2.0, step_sec)
    for k, pt in enumerate(pulse_times):
        start = int(pt * sr)
        plen = min(int(3.6 * sr), n - start)
        if plen <= 0:
            continue
        pt_arr = np.arange(plen, dtype=np.float64) / sr
        note_f = root * intervals[k % len(intervals)] * (2.0 if k % 3 == 0 else 1.0)
        if note_f > synth["cutoff"]:
            note_f *= 0.5
        env = (1.0 - np.exp(-pt_arr / 0.035)) * np.exp(-pt_arr / 1.45)
        tone = 0.14 * env * (np.sin(2.0 * math.pi * note_f * pt_arr)
                             + 0.18 * np.sin(4.0 * math.pi * note_f * pt_arr))
        pan = 0.4 + 0.2 * ((k % 3) - 1)
        left[start:start + plen] += tone * (1.0 - pan * 0.3)
        right[start:start + plen] += tone * (0.7 + pan * 0.3)

    # Gentle 1-pole low-pass warmth smoothing (keeps high-mid clean for speech!)
    alpha = min(0.95, (2.0 * math.pi * synth["cutoff"] / sr) / (1.0 + 2.0 * math.pi * synth["cutoff"] / sr))
    stereo = np.stack([left, right], axis=1).astype(np.float32)
    # Fast vectorized smoothing via 2-pass short moving average kernel proportional to cutoff
    klen = max(3, int(round(sr / (synth["cutoff"] * 3.5))))
    if klen > 1:
        kernel = np.hanning(klen + 2)[1:-1].astype(np.float32)
        kernel /= np.sum(kernel)
        stereo[:, 0] = np.convolve(stereo[:, 0], kernel, mode="same")
        stereo[:, 1] = np.convolve(stereo[:, 1], kernel, mode="same")

    progress(3, 4, "Building seamless loop")
    loop = make_seamless_loop(stereo, sr, crossfade_sec=min(4.0, dur * 0.15), trim_sec=0.5)
    write_stereo_wav(target, loop, sr)
    progress(4, 4, "Ambient music bed ready")
    return dict(path=str(target), cached=False, engine="ambient", mood=spec["mood"],
                seconds=len(loop) / sr, peak_vram_mib=0)


def prepare_custom_file(spec, target, progress, cancelled):
    """Decode and loop-prepare a user-supplied local instrumental audio file."""
    import imageio_ffmpeg
    import numpy as np
    src = Path(spec["custom_file"])
    if not src.is_file():
        raise StudioError("The selected background music file is missing. Choose another audio file.")
    progress(0, 3, f"Loading {src.name}")
    if cancelled():
        raise StudioError("Stopped background music preparation.")
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error",
        "-i", str(src), "-vn", "-ac", "2", "-ar", str(MUSIC_RATE),
        "-t", "240", "-f", "f32le", "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=120,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if res.returncode != 0 or not res.stdout:
        raise StudioError("Could not decode the selected music file. Use a valid WAV, MP3, M4A, or FLAC track.")
    progress(1, 3, "Building seamless loop")
    samples = np.frombuffer(res.stdout, dtype="<f4").reshape(-1, 2).copy()
    loop = make_seamless_loop(samples, MUSIC_RATE, crossfade_sec=4.0, trim_sec=0.5)
    progress(2, 3, "Saving prepared music bed")
    write_stereo_wav(target, loop, MUSIC_RATE)
    progress(3, 3, "Custom music bed ready")
    return dict(path=str(target), cached=False, engine="file", mood=spec["mood"],
                seconds=len(loop) / MUSIC_RATE, peak_vram_mib=0)


def _clear_cuda(mm, torch):
    mm.unload_all_models()
    mm.soft_empty_cache()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _zero_out_cond(conditioning, torch):
    out = []
    for item in conditioning:
        meta = item[1].copy()
        for key in ("pooled_output", "conditioning_lyrics", "conditioning_scale", "direct_context"):
            val = meta.get(key)
            if val is not None:
                meta[key] = torch.zeros_like(val)
        out.append([torch.zeros_like(item[0]), meta])
    return out


def _move_cond_cpu(conditioning, torch):
    out = []
    for item in conditioning:
        meta = {k: (v.detach().cpu() if isinstance(v, torch.Tensor) else v) for k, v in item[1].items()}
        out.append([item[0].detach().cpu(), meta])
    return out


def _init_dynamic_vram(comfy_dir):
    """Initialize ComfyUI DynamicVRAM (comfy-aimdo) BEFORE torch is imported when possible."""
    if os.name == "nt":
        os.environ["MIMALLOC_PURGE_DELAY"] = "0"
    if str(comfy_dir) not in sys.path:
        sys.path.insert(0, str(comfy_dir))
    if "torch" in sys.modules:
        return False
    try:
        import comfy_aimdo.control
        comfy_aimdo.control.init(simple_vram_headroom=None, nvml_pressure=True)
        return True
    except Exception:
        return False


def _enable_dynamic_vram_devices(mm):
    try:
        import comfy.memory_management
        import comfy.model_patcher
        import comfy_aimdo.control
        devices = mm.get_all_torch_devices()
        try:
            ok = comfy_aimdo.control.init_devices((d.index, 0) for d in devices)
        except TypeError:
            ok = comfy_aimdo.control.init_devices(d.index for d in devices)
        if ok:
            comfy_aimdo.control.set_log_error()
            comfy.model_patcher.CoreModelPatcher = comfy.model_patcher.ModelPatcherDynamic
            comfy.memory_management.aimdo_enabled = True
            return True
    except Exception:
        pass
    return False


def generate_acestep_inprocess(spec, target, progress, cancelled, aimdo_preinit=False):
    """Run ACE-Step 1.5 with DynamicVRAM + strict stage-by-stage GPU unloading."""
    ace = discover_acestep()
    if not ace:
        raise StudioError("ACE-Step 1.5 weights were not found. Check Local AI setup or choose Ambient Synth.")
    if not aimdo_preinit:
        aimdo_preinit = _init_dynamic_vram(ace["comfy"])
    elif str(ace["comfy"]) not in sys.path:
        sys.path.insert(0, str(ace["comfy"]))
    import torch
    if not torch.cuda.is_available():
        raise StudioError("ACE-Step 1.5 requires a CUDA GPU. Choose Ambient Synth for CPU-only systems.")
    free_bytes, total_bytes = torch.cuda.mem_get_info()
    free_gb = free_bytes / (2**30)
    if free_gb < 5.5:
        raise StudioError(
            f"ACE-Step 1.5 needs at least 5.5 GB of free GPU memory ({free_gb:.1f} GB free). "
            "Close other GPU applications, release the narrator GPU, or choose Ambient Synth."
        )

    import comfy.model_management as mm
    import comfy.model_sampling
    import comfy.sample
    import comfy.sd
    import comfy.utils

    if aimdo_preinit:
        _enable_dynamic_vram_devices(mm)

    # Adaptive VRAM tiering: enable layer streaming automatically when free VRAM is tight.
    if free_gb < 10.8:
        mm.vram_state = mm.VRAMState.LOW_VRAM
    use_lm_planner = bool(ace["clip2"] is not None and free_gb >= 7.2)
    steps = 8 if ace["turbo"] else 28
    cfg = 1.0 if ace["turbo"] else 5.0
    total_steps = steps + 4
    t_start = perf_counter()
    torch.cuda.reset_peak_memory_stats()

    def check_cancel():
        if cancelled():
            mm.interrupt_current_processing(True)
            raise StudioError("Stopped background music generation.")

    try:
        with torch.inference_mode():
            # Stage 1: Text encoding + optional semantic LM planner (unloaded completely afterwards!)
            check_cancel()
            progress(0, total_steps, "Loading ACE-Step 1.5 text encoder")
            clip_paths = [str(ace["clip1"])]
            if use_lm_planner:
                clip_paths.append(str(ace["clip2"]))
            clip = comfy.sd.load_clip(ckpt_paths=clip_paths, clip_type=comfy.sd.CLIPType.ACE)
            check_cancel()
            progress(1, total_steps, f"Planning {spec['mood_title']} instrumental arrangement")
            tokens = clip.tokenize(
                spec["prompt"],
                lyrics="",
                bpm=int(spec["bpm"]),
                duration=float(spec["duration"]),
                timesignature=4,
                language="en",
                keyscale=spec["keyscale"],
                seed=int(spec["seed"]),
                generate_audio_codes=use_lm_planner,
                cfg_scale=2.0,
                temperature=0.85,
                top_p=0.9,
                top_k=0,
                min_p=0.0,
            )
            positive = _move_cond_cpu(clip.encode_from_tokens_scheduled(tokens), torch)
            negative = _zero_out_cond(positive, torch)
            del clip, tokens
            _clear_cuda(mm, torch)

            # Stage 2: DiT flow-matching sampling (unloaded completely afterwards!)
            check_cancel()
            progress(2, total_steps, f"Loading ACE-Step 1.5 {ace['variant']} diffusion model")
            model = comfy.sd.load_diffusion_model(str(ace["unet"]))
            m = model.clone()

            class _AuraFlowSampling(comfy.model_sampling.ModelSamplingDiscreteFlow, comfy.model_sampling.CONST):
                pass

            original_ms = m.get_model_object("model_sampling")
            ms = _AuraFlowSampling(model.model.model_config)
            ms.set_parameters(shift=3.0, multiplier=1.0)
            if hasattr(original_ms, "noise_scale"):
                ms.set_noise_scale(original_ms.noise_scale)
            m.add_object_patch("model_sampling", ms)
            model = m

            length = round(float(spec["duration"]) * 48000 / 1920)
            latent = torch.zeros([1, 64, length], device=mm.intermediate_device(), dtype=mm.intermediate_dtype())
            latent = comfy.sample.fix_empty_latent_channels(model, latent, None, 1764)
            noise = comfy.sample.prepare_noise(latent, int(spec["seed"]), None)

            def on_step(step, x0, x, n_steps):
                if cancelled():
                    mm.interrupt_current_processing(True)
                    raise StudioError("Stopped background music generation.")
                progress(2 + step + 1, total_steps, f"Composing background music  ·  step {step + 1} of {n_steps}")

            samples = comfy.sample.sample(
                model, noise, steps=steps, cfg=cfg, sampler_name="euler", scheduler="simple",
                positive=positive, negative=negative, latent_image=latent,
                denoise=1.0, callback=on_step, disable_pbar=True, seed=int(spec["seed"]),
            )
            samples = samples.detach().cpu()
            del model, m, positive, negative, noise, latent
            _clear_cuda(mm, torch)

            # Stage 3: Stereo 48 kHz VAE decode (inference_mode + tiled chunking keeps VRAM < 2 GB!)
            check_cancel()
            progress(total_steps - 1, total_steps, "Decoding 48 kHz stereo audio")
            vae_sd = comfy.utils.load_torch_file(str(ace["vae"]))
            vae = comfy.sd.VAE(sd=vae_sd)
            try:
                if samples.shape[-1] > 1000 or free_gb < 10.0:
                    decoded = vae.decode_tiled(samples, tile_x=512, tile_y=512, overlap=64).movedim(-1, 1)
                else:
                    decoded = vae.decode(samples).movedim(-1, 1)
            except RuntimeError as exc:
                if "out of memory" not in str(exc).lower():
                    raise
                _clear_cuda(mm, torch)
                decoded = vae.decode_tiled(samples, tile_x=256, tile_y=256, overlap=32).movedim(-1, 1)
            std = torch.std(decoded, dim=[1, 2], keepdim=True) * 5.0
            std[std < 1.0] = 1.0
            audio = (decoded / std)[0].detach().cpu().float().numpy().T  # (frames, channels)
            sr = int(getattr(vae, "audio_sample_rate_output", getattr(vae, "audio_sample_rate", MUSIC_RATE)))
            peak_vram = round(torch.cuda.max_memory_reserved() / 2**20)
            del vae, vae_sd, samples, decoded
            _clear_cuda(mm, torch)

        loop = make_seamless_loop(audio, sr, crossfade_sec=4.0, trim_sec=1.5)
        if sr != MUSIC_RATE:
            # Resample neatly via FFmpeg if a non-48kHz checkpoint were ever used.
            raw_tmp = safe(target.with_suffix(".sr.wav"))
            write_stereo_wav(raw_tmp, loop, sr)
            import imageio_ffmpeg
            subprocess.run(
                [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-nostdin", "-v", "error",
                 "-i", str(raw_tmp), "-ar", str(MUSIC_RATE), "-ac", "2", "-c:a", "pcm_s16le", str(target)],
                check=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            raw_tmp.unlink(missing_ok=True)
        else:
            write_stereo_wav(target, loop, MUSIC_RATE)
        elapsed = perf_counter() - t_start
        progress(total_steps, total_steps, f"Background track ready ({elapsed:.1f}s)")
        return dict(
            path=str(target),
            cached=False,
            engine="acestep",
            mood=spec["mood"],
            seconds=len(loop) / sr,
            peak_vram_mib=peak_vram,
            render_seconds=round(elapsed, 2),
        )
    finally:
        mm.interrupt_current_processing(False)
        _clear_cuda(mm, torch)


def _run_acestep_subprocess(spec, target, progress, cancelled):
    """Run ACE-Step 1.5 in a clean isolated child process so the OS reclaims 100% of VRAM on exit."""
    ace = discover_acestep()
    if not ace:
        raise StudioError("ACE-Step 1.5 is not configured. Check Local AI setup or choose Ambient Synth.")
    job_file = safe(DATA / "temp" / f"music-job-{spec['cache_key']}.json")
    write(job_file, dict(spec=spec, target=str(target)))
    script = ROOT / "studio" / "music.py"
    if not script.is_file():
        script = Path(__file__).resolve()
    cmd = [str(ace["python"]), "-B", "-u", str(script), "--generate", str(job_file)]
    import storage as _storage
    env = os.environ.copy()
    env["AUDIOBOOK_DATA"] = str(_storage.DATA)
    env["AUDIOBOOK_MODELS"] = str(_storage.MODELS_DIR)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = None
    error = ""
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          cwd=str(DATA), env=env, creationflags=flags) as proc:
        try:
            for raw in proc.stdout:
                if cancelled():
                    safe(DATA / "stop").touch()
                line = raw.decode("utf8", "replace").strip()
                if not line.startswith("STUDIO "):
                    continue
                msg = json.loads(line[7:])
                if "status" in msg:
                    progress(msg.get("done", 0), msg.get("total", 0), msg["status"])
                elif "result" in msg:
                    result = msg["result"]
                elif "error" in msg:
                    error = msg["error"]
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
            job_file.unlink(missing_ok=True)
    if error:
        raise StudioError(error)
    if not result or not inspect_music_wav(target):
        err_tail = ""
        try:
            err_tail = (proc.stderr.read() or b"").decode("utf8", "replace").strip().splitlines()[-1]
        except Exception:
            pass
        detail = f" ({err_tail[:140]})" if err_tail else ""
        raise StudioError(f"Background music generation did not finish{detail}. Check GPU memory and try again.")
    return result


def ensure_bed(book, prefs, progress, cancelled=lambda: False, chapter_index=None):
    """Return a cached or freshly generated seamless 48 kHz stereo instrumental WAV."""
    spec = resolve_spec(book, prefs, chapter_index=chapter_index)
    cache_dir = directory(DATA / "music")
    target = safe(cache_dir / f"{spec['cache_key']}.wav")
    existing = inspect_music_wav(target) if target.exists() else None
    if existing:
        return dict(path=str(target), cached=True, engine=spec["engine"], mood=spec["mood"],
                    mood_title=spec["mood_title"], reason=spec["reason"], seconds=existing["seconds"],
                    spec=spec, peak_vram_mib=0)
    capacity(cache_dir, 64 * 1024**2)
    if spec["engine"] == "ambient":
        out = generate_ambient(spec, target, progress, cancelled)
    elif spec["engine"] == "file":
        out = prepare_custom_file(spec, target, progress, cancelled)
    elif spec["engine"] == "acestep":
        out = _run_acestep_subprocess(spec, target, progress, cancelled)
    else:
        raise StudioError("Choose a supported background music engine.")
    out.update(mood_title=spec["mood_title"], reason=spec["reason"], spec=spec)
    return out


def _cli_main():
    prepare()

    def emit(**values):
        print("STUDIO " + json.dumps(values, ensure_ascii=True), flush=True)

    try:
        if len(sys.argv) != 3 or sys.argv[1] != "--generate":
            raise StudioError("Invalid music worker arguments.")
        ace = discover_acestep()
        aimdo_preinit = _init_dynamic_vram(ace["comfy"]) if ace else False
        payload = read(Path(sys.argv[2]))
        result = generate_acestep_inprocess(
            payload["spec"],
            safe(Path(payload["target"])),
            lambda d, t, s: emit(done=d, total=t, status=s),
            lambda: (DATA / "stop").exists(),
            aimdo_preinit=aimdo_preinit,
        )
        emit(result=result)
    except Exception as exc:
        import traceback
        traceback.print_exc(file=sys.stderr)
        msg = str(exc) if isinstance(exc, StudioError) else (
            "The GPU ran out of memory while composing music. Close other GPU apps or choose Ambient Synth."
            if "out of memory" in str(exc).lower()
            else f"Music generation failed ({type(exc).__name__}). Try again or choose Ambient Synth."
        )
        emit(error=msg)
        sys.exit(1)


if __name__ == "__main__":
    _cli_main()

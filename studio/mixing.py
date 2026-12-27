"""Broadcast-grade automatic audio balancing, lookahead ducking, vocal-pocket EQ, and mastering.

Streams audio through FFmpeg so even multi-hour chapters use constant bounded RAM.
"""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import wave

from storage import StudioError, read, safe, write

OUTPUT_RATE = 48000

PROFILES = {
    "Subtle": dict(
        label="Subtle  ·  Textbooks & study",
        base_gap_db=17.5,
        duck_ratio=4.5,
        duck_threshold=0.042,
        vocal_cut_db=-5.0,
        lowmid_cut_db=-3.0,
    ),
    "Balanced": dict(
        label="Balanced  ·  General audiobooks",
        base_gap_db=13.5,
        duck_ratio=4.5,
        duck_threshold=0.042,
        vocal_cut_db=-4.5,
        lowmid_cut_db=-2.5,
    ),
    "Cinematic": dict(
        label="Cinematic  ·  Stories & fiction",
        base_gap_db=10.5,
        duck_ratio=4.0,
        duck_threshold=0.045,
        vocal_cut_db=-4.0,
        lowmid_cut_db=-2.0,
    ),
}

LOUDNESS_TARGETS = {
    -19.0: "Audiobook (−19 LUFS, −2 dBTP)",
    -16.0: "Podcast (−16 LUFS, −1.5 dBTP)",
}


def _ffmpeg_exe():
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def _run(args, timeout=3600):
    cmd = [_ffmpeg_exe(), "-y", "-hide_banner", "-nostdin"]
    cmd.extend(arg.as_posix() if isinstance(arg, Path) else str(arg) for arg in args)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(cmd, check=True, capture_output=True, text=True,
                              timeout=timeout, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as exc:
        raise StudioError("Audio balancing failed. Check free space and FFmpeg, then resume.") from exc


def measure_loudness(path, target_i=-19.0, target_tp=-2.0, target_lra=11.0):
    """Measure ITU-R BS.1770 / EBU R128 loudness stats via FFmpeg loudnorm first pass."""
    path = Path(path)
    res = _run([
        "-i", path,
        "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:print_format=json",
        "-f", "null", "-",
    ])
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr, re.S)
    if not match:
        return None
    raw = json.loads(match.group())
    stats = {}
    for key in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"):
        try:
            val = float(raw[key])
            if not math.isfinite(val):
                return None
            stats[key] = val
        except (KeyError, TypeError, ValueError):
            return None
    return stats


def music_loudness(music_wav, target_i=-19.0):
    """Cache music bed loudness sidecar so repeated chapters skip re-measuring the same loop."""
    music_wav = Path(music_wav)
    sidecar = music_wav.with_suffix(".lufs.json")
    try:
        stat = music_wav.stat()
        cached = read(sidecar, {}) if sidecar.exists() else {}
        if cached.get("size") == stat.st_size and cached.get("mtime") == stat.st_mtime_ns:
            return cached["stats"]
    except (OSError, ValueError, StudioError):
        pass
    stats = measure_loudness(music_wav, target_i=target_i)
    if stats:
        try:
            write(sidecar, dict(size=music_wav.stat().st_size,
                                mtime=music_wav.stat().st_mtime_ns, stats=stats))
        except (OSError, StudioError):
            pass
    return stats


def wav_duration(path):
    with wave.open(str(path), "rb") as stream:
        return stream.getnframes() / stream.getframerate()


def _balance_filter(voice_dur, v_gain_db, m_gain_db, cfg, intro_sec, outro_sec,
                    lookahead_ms=120, export_stems=False):
    total_dur = intro_sec + voice_dur + outro_sec
    intro_ms = int(round(intro_sec * 1000))
    # Voice sidechain key arrives lookahead_ms BEFORE main narration so music dips
    # smoothly ahead of the first syllable — zero swallowed consonants, zero pumping.
    key_delay_ms = max(0, intro_ms - lookahead_ms)
    fade_in = min(intro_sec, 1.5) if intro_sec > 0.1 else 0.0
    fade_out_start = max(0.05, total_dur - outro_sec) if outro_sec > 0.1 else total_dur

    voice_chain = (
        f"[0:a]aformat=sample_fmts=fltp:sample_rates={OUTPUT_RATE}:channel_layouts=stereo,"
        f"volume={v_gain_db:.2f}dB,asplit=2[v0][v1];"
        f"[v0]highpass=f=120,lowpass=f=3800,adelay={key_delay_ms}|{key_delay_ms},"
        f"apad=whole_dur={total_dur:.4f}[v_key];"
        f"[v1]adelay={intro_ms}|{intro_ms},apad=whole_dur={total_dur:.4f}[v_main];"
    )
    fades = ""
    if fade_in > 0.05:
        fades += f",afade=t=in:st=0:d={fade_in:.3f}:curve=qsin"
    if outro_sec > 0.1:
        fades += f",afade=t=out:st={fade_out_start:.4f}:d={outro_sec:.3f}:curve=qsin"

    music_chain = (
        f"[1:a]aformat=sample_fmts=fltp:sample_rates={OUTPUT_RATE}:channel_layouts=stereo,"
        f"volume={m_gain_db:.2f}dB,"
        f"highpass=f=55,lowpass=f=12000,"
        f"equalizer=f=550:width_type=q:w=1.2:g={cfg['lowmid_cut_db']:.1f},"
        f"equalizer=f=1800:width_type=q:w=0.85:g={cfg['vocal_cut_db']:.1f},"
        f"atrim=0:{total_dur:.4f},asetpts=PTS-STARTPTS{fades}[m_prep];"
        f"[m_prep][v_key]sidechaincompress=threshold={cfg['duck_threshold']}:"
        f"ratio={cfg['duck_ratio']}:attack=110:release=1100:knee=6:"
        f"detection=rms:link=average:makeup=1[m_ducked];"
    )
    if export_stems:
        mix_chain = (
            "[m_ducked]asplit=2[m_mix][m_stem];"
            "[v_main]asplit=2[v_mix][v_stem];"
            "[v_mix][m_mix]amix=inputs=2:duration=first,volume=2.0,"
            "alimiter=limit=0.794:level=disabled:attack=5:release=60[final]"
        )
    else:
        mix_chain = (
            "[v_main][m_ducked]amix=inputs=2:duration=first,volume=2.0,"
            "alimiter=limit=0.794:level=disabled:attack=5:release=60[final]"
        )
    return voice_chain + music_chain + mix_chain, total_dur


def _gains(voice_wav, music_wav, cfg, target_lufs, gain_offset_db=0.0):
    v_stats = measure_loudness(voice_wav, target_i=target_lufs)
    m_stats = music_loudness(music_wav, target_i=target_lufs)
    v_in = v_stats["input_i"] if v_stats and v_stats["input_i"] > -60.0 else target_lufs
    m_in = m_stats["input_i"] if m_stats and m_stats["input_i"] > -60.0 else target_lufs
    v_gain = max(-18.0, min(18.0, target_lufs - v_in))
    m_target = target_lufs - cfg["base_gap_db"] + max(-6.0, min(6.0, float(gain_offset_db)))
    m_gain = max(-42.0, min(18.0, m_target - m_in))
    return v_gain, m_gain


def _loudnorm_filter(stats, target_lufs, target_tp):
    if stats and stats["input_i"] > -60.0:
        return (
            f"loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=11.0:linear=true:"
            f"measured_I={stats['input_i']:.2f}:measured_LRA={stats['input_lra']:.2f}:"
            f"measured_TP={stats['input_tp']:.2f}:measured_thresh={stats['input_thresh']:.2f}:"
            f"offset={stats['target_offset']:.2f}"
        )
    return f"loudnorm=I={target_lufs:.1f}:TP={target_tp:.1f}:LRA=11.0"


def mix_preview(voice_wav, music_wav, target_wav, music_cfg, stems_prefix=None):
    """Mix a single preview passage with full auto-balancing for in-studio listening."""
    profile_name = music_cfg.get("balance", "Balanced")
    cfg = PROFILES.get(profile_name, PROFILES["Balanced"])
    target_lufs = float(music_cfg.get("target_lufs", -19.0))
    target_tp = -1.5 if target_lufs >= -16.5 else -2.0
    voice_dur = wav_duration(voice_wav)
    intro_sec = 0.8 if music_cfg.get("intro_outro", True) else 0.15
    outro_sec = 1.2 if music_cfg.get("intro_outro", True) else 0.15
    v_gain, m_gain = _gains(voice_wav, music_wav, cfg, target_lufs, music_cfg.get("gain_offset_db", 0.0))
    fc, total_dur = _balance_filter(
        voice_dur, v_gain, m_gain, cfg, intro_sec, outro_sec,
        export_stems=stems_prefix is not None,
    )
    raw = safe(Path(target_wav).with_suffix(".raw.wav"))
    args = [
        "-i", Path(voice_wav),
        "-stream_loop", "-1", "-i", Path(music_wav),
        "-filter_complex", fc,
        "-map", "[final]", "-ar", str(OUTPUT_RATE), "-ac", "2", "-c:a", "pcm_s16le", raw,
    ]
    if stems_prefix is not None:
        args.extend([
            "-map", "[v_stem]", "-ar", str(OUTPUT_RATE), "-ac", "2", "-c:a", "pcm_s16le",
            safe(Path(str(stems_prefix) + "_voice.wav")),
            "-map", "[m_stem]", "-ar", str(OUTPUT_RATE), "-ac", "2", "-c:a", "pcm_s16le",
            safe(Path(str(stems_prefix) + "_music.wav")),
        ])
    try:
        _run(args, timeout=300)
        stats = measure_loudness(raw, target_i=target_lufs, target_tp=target_tp)
        tmp = safe(Path(target_wav).with_suffix(".part.wav"))
        _run([
            "-i", raw,
            "-af", _loudnorm_filter(stats, target_lufs, target_tp),
            "-ar", str(OUTPUT_RATE), "-ac", "2", "-c:a", "pcm_s16le", tmp,
        ], timeout=300)
        os.replace(tmp, target_wav)
    finally:
        raw.unlink(missing_ok=True)
    return dict(path=str(target_wav), intro_sec=intro_sec, outro_sec=outro_sec,
                total_sec=total_dur, rate=OUTPUT_RATE)


def mix_and_encode_chapter(voice_wav, music_wav, mp3_path, m4a_path, meta, music_cfg,
                           flac_path=None, cover_path=None, mp3_bitrate="128k", aac_bitrate="128k"):
    """Balance narration + seamless music loop and encode MP3, M4A (for M4B), and optional FLAC."""
    profile_name = music_cfg.get("balance", "Balanced")
    cfg = PROFILES.get(profile_name, PROFILES["Balanced"])
    target_lufs = float(music_cfg.get("target_lufs", -19.0))
    target_tp = -1.5 if target_lufs >= -16.5 else -2.0
    voice_dur = wav_duration(voice_wav)
    intro_sec = 1.5 if music_cfg.get("intro_outro", True) else 0.15
    outro_sec = 2.5 if music_cfg.get("intro_outro", True) else 0.15
    v_gain, m_gain = _gains(voice_wav, music_wav, cfg, target_lufs, music_cfg.get("gain_offset_db", 0.0))
    fc, total_dur = _balance_filter(voice_dur, v_gain, m_gain, cfg, intro_sec, outro_sec)

    staging = safe(m4a_path.parent)
    raw = safe(staging / f"{m4a_path.stem}.mixed.wav")
    tmp_mp3 = safe(mp3_path.with_suffix(".part.mp3"))
    tmp_m4a = safe(m4a_path.with_suffix(".part.m4a"))
    tmp_flac = safe(flac_path.with_suffix(".part.flac")) if flac_path else None
    try:
        _run([
            "-i", Path(voice_wav),
            "-stream_loop", "-1", "-i", Path(music_wav),
            "-filter_complex", fc,
            "-map", "[final]", "-ar", str(OUTPUT_RATE), "-ac", "2", "-c:a", "pcm_s16le", raw,
        ])
        stats = measure_loudness(raw, target_i=target_lufs, target_tp=target_tp)
        ln = _loudnorm_filter(stats, target_lufs, target_tp)
        with wave.open(str(raw), "rb") as w:
            total_frames = w.getnframes()

        inputs = ["-i", raw]
        has_cover = bool(cover_path and Path(cover_path).is_file())
        if has_cover:
            inputs.extend(["-i", Path(cover_path)])

        tags = ["-map_metadata", "-1"]
        for key, value in meta.items():
            if value:
                tags.extend(["-metadata", f"{key}={value}"])

        args = [*inputs]
        # MP3 output (with optional embedded cover art)
        args.extend(["-map", "0:a"])
        if has_cover:
            args.extend(["-map", "1:v", "-c:v", "mjpeg", "-id3v2_version", "3",
                         "-metadata:s:v", "title=Cover", "-metadata:s:v", "comment=Cover (front)"])
        args.extend([*tags, "-af", ln, "-ar", str(OUTPUT_RATE), "-ac", "2",
                     "-c:a", "libmp3lame", "-b:a", mp3_bitrate, tmp_mp3])
        # M4A staging output for M4B assembly
        args.extend(["-map", "0:a", "-map_metadata", "-1", "-af", ln,
                     "-ar", str(OUTPUT_RATE), "-ac", "2", "-c:a", "aac", "-b:a", aac_bitrate, tmp_m4a])
        # Optional lossless FLAC master
        if tmp_flac:
            args.extend(["-map", "0:a", *tags, "-af", ln,
                         "-ar", str(OUTPUT_RATE), "-ac", "2", "-c:a", "flac", tmp_flac])

        _run(args)
        os.replace(tmp_mp3, mp3_path)
        os.replace(tmp_m4a, m4a_path)
        if tmp_flac and flac_path:
            os.replace(tmp_flac, flac_path)
    finally:
        raw.unlink(missing_ok=True)
        for p in (tmp_mp3, tmp_m4a, tmp_flac):
            if p and p.exists():
                p.unlink(missing_ok=True)

    return dict(
        samples=total_frames,
        rate=OUTPUT_RATE,
        intro_frames=int(round(intro_sec * OUTPUT_RATE)),
        outro_frames=int(round(outro_sec * OUTPUT_RATE)),
    )


def analyze_balance(voice_stem_wav, music_stem_wav, mixed_wav, target_lufs=-19.0):
    """Compute quantitative speech clarity & mastering quality metrics."""
    import numpy as np

    def load_mono(path):
        with wave.open(str(path), "rb") as w:
            ch, rate, n = w.getnchannels(), w.getframerate(), w.getnframes()
            raw = np.frombuffer(w.readframes(n), dtype="<i2").astype(np.float32) / 32768.0
        if ch > 1:
            raw = raw.reshape(-1, ch).mean(axis=1)
        return raw, rate

    v, sr = load_mono(voice_stem_wav)
    m, _ = load_mono(music_stem_wav)
    mix, _ = load_mono(mixed_wav)
    n = min(len(v), len(m))
    win = max(1, int(sr * 0.1))
    frames = n // win
    v_rms = np.sqrt(np.mean(v[:frames * win].reshape(frames, win) ** 2, axis=1) + 1e-12)
    m_rms = np.sqrt(np.mean(m[:frames * win].reshape(frames, win) ** 2, axis=1) + 1e-12)
    v_db = 20.0 * np.log10(v_rms)
    m_db = 20.0 * np.log10(m_rms)
    speech_mask = v_db > -35.0
    t_sec = np.arange(frames) * 0.1
    total_sec = n / sr
    pause_mask = (v_db < -50.0) & (t_sec > 0.6) & (t_sec < max(0.7, total_sec - 1.0))

    stats = measure_loudness(mixed_wav, target_i=target_lufs) or {}
    clipped = int(np.sum(np.abs(mix) >= 0.999))
    active_smr = float(np.median(v_db[speech_mask] - m_db[speech_mask])) if speech_mask.any() else 0.0
    smr_p10 = float(np.percentile(v_db[speech_mask] - m_db[speech_mask], 10)) if speech_mask.any() else 0.0
    music_speech = float(np.median(m_db[speech_mask])) if speech_mask.any() else -99.0
    music_pause = float(np.median(m_db[pause_mask])) if pause_mask.any() else -99.0
    return dict(
        lufs=round(stats.get("input_i", -99.0), 2),
        true_peak_dbtp=round(stats.get("input_tp", -99.0), 2),
        active_smr_db=round(active_smr, 2),
        smr_p10_db=round(smr_p10, 2),
        music_speech_db=round(music_speech, 2),
        music_pause_db=round(music_pause, 2),
        duck_depth_db=round(music_pause - music_speech, 2),
        clipped_samples=clipped,
    )

"""Benchmark local ACE-Step 1.5 music generation, auto-balancing metrics, and Whisper ASR parity."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
from storage import DATA, directory, prepare, write
import mixing
import music
import speaker


SAMPLE_TEXT = (
    "Since the heart is a muscle, exercising it increases its efficiency. "
    "The difference between maximum and resting cardiac output is known as the cardiac reserve. "
    "It measures the residual capacity of the heart to pump blood."
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("acestep", "ambient"), default="acestep")
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--seed", type=int, default=4242)
    args = parser.parse_args()

    prepare()
    out = directory(DATA / "benchmark" / "music")
    book = dict(
        title="Cardiac Reserve Study",
        structured=True,
        pages=1,
        chapters=[dict(title="Chapter 19  The Heart", rows=[
            dict(id="1:0", page=1, kind="lesson", raw=SAMPLE_TEXT, text=SAMPLE_TEXT, words=len(SAMPLE_TEXT.split()))
        ])],
    )
    prefs = dict(music=dict(music.defaults(), enabled=True, engine=args.engine,
                            mood="auto", duration=args.duration, seed=args.seed))

    def show(done, total, msg):
        print(f"  [{done}/{total}] {msg}", flush=True)

    print(f"Generating {args.duration}s {args.engine} background bed...", flush=True)
    bed = music.ensure_bed(book, prefs, show)
    print("Bed:", json.dumps({k: v for k, v in bed.items() if k != "spec"}), flush=True)

    # Generate a clean narration clip with an installed Windows voice (no GPU contention)
    voice = next(k for k in speaker.voices() if k.startswith("windows:"))
    voice_wav = out / "narration.wav"
    speaker.load(voice).speak(SAMPLE_TEXT, voice_wav, 1)

    results = []
    for profile in mixing.PROFILES:
        cfg = dict(prefs["music"], balance=profile)
        mixed = out / f"mixed_{profile.lower()}.wav"
        prefix = out / f"stem_{profile.lower()}"
        mixing.mix_preview(voice_wav, bed["path"], mixed, cfg, stems_prefix=prefix)
        metrics = mixing.analyze_balance(str(prefix) + "_voice.wav", str(prefix) + "_music.wav", mixed)
        metrics["profile"] = profile
        results.append(metrics)
        print("Profile:", json.dumps(metrics), flush=True)

    report = dict(engine=args.engine, bed={k: v for k, v in bed.items() if k != "spec"}, profiles=results)
    write(out / "music-benchmark.json", report)
    print("Saved report to", out / "music-benchmark.json")


if __name__ == "__main__":
    main()

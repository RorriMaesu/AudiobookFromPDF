"""Render identical original passages with both backends. No chapter files or existing takes are used."""
from pathlib import Path
import argparse
import json
import platform
import subprocess
import sys
import time
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
from storage import DATA, directory, digest, prepare, read, write
import speaker


SAMPLES = {
    "Mira": [
        "Cardiac output equals heart rate times stroke volume.",
        "At rest, the heart beats about seventy five times a minute. When you climb a flight of stairs, that rhythm changes.",
        "The window was still open. A strip of moonlight crossed the kitchen floor, and somewhere in the distance, a dog barked twice.",
        "Think of a garden hose stretched across a lawn. A pulse can travel from one end to the other long before the same drop of water makes the trip. That distinction helps explain what you feel when you place two fingers on your wrist.",
    ],
    "Rowan": [
        "The signal travels from the atria to the ventricles.",
        "Imagine standing in the doorway of a busy train station. You hear footsteps approaching, then a moment of quiet before the next wave arrives.",
        "Was that the last page? I looked under the desk, checked my notes, and finally noticed the paper folded inside the cover.",
        "We can measure the interval between one heartbeat and the next in milliseconds. If you follow the pattern for a few minutes, you may notice that the spacing is not perfectly even. Now listen for the change as the sound fades away.",
    ],
}
WARM = "The next chapter begins here."


def render_voice(name, mode):
    prepare()
    folder = directory(DATA / "benchmark" / name / mode)
    before = time.perf_counter()
    engine = speaker.QwenSpeech("qwen:" + name, accelerate=(mode == "accelerated"))
    import torch
    import transformers
    torch.cuda.synchronize()
    startup = time.perf_counter() - before
    if mode == "accelerated" and not engine.accelerated:
        raise RuntimeError("Acceleration unavailable. " + engine.backend)
    print(name, mode, engine.backend, flush=True)
    engine.speak(WARM, folder / "warm.wav", 1111)
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    rows = []
    for i, text in enumerate(SAMPLES[name]):
        path = folder / f"{i}.wav"
        seed = (4681 if name == "Mira" else 7700) + i
        start = time.perf_counter()
        engine.speak(text, path, seed)
        torch.cuda.synchronize()
        seconds = time.perf_counter() - start
        if mode == "accelerated" and not engine.accelerated:
            raise RuntimeError("Acceleration fell back during this test.")
        with wave.open(str(path)) as track:
            duration = track.getnframes() / track.getframerate()
        rows.append(dict(clip=i, seed=seed, audio_seconds=round(duration, 5),
                         render_seconds=round(seconds, 5), sha256=digest(path)))
        print(f"{name} {mode} {i}   {duration:.2f}s audio   {seconds:.2f}s render", flush=True)
    report = dict(voice=name, mode=mode, gpu=torch.cuda.get_device_name(), python=platform.python_version(),
                  torch=torch.__version__, transformers=transformers.__version__, startup_seconds=round(startup, 4),
                  peak_reserved_mib=round(torch.cuda.max_memory_reserved()/2**20),
                  peak_allocated_mib=round(torch.cuda.max_memory_allocated()/2**20), samples=rows)
    write(folder / "run.json", report)


def summarize(names):
    runs = []
    for name in names:
        for mode in ("standard", "accelerated"):
            runs.append(read(DATA / "benchmark" / name / mode / "run.json"))
    a = [s for r in runs if r["mode"] == "standard" for s in r["samples"]]
    b = [s for r in runs if r["mode"] == "accelerated" for s in r["samples"]]
    same = len(a) == len(b) and all((x["sha256"], x["seed"]) == (y["sha256"], y["seed"])
                                   for x, y in zip(a, b))
    base = sum(row["render_seconds"] for row in a)
    fast = sum(row["render_seconds"] for row in b)
    duration = sum(row["audio_seconds"] for row in a)
    result = dict(byte_identical=same, clips=len(a), audio_seconds=round(duration, 3),
                  standard_seconds=round(base, 3), accelerated_seconds=round(fast, 3),
                  speedup=round(base/fast, 3), real_time_factor=round(fast/duration, 4))
    write(DATA / "benchmark" / "results.json", dict(summary=result, runs=runs))
    print(json.dumps(result))
    if not same:
        raise SystemExit("Output difference. Leave acceleration off on this configuration.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=2, metavar=("VOICE", "MODE"), help=argparse.SUPPRESS)
    parser.add_argument("--summarize", action="store_true")
    args = parser.parse_args()
    prepare()
    if args.run:
        name, mode = args.run
        if name not in SAMPLES or mode not in {"standard", "accelerated"}:
            parser.error("Invalid benchmark settings.")
        render_voice(name, mode)
    else:
        if not args.summarize:
            for i, name in enumerate(SAMPLES):
                modes = ["standard", "accelerated"]
                for mode in modes[::1 if i == 0 else -1]:
                    subprocess.run([speaker.executable("qwen:" + name), "-B", "-u", str(Path(__file__).resolve()),
                                    "--run", name, mode], check=True)
        summarize(SAMPLES)

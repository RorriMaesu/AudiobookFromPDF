# 13 · Local Background Music & Automatic Audio Balancing

AudiobookFromPDF can automatically compose, loop, and mix unobtrusive local background music underneath every chapter—without cloud APIs, without running out of GPU memory, and without drowning out the narrator.

## 1. Local Open-Weights Music Model Research (2026)

We evaluated the leading open-weights local music generation families for pure instrumental audiobook underscoring on consumer Windows GPUs (8–16 GB VRAM):

| Model | Audio Output | Instrumental Quality | Max Clip | VRAM Footprint | License | Fit for Audiobooks |
| --- | --- | --- | --- | --- | --- | --- |
| **ACE-Step 1.5 XL Turbo** | **48 kHz stereo** | Rich acoustic piano, strings, ambient pads; native empty-lyrics instrumental mode | Up to 10 min | **Stage-offloaded 6–16 GB** (DynamicVRAM) | **MIT / Apache-2.0** | **Best overall (selected primary)** |
| HeartMuLa (3B) | 48 kHz stereo | Strong modular arrangement, vocal-oriented | Multi-minute | ~8–12 GB | Apache-2.0 | Good runner-up; heavier vocal bias |
| Stable Audio Open Small | 44.1 kHz stereo | Crisp short textures & sound design | ~11 s | < 4 GB | Stability Community (<$1M rev) | Too short for evolving musical beds |
| Meta MusicGen (Small/Med) | 32 kHz | Reliable instrumental loops | ~30 s | 4–8 GB | CC BY-NC 4.0 (non-commercial) | Older fidelity; non-commercial license |
| YuE / YuE2 | 44.1 kHz | Full vocal song structure | 6+ min | 16–24 GB | Restricted CC BY-NC | Vocal-first; too heavy for desktop |

**Why ACE-Step 1.5 XL Turbo wins:** Commercial-friendly open weights, native 48 kHz stereo studio quality, pure instrumental control (`lyrics=""` plus vocal-term sanitization), and **8-step flow-matching turbo sampling** (AuraFlow `shift=3.0`, `cfg=1.0`, `euler`/`simple`).

For machines without a CUDA GPU or installed weights, AudiobookFromPDF also includes:
- **Ambient Synth (Local CPU):** Built-in 48 kHz stereo harmonic pad synthesizer using **0 MB VRAM** and running in under 1 second.
- **Custom Local Track:** Load any local `.wav`, `.mp3`, `.m4a`, or `.flac` instrumental file and apply the exact same seamless looping and automatic audio balancing.

## 2. Zero-OOM Memory Architecture

Loading Qwen3-TTS 1.7B (~5.5 GB) alongside ACE-Step 1.5's DualCLIP text encoders (4.6 GB), XL Turbo DiT (9.3 GB), and stereo VAE (0.3 GB) simultaneously would exceed 16 GB VRAM and crash with OOM. AudiobookFromPDF prevents OOM through **five independent layers of defense**:

1. **Strict Process-Level GPU Exclusivity:** Before any ACE-Step 1.5 generation runs, any warm Qwen3-TTS worker session is retired and closed (`speaker.session_key` + `Worker` lifecycle), guaranteeing 100% OS-level VRAM release before music generation begins.
2. **Isolated Short-Lived Music Subprocess:** `studio/music.py` runs ACE-Step 1.5 in a dedicated child process. When the track finishes, the child exits and Windows/CUDA immediately reclaim 100% of GPU buffers before Qwen3-TTS loads for narration.
3. **Pre-Torch DynamicVRAM (`comfy-aimdo`):** Initializes `comfy_aimdo.control.init()` before importing PyTorch, cutting model load time from 60+ seconds to **0.1–0.2 seconds** and streaming large layers cleanly across VRAM budgets.
4. **Stage-by-Stage Unloading & `torch.inference_mode()`:**
   - **Stage 1 (DualCLIP Qwen 0.6B + 1.7B LM Planner):** Encodes prompt & plans semantic codes → moves conditioning to CPU → unloads completely (`unload_all_models` + `soft_empty_cache` + `gc.collect`).
   - **Stage 2 (8-step XL Turbo DiT):** Runs flow-matching sampling → moves latent to CPU → unloads completely.
   - **Stage 3 (48 kHz Stereo VAE Decode):** Runs strictly under `torch.inference_mode()` (avoiding a 24 GB autograd activation spike!) with automatic `decode_tiled` fallback for long clips or tight GPUs.
5. **Bounded Seamless Looping + Content-Addressed Caching:** Generates a rich 30–90 second instrumental bed, trims unstable edges, wraps the tail into the head with an **equal-power cosine/sine crossfade** ($\sin^2 + \cos^2 = 1$, zero energy dip, zero click), and caches it by content hash in `DATA/music/`. Re-exports, script edits, and pronunciation changes reuse the cached music bed with **0 seconds of GPU work**.

### Live RTX 5060 Ti (16 GB) Telemetry

| Stage | Timing | Memory Behavior |
| --- | ---: | --- |
| Stage 1 · DualCLIP load + 150-token LM plan | 0.2 s load · 1.5 s LM (97.4 it/s) | 9,916 MiB free → 10,064 MiB free after unload |
| Stage 2 · XL Turbo 9.3 GB DiT load + 8 turbo steps | 0.1 s load · **0.8 s sampling (0.1 s/step)** | DynamicVRAM fits cleanly; 10,606 MiB free after unload |
| Stage 3 · 60 s 48 kHz stereo VAE decode (`inference_mode`) | **1.48 s** | 4,193 MiB peak alloc · 7,370 MiB free |
| Subprocess exit handoff | < 0.2 s | 15,172 / 16,311 MiB free before Qwen3-TTS starts |

## 3. Automatic Audio Balancing DSP (Never Drowns Out Narration)

Naive fixed-volume mixing fails whenever a narrator is quiet or a generated music bed is mastered hot. In our real test, raw Qwen Mira narration measured **−25.49 LUFS** while raw ACE-Step 1.5 music measured **−11.74 LUFS**—a **13.75 dB imbalance** that would completely bury the voice without automatic balancing.

`studio/mixing.py` runs a streaming constant-RAM FFmpeg mastering pipeline (~150× real-time on CPU):

1. **Independent Measure-First Loudness Normalization (ITU-R BS.1770 / EBU R128):** Measures both narration and music integrated LUFS before mixing and aligns music to an exact baseline offset below voice.
2. **Acoustic Vocal-Pocket EQ Carving on Music:**
   - High-pass at `55 Hz` (removes sub-bass rumble) and gentle low-pass at `12 kHz` (leaves vocal air open).
   - Smooth wide parametric dips at `550 Hz` (−2 to −3 dB) and `1.8 kHz` (−4 to −5 dB) carve a natural pocket across the human speech intelligibility band (`300 Hz – 4 kHz`).
3. **120 ms Lookahead Smooth Envelope Auto-Ducking:**
   - Voice is split into a pristine main stereo-centered stream (delayed 120 ms) and a band-passed (`120–3800 Hz`) sidechain trigger key (undelayed).
   - Because the trigger arrives **120 ms before the narrator speaks**, music dips smoothly *ahead* of every initial consonant—zero swallowed syllables!
   - A `110 ms` attack, `1100 ms` release, and `knee=6` eliminate choppy "pumping" between words and commas while letting music bloom warmly during genuine chapter/paragraph pauses.
4. **Musical Intros, Outros & Two-Pass EBU R128 Mastering:**
   - Optional smooth 1.5 s musical intro fade-in and 2.5 s outro bloom/fade-out, with exact `intro_frames` recorded in `index.json` so Whisper audio verification stays 100% sample-accurate.
   - Final two-pass linear `loudnorm` + lookahead limiter guarantees **−19.0 LUFS / −2.0 dBTP** (or **−16.0 LUFS / −1.5 dBTP** podcast preset) with **zero clipped samples**.

### Measured Quality & Whisper ASR Intelligibility Benchmark

Tested with real Qwen3-TTS Mira narration (`−25.49 LUFS` raw) + live ACE-Step 1.5 XL Turbo track (`−11.74 LUFS` raw), verified with local Whisper `small.en`:

| Balance Profile | Final Loudness | True Peak | Active Speech-to-Music Ratio | Auto-Duck Depth | Clipped Samples | Whisper `small.en` Transcript vs Dry Voice |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **Subtle** (Textbooks & study) | −19.20 LUFS | −2.0 dBTP | **+28.46 dB** | 8.0 dB | 0 | **100% character-identical** |
| **Balanced** (General audiobooks) | −19.20 LUFS | −2.0 dBTP | **+24.44 dB** | 8.0 dB | 0 | **100% character-identical** |
| **Cinematic** (Stories & fiction) | −19.41 LUFS | −2.0 dBTP | **+20.67 dB** | 7.5 dB | 0 | **100% character-identical** |

Repeat the benchmark anytime with:

```powershell
python -B tools/benchmark_music.py --engine acestep --duration 30
```

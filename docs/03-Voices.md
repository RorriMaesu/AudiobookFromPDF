# 03 · Narrator research

**Research snapshot · 26 December 2026.** Start with a known-working Qwen narrator. Challenge it with Phonon 31M for English presets and ZONOS3-Mini for expressive control. Put VoxCPM2 and Ming 0.5B through the same passages before locking the default. A short demo can sell a voice that becomes exhausting after twenty minutes.

## What actually ran

One Windows RTX 5060 Ti reported 16,311 MiB of total memory and CUDA capability 12.0. The test used the local Qwen node package's underlying Python model API directly, outside the ComfyUI server. It generated an original synthetic voice, unloaded VoiceDesign, then reused the same reference audio and exact transcript with Base. No human voice sample was used.

| Operation | Speech produced | Wall time | PyTorch peak reserved |
| --- | ---: | ---: | ---: |
| Load VoiceDesign 1.7B | — | 39.24 s | 4,112 MiB |
| Create reference, seed 42 | 8.46 s | 18.87 s | 4,388 MiB |
| Load Base 1.7B | — | 39.72 s | 4,168 MiB |
| Prepare reference once | — | 5.01 s | 4,208 MiB |
| Mystery, seed 100 | 7.99 s | 13.23 s | 4,938 MiB |
| Dialogue A, seed 101 | 6.31 s | 11.02 s | 4,938 MiB |
| Numbers, seed 102 | 9.11 s | 14.83 s | 5,176 MiB |
| Reflection, seed 103 | 7.83 s | 13.61 s | 5,176 MiB |
| Narrative, seed 104 | 9.35 s | 15.58 s | 5,336 MiB |
| Dialogue B, seed 105 | 7.75 s | 12.75 s | 5,336 MiB |
| **Six Base requests** | **48.33 s** | **81.03 s** | **5.21 GiB max** |

**Interpretation.** Wall seconds divided by audio seconds is the real-time factor (RTF). Lower is faster. These six requests averaged 1.6764, weighted by audio length. They include a retake of the same line. Five unique passages plus one retake are a feasibility check. The process took about 210 seconds including imports, both loads, the reference and all six requests. GPU timings used synchronization around inference. Peak tensor allocation was 4.49 GiB. Reserved memory is the PyTorch allocator's high water mark, excluding some CUDA, desktop and other process use. Longer inputs and different runtimes may need more.

**The audible difference.** In take B the speaker waits longer before “I know.” Both takes say the same words. The later take adds about 1.44 seconds. An automatic transcription comparison would miss the performance choice. Let the listener audition both, then move every later marker by the actual sample-count change.

**Cross-check.** A separate local [Whisper small.en](https://github.com/openai/whisper) pass at 16 kHz recovered the expected wording on inspection, with punctuation and number formatting differences such as “twelve” and “12.” It was given no target transcript. This small check does not establish perfect word accuracy, voice consistency, pronunciation or human preference.

### Reproduction notes

- GPU driver 610.88, embedded Python 3.13.14, torch 2.13.0+cu130, Transformers 5.15.1, locally installed [ComfyUI-Qwen-TTS](https://github.com/flybirdxx/ComfyUI-Qwen-TTS) metadata 1.0.7 with compatibility changes. A stock checkout may differ. Exact weight and source commits were not captured in this pilot. Pin and hash them before a published benchmark.
- Single request at a time, BF16, PyTorch SDPA, native 24 kHz mono. No FlashAttention. The environment also reported a missing SoX executable, which did not block this in-memory reference path. Use a standalone worker with a tested dependency set for distribution.
- Models [VoiceDesign](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign) and [Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base), local-files-only, no network downloads. Set English, max new tokens 280 for the anchor and 360 per passage, package sampling defaults, full audio plus text conditioning. Store the actual reference. A seed alone cannot guarantee identical audio on later builds.
- Direction used for the synthetic reference was “A mature female American audiobook narrator, warm low register, unhurried and clear. Quiet curiosity, subtle sense of mystery, natural pauses. Close clean studio microphone.” See [the audition set](../planning/auditions.csv) for the script.
- No other engine was benchmarked on this machine. No PDF extraction, complete book, ComfyUI HTTP job, live power-loss test or Windows installer was tested in this pilot.

## Selection matrix

The licenses below identify upstream labels and constraints at review time. Check the exact revision, runtime, tokenizer, speaker assets, references and intended use independently. Treat a repository license and the right to publish an audiobook as separate decisions.

| Candidate | Evidence and fit | Decision for this project |
| --- | --- | --- |
| [Qwen3-TTS 1.7B](https://github.com/QwenLM/Qwen3-TTS) | Apache-2.0. VoiceDesign makes a new voice. Base reuses a reference. [CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) offers nine presets, including English-native Ryan and Aiden. | First NVIDIA implementation because it actually ran. Save one approved anchor. Load Base once per queue. CustomVoice is a separate optional pack. |
| [Phonon 31M English](https://huggingface.co/gradium/phonon-31m-en) | Apache-2.0. 24 kHz, CPU-capable, 64.5 MB published q8 weights before runtime and [voice catalog](https://huggingface.co/gradium/phonon-voices). | First CPU audition and candidate for the smallest easy install. Test standalone Windows runtime, local voice loading, long-form pacing and offline normalization. Skip hosted voice creation. The 40M variant has different terms. |
| [ZONOS3-Mini](https://huggingface.co/Zyphra/ZONOS3-Mini) | Apache-2.0. Roughly 800M total and 100M active parameters, 27 supplied references, 44.1 kHz codec. [Developer report](https://huggingface.co/blog/Zyphra/zonos3-mini) describes expressive controls. | Highest-priority alternative for preset variety, character voices and delivery control. Validate Windows kernels and package size. Active parameter count alone cannot predict VRAM. |
| [VoxCPM2](https://huggingface.co/openbmb/VoxCPM2) | Apache-2.0. 2B, 48 kHz, 30 languages, model card estimates about 8 GB VRAM. Voice design and reference conditioning. | Strong fidelity and multilingual challenger. Compare diction, breaths and identity across edits. Check peak memory and any enhancement dependencies separately. |
| [Ming-3.0-tts 0.5B](https://huggingface.co/inclusionAI/Ming-3.0-tts-0.5B) | MIT. English presets, inline performance events, seven languages and an SDPA fallback. Upstream tested on server GPUs. | Try the dense half-billion checkpoint. The [family](https://github.com/inclusionAI/Ming-3.0-tts) also has a much larger MoE. Do not transfer the family leaderboard result to the small checkpoint. |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | Apache-2.0 model. Small, well-established preset baseline. Check selected voice files and phonemizer dependencies. | Second CPU option if Phonon fails packaging or reading tests. Include in blind comparisons even when it loses on features. |
| [Chatterbox Turbo](https://huggingface.co/ResembleAI/chatterbox-turbo) | MIT model card, 350M English engine, performance tags and built-in PerTh watermark. | Optional expressive-reference challenger. Preserve watermarking. A cache labeled Chatterbox does not establish that Turbo is installed. |
| [MOSS-TTS Local Transformer v1.5](https://github.com/OpenMOSS/MOSS-TTS) | 4B, 48 kHz generation and explicit pause control. Family also offers alternative runtimes. | Later long-form trial. Confirm the chosen checkpoint, tokenizer, memory, Windows support and license. Never infer fit from a different quantized sibling. |
| [Breeze TTS 2](https://huggingface.co/BreezeBlue/Breeze-TTS-2) | Published eager estimate about 7.7 GiB, 12 GB minimum recommended. Fast path recommends 24 GB. Local weights and self-hosted output carry noncommercial restrictions. | Private research comparison only, outside the author pack. A hosted subscription does not resolve the self-hosted restriction. |
| [Fish Drama 3](https://huggingface.co/fishaudio/drama-3) and [S2 Pro](https://huggingface.co/fishaudio/s2-pro) | [Official GPU guide](https://github.com/fishaudio/fish-speech/blob/main/docs/en/install.md) lists 48 GB for Drama 3 FP8 and 24 GB for S2 Pro. Distinct license terms. | Exclude from the standard 16 GB GPU setup. Community quantizations and CPU offload need separate evidence, listening tests and rights review. |
| [VibeVoice 1.5B](https://github.com/microsoft/VibeVoice) | Long-form research is relevant, but upstream availability and responsible-use changes complicate reproducible installs. | Defer until a supported reproducible runtime and exact checkpoint terms are confirmed. |

The [Artificial Analysis provider-voice arena](https://artificialanalysis.ai/text-to-speech/leaderboard/provider-voice/open-weights) put Drama 3, Breeze and Ming near the top in this snapshot. Phonon 31M was competitive with larger systems. Each entry uses its own voices. Read the [Open TTS evaluation methodology](https://huggingface.co/blog/open-tts-leaderboard) alongside listener preferences. Neither leaderboard measures your entire chapter after 200 separate joins. [Gradium's December small-model comparison](https://huggingface.co/blog/phonon-small) is useful for future low-power options.

## How to pick a winner

1. **Qualify the build.** Verify offline startup, voice permissions, distribution terms and reproducibility on a clean Windows account. Measure model bytes, total install size, peak GPU use including the process, RAM, load time and space written. Fail any unannounced download or bulk write to the system drive.
2. **Run a short tournament.** Use the same original passages, at least two voices per engine where available, and two seeds on stochastic systems. For preset comparisons choose similar accents and vocal ranges. For reference comparisons use the same consented reference when supported. Keep those two competitions separate.
3. **Listen blind.** Shuffle labels and match loudness only for playback. Score 1–5 per criterion using [the score sheet](../planning/scorecard.csv). Include headphones and an ordinary phone speaker. Let “neither” win. Log corrections separately from taste.
4. **Eliminate failures.** Disqualify unlicensed use, repeated crashes, persistent missing or invented text, audible changes of identity, unreliable offline installation or memory exhaustion. A faster time cannot compensate for missing a paragraph.
5. **Run two finalists for 30 minutes.** Include quiet exposition, dialogue, unfamiliar names and a difficult scanned page. Insert five pickups, play them in context, compare beginning/middle/end for drift and rate fatigue. If possible use three listeners and keep individual scores. A single listener's choice is a preference, not a general result.
6. **Complete an overnight proof.** Render at least one 6–10 hour project with a planned interruption and restart. Count minutes of human repair per finished hour. Publish the measured setup and failures with the results.

Use weights of 30% naturalness, 20% fidelity to words, 15% speaker continuity, 15% phrasing, 10% pickup quality, 5% speed and 5% installation experience. Divide the weighted 1–5 average by five for a percentage. A tentative quality target is at least 4/5 on naturalness and continuity. For near-ties within three percentage points, prefer fewer corrections, then the simpler installation.

## Time and optimization

For 90,000 spoken words at 150 words per minute, expect about 10 hours before extra pauses. At the pilot rate that projects to 16 hours 46 minutes of synthesis, or about 18 hours 26 minutes with 10% extra generated speech. Add model startup, OCR, verification and export. This is an extrapolation from 48 seconds, not a delivery promise.

Build an initial estimate from a representative sample of at least five minutes. Track total actual synthesis time divided by total produced audio per machine, engine, voice, precision and length bucket. Update after each checkpoint. Separate waiting, setup, failed attempts and verification. Show a range while estimates are unstable.

Keep one model warm, reuse the reference, then compare batch sizes one and two on similarly sized passages. Test [faster-qwen3-tts](https://github.com/andimarafioti/faster-qwen3-tts) with its Windows setup and CUDA graph path in a separate environment. Recheck diction and memory after any optimization. Target RTF at or below 0.8 for an eight-hour overnight window on ten hours of speech before overhead. The measured path has not achieved that target.

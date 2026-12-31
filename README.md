<div align="center">

# AudiobookFromPDF

### Listen to the lesson. Skip the links. Keep the recap.

**Turn digital textbooks and PDFs into broadcast-mastered audiobooks and synced 1080p YouTube study videos — 100% locally on Windows.**

[![Watch 28-Chapter Demo Playlist](https://img.shields.io/badge/YouTube%20Demo-28%2F28%20Chapters%20Live-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://www.youtube.com/playlist?list=PLFdDk-4TwWYY)
[![Platform](https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-0078D6?style=for-the-badge&logo=windows&logoColor=white)](docs/11-Desktop.md)
[![Local AI](https://img.shields.io/badge/Local%20AI-Zero%20Cloud%20APIs-10B981?style=for-the-badge)](docs/10-Local-AI.md)
[![Automated QA](https://img.shields.io/badge/Automated%20QA-13--Point%20%2B%20Whisper%20Self--Heal-6366F1?style=for-the-badge)](#3-layer-automated-spoken-narration-qa--self-healing)

[▶ Watch 28-Chapter Live Demo](#-live-demo--full-28-chapter-textbook-on-youtube) &nbsp;·&nbsp;
[Features](#-feature-overview) &nbsp;·&nbsp;
[Quick Start](#-quick-start) &nbsp;·&nbsp;
[YouTube Studio](#-one-click-1080p-youtube-study-videos--ai-auto-publisher) &nbsp;·&nbsp;
[Narration QA](#-3-layer-automated-spoken-narration-qa--self-healing) &nbsp;·&nbsp;
[Background Music](#-automatic-local-background-music--broadcast-mastering) &nbsp;·&nbsp;
[Benchmarks](#-measured-local-gpu-performance) &nbsp;·&nbsp;
[Docs](#-engineering-documentation)

</div>

<br>

![AudiobookFromPDF Windows desktop studio showing chapter selection, reading controls, and live script editor.](docs/screens/desktop.png)

---

## ▶ Live Demo — Full 28-Chapter Textbook on YouTube

Want to hear and see what **AudiobookFromPDF** produces completely hands-free?

Every chapter of the **1,347-page** OpenStax *Anatomy and Physiology 2e* textbook was narrated, scored with local AI background music, audited with local Whisper GPU speech QA, paired with 100% page-synced textbook figures & AI-narrated table cards, rendered to 1080p MP4, and auto-published in exact chapter order to **Libre Stacks** — **100% locally on a single Windows PC (RTX 5060 Ti 16 GB, zero cloud generation APIs)**:

> ### 🎬 **[Watch the Complete 28-Chapter Playlist on YouTube →](https://www.youtube.com/playlist?list=PLFdDk-4TwWYY)**
> *OpenStax Anatomy and Physiology 2e — Full Audiobook + Synced Diagrams* · **28 / 28 chapters live (#1 → #28)** · Linked with companion study app [Osteon — Anatomy in dimension](https://rorrimaesu.github.io/osteon-study/#courses)

### Production Scorecard From the Full 28-Chapter Run

| Metric | Verified Result |
| --- | --- |
| **Full book rendered & published** | **28 / 28 chapters** (`1,347` PDF pages, **40+ hours** of narrated 1080p video) |
| **Spoken Narration QA** | **13,485 spoken takes** audited by local Acoustic Guard + Whisper GPU (`small.en`), **5 real TTS glitches automatically caught & self-healed** before upload |
| **Automated Production QA Gate** | **13 / 13 PASS** per chapter (A/V sync, EBU R128 loudness, 100% textbook diagram/table coverage, Vision Artwork QA, zero raw table recitals, CC attribution) |
| **1080p Video Encode Speed** | **~41–43× real time** with bundled FFmpeg 9.0.2 (a 98-minute 1080p video with live waveform + burned-in captions encodes in **~2 min 20 sec**) |
| **Broadcast Audio Mastering** | **−19.1 to −19.4 LUFS** integrated · **−2.3 to −2.5 dBTP** true peak · **zero clipping** |

### Featured Chapters to Sample

| Chapter | Live YouTube Demo | What It Showcases |
| --- | --- | --- |
| **Chapter 1** | [An Introduction to the Human Body](https://www.youtube.com/watch?v=SpUMKsKZ7S0) | Drive-mode link & glossary filtering, natural Mira neural voice, synced PDF diagrams |
| **Chapter 4** | [The Tissue Level of Organization](https://www.youtube.com/watch?v=YU4Izi0u_bg) | **Smart Table Engine:** conversational AI summary + mnemonic for Table 4.2 over a 220 DPI table card (zero robotic cell recital) |
| **Chapter 6** | [Bone Tissue and the Skeletal System](https://www.youtube.com/watch?v=30jjhHl6Dvw) | **32/32 textbook visuals** (`24` figures + `8` table cards), `6` natural AI table overviews, `0.00s` A/V sync drift |
| **Chapter 20** | [Cardiovascular System: Blood Vessels & Circulation](https://www.youtube.com/watch?v=XCwFjAPh4Nk) | Auto-healed dropped-word take + smart 99-char SEO title tightening (zero truncation) |
| **Chapter 21** | [The Lymphatic and Immune System](https://www.youtube.com/watch?v=qXBhzTL2eL4) | **46/46 synced figures & tables** (`10` AI table overviews), `611/611` Whisper-verified takes |
| **Chapter 25** | [The Urinary System](https://www.youtube.com/watch?v=L6l3QnVKNhU) | **33/33 synced visuals**, `9.5/10` Vision-QA artwork, `598/598` Whisper-verified takes |

### Audio-Only Downloads (MP3 / M4B)

- **Quick 2-minute sample (MP3 · 2.0 MB):** [examples/chapter13-nervous-system-sample.mp3](examples/chapter13-nervous-system-sample.mp3) *(click **View raw** on GitHub to play in your browser)*
- **Full 1 hr 37 min Chapter 13 Audiobook (M4B with chapter markers, 192 kbps MP3 & VTT/SRT transcripts):** [GitHub Release (`example-chapter13`)](https://github.com/RorriMaesu/AudiobookFromPDF/releases/tag/example-chapter13) · [Measured stats & license details](examples/README.md)

---

## Why AudiobookFromPDF?

On page 50 of a college anatomy textbook, the glossary ends halfway down the page and the chapter recap starts right underneath it. Skip that page and you lose the recap; read everything verbatim and your commute turns into a dictionary recital full of raw URLs, figure callouts, and robotic table cells.

**AudiobookFromPDF** parses real PDF structure — bookmarks, typography, bounding boxes, diagrams, and multi-page tables — so **Drive mode** keeps the lesson and recap flowing naturally while letting you inspect every skipped block, edit text, customize medical pronunciations, add local AI background music, and automatically render and publish verified 1080p YouTube study videos.

---

## ✨ Feature Overview

| Capability | What It Does |
| --- | --- |
| **Smart PDF Parsing & Drive Mode** | Keeps lessons and chapter recaps while filtering web links, interactive boxes, glossaries, and boilerplate. Repairs PDF line-break hyphens (`sub-divided` → `subdivided`), merges wrapped/cross-page bullets, and smooths print pointers (`(see Figure 1.12)`). |
| **Local Neural & Windows Voices** | Instant out-of-the-box Windows SAPI voices plus local GPU **Qwen3-TTS 1.7B** (**Mira** & **Rowan**) with CUDA graph acceleration (`~2.6× RT`) and `~2.1s` warm preview retakes. |
| **3-Layer Spoken Narration QA** | `<2 ms` per-take Acoustic Guard + salted seed / sentence-split auto-retry + automatic local **Whisper GPU (`small.en`)** audit & self-healing + hard YouTube `FAIL` gate so gargling, loops, or dropped words never reach listeners. |
| **Smart Table Engine (`Qwen3-VL 4B`)** | Detects single- and multi-page PDF tables, mutes raw cell recitals, splits tall tables into widescreen 220 DPI cards with repeated headers, and generates warm 2–4 sentence spoken overviews for both video viewers and eyes-free listeners. |
| **100% Page-Synced Visuals** | Extracts raster diagrams, pure-vector figures, table cards, and uncaptioned illustrations at 220 DPI. Matches sub-figures (`1.10a/b`), staggers multi-figure callouts, and rotates grounded study-note cards to eliminate dead zones. |
| **Local Background Music & Mastering** | Local **ACE-Step 1.5 XL Turbo** (GPU, zero-OOM DynamicVRAM isolation), zero-VRAM **Ambient Synth** (CPU), or custom tracks — auto mood detection, EBU R128 loudness matching, vocal-pocket EQ, and **120 ms lookahead sidechain ducking** mastered to **−19 LUFS / −2 dBTP**. |
| **Fast Local AI Artwork + Vision QA** | Supports **Z-Image-Turbo 6B** (`~4s/img`), **FLUX.2 [klein] 4B** (`~1.5s/img`), **Qwen-Image 2.1**, or instant CPU Editorial Canvas. **Qwen3-VL 4B** inspects every generated image for garbled text or artifacts and auto-regenerates failures before encoding. |
| **5×–8× Faster 1080p Video Engine** | Bundled **FFmpeg 9.0.2** with a 4 fps ASS caption pre-stage, `stillimage` x264 tuning (`~41–43× RT` with live waveform), and automatic `h264_nvenc` GPU acceleration when waveform is off. |
| **In-App YouTube SEO & Auto-Publisher** | RFC 8252 PKCE OAuth + Windows DPAPI encrypted tokens, guided non-technical setup wizard, search-first SEO titles (`<Publisher> <Book> Chapter <N> Audiobook \| <Topic>`), sanitized descriptions, priority tags, 4-candidate Vision-ranked `1280×720` Thumbnail Lab, 8 MB resumable uploads, and chapter-ordered playlist sorting. |
| **Overnight One-by-One Auto-Queue** | Click **Queue all** (or launch via `--book <key> --auto-queue all`) to run `Audio → Narration QA → 1080p Video → 13-pt QA → YouTube Publish` chapter by chapter — auto-skipping completed chapters (`✓ Audio` / `✓ Video` / `✓ YT`), resuming mid-stage, preventing Windows sleep, and auto-resuming uploads after Pacific midnight quota resets. |
| **Medical Pronunciations & Units** | Automatic 225-term glossary pronunciation profiles, per-book custom overrides, recurring-term Whisper batch review, and scientific/unit normalization (`100 bpm`, `mmHg`, `m2` → `square meters`, `Ca2+` → `calcium two plus`). |
| **Zero-Friction Windows App** | Lightweight Setup Wizard (`~107 MB`, no bundled multi-GB weights) & Portable ZIP, choose any drive/folder for app & models, 10× parallel resumable in-app Model Downloader, compact GUI (`940×660`), and a skippable 60 FPS animated interactive tutorial (`Ctrl+H`). |

---

## 🚀 Quick Start

1. **Install or run portable on Windows:**
   - Run **`AudiobookFromPDF-Setup.exe`** or extract **`AudiobookFromPDF-Portable-win-x64.zip`** (built via `packaging\Build-Windows.ps1`), **or** run from source:
     ```powershell
     powershell -ExecutionPolicy Bypass -File Setup-Windows.ps1
     ```
   - Choose any drive or folder for the app and a separate drive for your books and AI models — no administrator permissions required.
2. **Download optional local AI packs (in-app):**
   - Open **Models & storage** in the toolbar to download **Qwen3-TTS 1.7B**, **ACE-Step 1.5 Turbo / XL Turbo**, **Whisper `small.en`**, **Qwen3-VL 4B**, **Z-Image-Turbo 6B**, or **FLUX.2 [klein] 4B** directly to any drive with 10× parallel resumable downloads and SHA-256 verification (or link an existing ComfyUI portable folder strictly read-only).
   - *Windows SAPI voices, Ambient Synth music, Editorial Canvas video, and FFmpeg mastering work immediately out of the box with zero downloads.*
3. **Import a PDF & review the script:**
   - Drop any digital PDF into the window (or click **Open PDF** / **Continue editing**). Inspect **Skipped** passages, tweak **Speech settings**, or customize **Pronunciations**.
4. **Configure Music (`Ctrl+M`), YouTube Video (`Ctrl+Y`) & Export (`Ctrl+E`):**
   - Turn on auto-balanced local background music, 1080p synced-diagram YouTube videos, companion study links, and optional in-app YouTube channel sign-in (**Channel & Auto-Publish**).
5. **Render one chapter or queue the entire book:**
   - Click **Create audiobook + video** for a single chapter, or **Queue all** to process every remaining chapter one-by-one hands-free.
   - Power users can also automate runs from the command line:
     ```powershell
     AudiobookFromPDF.exe --book <book_key> --auto-queue all
     ```

---

## 🎬 One-Click 1080p YouTube Study Videos & AI Auto-Publisher

Turn any chapter into a publication-ready **1080p YouTube study video** (`Ctrl+Y`) complete with synced PDF diagrams, AI-narrated table cards, burned-in live captions, live stereo waveform, clickable chapter timestamps, and automatic Creative Commons attribution ([docs/14-YouTube-Publishing.md](docs/14-YouTube-Publishing.md)):

![YouTube video studio dialog showing Dark Study theme, local GPU artwork model selector, synced PDF diagrams, live captions, and companion study app settings.](docs/screens/youtube-video.png)

- **Smart Table Engine & 100% Page-Synced Visuals:** Automatically crops labeled figures, pure-vector drawings, multi-page tables (split into crisp widescreen 220 DPI cards with repeated column headers), and meaningful uncaptioned images. While a table is on screen, local **Qwen3-VL 4B** narrates a natural 2–4 sentence study overview instead of reading rows verbatim.
- **Vision-QA'd Local Artwork + 4-Candidate Thumbnail Lab:** Generates dark editorial artwork locally (`Z-Image-Turbo`, `FLUX.2 [klein] 4B`, or `Qwen-Image 2.1`) in zero-OOM isolated subprocesses, visually inspects every image with **Qwen3-VL 4B** (auto-retrying any text/artifact flaws), renders **4 distinct `1280×720` thumbnail layouts** (including a **Diagram Study Split** featuring a real textbook figure), and scores them at mobile-feed scale to pick the **★ AI Winner**.
- **Search-First YouTube SEO & Safe Publishing:** Automatically detects open-textbook publishers (`OpenStax`, `LibreTexts`, `MIT OpenCourseWare`, `CK-12`) to format clean `<Publisher> <Book> Chapter <N> Audiobook | <Topic>` titles (strictly ≤ 100 chars with graceful tightening), places high-intent student search queries first in tags, sanitizes forbidden `<`/`>` characters in descriptions, locks Creative Commons attribution against truncation, uploads via 8 MB resumable chunks, and inserts each chapter into the book's series playlist in **exact numeric chapter order**.

<details>
<summary><strong>See the In-App YouTube Publisher, Thumbnail Lab & Guided Setup Wizard</strong></summary>

<br>

![In-app YouTube AI Publisher showing SEO title options, 4 Vision-ranked 1280x720 thumbnails, chapter-ordered playlist settings, and 1-click upload.](docs/screens/youtube-publish.png)

![Guided step-by-step YouTube OAuth setup wizard designed for non-technical users.](docs/screens/youtube-wizard.png)

</details>

---

## 🛡️ 3-Layer Automated Spoken Narration QA & Self-Healing

Autoregressive neural TTS models occasionally suffer post-speech decoding loops ("water gargling"), dropped sentences, or word repetitions over multi-hour books. **AudiobookFromPDF** catches and heals these automatically before audio is mixed or uploaded:

```mermaid
flowchart LR
    A["Neural TTS Take"] --> B["Layer 1: Acoustic Guard (<2 ms)\nRunaway dur · Loops · Stalls · Clipping"]
    B -- "Glitch detected" --> C["Auto-Retry (Fresh Seed\n+ Sentence/Clause Split)"]
    C --> B
    B -- "PASS" --> D["Layer 2: Whisper GPU Audit\nTail gargles · Dropped/extra words"]
    D -- "Glitch detected" --> E["Auto-Heal Affected Takes\n& Re-Verify via Whisper"]
    E --> D
    D -- "PASS" --> F["Layer 3: 13-Point Video QA Gate\nBlocks YouTube upload on FAIL"]
```

- **Layer 1 — Per-Take Acoustic Guard & Self-Healing (`<2 ms/take`):** Enforces tight dynamic token budgets, validates every new and cached WAV for runaway duration, spectral gargle loops, tonal drones, internal dead-air stalls (`≥ 2.4s`), truncations, and clipping, and automatically retries failed takes with salted seeds or automatic sentence/clause splitting + seamless stitching.
- **Layer 2 — Full-Chapter Local Whisper GPU ASR Audit (`~22.5× RT`):** Automatically runs local Whisper `small.en` across every raw chapter take (SQLite-cached by WAV SHA-256 so re-renders are instant), filters Whisper 30-second zero-padding phantom hallucinations, flags audible post-speech tails (`≥ 2.5s`), dropped words, or repetition loops, and automatically re-records and re-verifies any failed takes before music mixing.
- **Layer 3 — Hard YouTube Upload Gate:** Writes `Narration-QA.txt` and `QA-Report.txt` (`13` automated checks covering A/V sync, loudness, thumbnail, synced diagrams, 100% visual coverage, Vision Artwork QA, slide pacing, table guard, chapters, **Spoken Narration QA**, CC attribution, and study companion link) and automatically blocks YouTube upload if any check reports `FAIL`.

---

## 🎵 Automatic Local Background Music & Broadcast Mastering

**Locally composed, zero cloud APIs, zero VRAM crashes.** Open **Background music** (`Ctrl+M`) to underscore any audiobook ([docs/13-Background-Music.md](docs/13-Background-Music.md)):

![Background music dialog showing ACE-Step 1.5 XL Turbo, Auto mood detection, automatic audio balancing, and live narrator preview controls.](docs/screens/background-music.png)

- **Auto Mood Detection:** Analyzes book prose offline to choose an unobtrusive instrumental mood (*Focus Study*, *Warm Documentary*, *Cinematic Wonder*, *Suspense Underscore*, *Calm Ambient*, or *Warm Lo-Fi Study*), with optional per-chapter variation.
- **ACE-Step 1.5 XL Turbo (GPU) + CPU & Custom Fallbacks:** Runs 48 kHz stereo diffusion inside an isolated subprocess with DynamicVRAM (`comfy-aimdo`), sequential CLIP → DiT → VAE unloading, and seamless equal-power crossfade looping. Automatically releases any warm Qwen3-TTS session first so VRAM never collides. Includes a zero-VRAM **Ambient Synth** (CPU) and **Custom Audio File** import.
- **Vocal-Preserving Auto-Balancing:** Independently measures voice and music loudness (EBU R128), carves a vocal clarity EQ pocket (`550 Hz` & `1.8 kHz`), applies **120 ms lookahead smooth sidechain ducking** (`110 ms` attack, `1100 ms` release), adds chapter intro/outro fades, and masters to **−19 LUFS / −2 dBTP** (or −16 LUFS) with **100% character-identical Whisper transcription clarity** vs. dry speech.

---

## 🗣️ Pronunciations, Glossaries & Script Control

The narrator learns from textbook glossaries without reading them aloud ([docs/12-Pronunciations.md](docs/12-Pronunciations.md)):

![Pronunciations dialog showing matches across chapters, highlighted context, and side-by-side preview playback.](docs/screens/pronunciations.png)

- **Voice-Aware Medical Glossary Engine (225 Terms):** Automatically applies only the pronunciation fixes each voice actually needs (e.g., Windows voices read *chyme* like *chime*, while Mira pronounces it naturally) plus 220+ glossary-derived phrase suggestions.
- **Scientific Units, Equations & Ions:** Cleanly expands `100 bpm`, `120 mmHg`, `1.5 to 2 m2` → `1.5 to 2 square meters`, `cm3`, `L/min`, `Ca2+`, and chapter-defined acronyms (`HR` → `heart rate`) without modifying your source PDF.
- **One-Fix-Across-Book & Recurring-Term Review:** Compare readings side-by-side, apply a correction to every chapter at once, or open **Audio report → Recurring terms** to review and resolve repeated Whisper differences together.

<details>
<summary><strong>See Speech Settings, Recurring Terms & Local Whisper Audio Report</strong></summary>

<br>

![Speech settings panel showing live spoken previews for HR and bpm.](docs/screens/speech.png)

![Recurring terms review grouping five matching pronunciation differences side by side.](docs/screens/recurring-terms.png)

![Local Whisper audio comparison report.](docs/screens/audio-report.png)

</details>

---

## 📦 Easy Windows Installer, Storage Manager & Interactive Tutorial

- **Lightweight Setup Wizard (`~107 MB`) & Portable ZIP:** Choose any drive or folder for the app and a separate drive for your library and AI models — ideal for multi-drive desktops or single-drive `C:` laptops with zero admin rights.
- **In-App 10× Parallel Model Downloader & Drive Migration:** Download local GPU packs with pause/resume and SHA-256 verification inside **Models & storage**, or move your library and models to another drive anytime with verified byte-size checks.
- **Compact Window & Built-In Animated Tutorial (`? Tutorial` / `Ctrl+H`):** Clean non-fullscreen layout verified down to `940×660` with zero button clipping, live chapter status badges (`✓ YT`, `✓ Video`, `✓ Audio`), and an 8-step 60 FPS animated onboarding guide + interactive spotlight tour (with instant 1-click **Skip** and **Don't show on startup**).

![Models & storage dialog showing user-chosen model install folder, free disk space, and downloadable local AI packs.](docs/screens/models-manager.png)

<details>
<summary><strong>See the 60 FPS Animated Onboarding Tutorial & Live Spotlight Tour</strong></summary>

<br>

![Animated 8-step interactive tutorial walkthrough.](docs/screens/tutorial-animated.png)

![Live interactive spotlight tour highlighting real studio controls.](docs/screens/tutorial-spotlight.png)

</details>

---

## ⚡ Measured Local GPU Performance

Tested locally on a single Windows PC (**NVIDIA RTX 5060 Ti 16 GB**, zero cloud APIs):

| Pipeline Stage | Local Engine | Measured Speed / Quality |
| --- | --- | --- |
| **Neural Narration** | Qwen3-TTS 1.7B (`Mira` / `Rowan`, CUDA graphs) | **2.62× real time** (`64.6s` audio in `24.7s`; warm preview retakes in **2.1s**) |
| **Spoken Narration QA** | OpenAI Whisper `small.en` (CUDA FP16, SQLite-cached) | **~22.5× real time** (`~2.5 min` for a 60-min chapter; `0s` on cached re-renders) |
| **Background Music** | ACE-Step 1.5 XL Turbo (isolated DynamicVRAM) | **48 kHz stereo** seamless loop · **100% speech clarity** verified (`−19.2 LUFS`) |
| **AI Chapter Artwork** | Z-Image-Turbo 6B / FLUX.2 [klein] 4B | **~4s/img** (Z-Image-Turbo) · **~1.5s/img** (FLUX.2 Klein) · Qwen3-VL Vision QA |
| **1080p Video Encode** | Bundled FFmpeg 9.0.2 (`stillimage` + 4 fps ASS / NVENC) | **~41–43× real time** (`98 min` 1080p MP4 + waveform + captions in **2m 23s**) |
| **Automated Test Suite** | `python -m unittest discover -s tests` | **79 automated unit & GUI tests passing** |

<details>
<summary><strong>Original 1,347-Page Layout Study & Interactive Browser Prototype</strong></summary>

| OpenStax Anatomy and Physiology 2e | Local result |
| --- | ---: |
| PDF pages and chapter count | 1,347 pages · 28 chapters |
| Matched end-section headings | 136 of 136 |
| Interactive link boxes filtered | 187 (including 8 across page breaks) |
| Glossary material filtered | ~55,900 word-like units |
| Drive-mode listening saved vs. verbatim PDF | **11 hr 25 min saved** |

An offline HTML design prototype is also preserved at [prototype/Listening-Studio.html](prototype/Listening-Studio.html) with embedded synthetic voice samples (`Mira` & `Rowan`, no human voice cloned).

![Original browser prototype showing reading modes and listening time estimate.](docs/screens/reading-plan.png)

![Prototype narrator comparison screen.](docs/screens/narrators.png)

</details>

---

## 📚 Engineering Documentation

| Topic | Documentation |
| --- | --- |
| **Desktop & Editor** | [Desktop guide](docs/11-Desktop.md) · [Studio overview](docs/01-Studio.md) · [PDF to script](docs/02-Script.md) · [Drive mode](docs/09-Textbook.md) |
| **Local AI & Media** | [Local models & benchmarks](docs/10-Local-AI.md) · [Voice research](docs/03-Voices.md) · [Background music & balancing](docs/13-Background-Music.md) · [YouTube auto-publishing](docs/14-YouTube-Publishing.md) |
| **Architecture & QA** | [Worker contracts & recovery](docs/04-Engineering.md) · [Storage & installation](docs/05-Storage.md) · [Sound & export](docs/06-Audio.md) · [Pronunciations](docs/12-Pronunciations.md) · [Acceptance tests](docs/08-Verification.md) |
| **Planning & Data** | [Roadmap](docs/07-Delivery.md) · [Drive profile JSON](planning/drive-profile.json) · [Measured results](planning/local-results.json) · [Backlog](planning/backlog.csv) |

---

## Contributing Safely

Use original fixtures and licensed synthetic samples. Keep private PDFs, reference voices, model weights, OAuth credentials/tokens, and personal library data strictly out of Git. Review third-party code, runtime, voice, and model weight licenses separately before redistributing builds.

## Source & Attribution

The live YouTube demo playlist and Chapter 13 audio example are non-commercial educational adaptations of OpenStax, [Anatomy and Physiology 2e](https://openstax.org/details/books/anatomy-and-physiology-2e), © 2026 Rice University. This independent project is unaffiliated with OpenStax.

- **Access for free at [openstax.org](https://openstax.org/details/books/anatomy-and-physiology-2e).**
- Textbook-derived demo content and chapter structure are shared under [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)](https://creativecommons.org/licenses/by-nc-sa/4.0/). The textbook PDF itself is excluded from this repository.

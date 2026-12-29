<div align="center">

# AudiobookFromPDF

**Listen to the lesson. Skip the links. Keep the recap.**

Windows desktop &nbsp; · &nbsp; Local speech &nbsp; · &nbsp; Local ACE-Step 1.5 music &nbsp; · &nbsp; Auto-balanced MP3, M4B & FLAC

[Run the desktop app](docs/11-Desktop.md) &nbsp; · &nbsp; [Listen to Chapter 13 example](examples/README.md) &nbsp; · &nbsp; [Background music & balancing](docs/13-Background-Music.md) &nbsp; · &nbsp; [YouTube auto-publishing](docs/14-YouTube-Publishing.md) &nbsp; · &nbsp; [Read the benchmarks](docs/10-Local-AI.md)

</div>

![Windows desktop alpha showing the script editor and chapter selection for an original demonstration PDF.](docs/screens/desktop.png)

## Listen to a real generated audiobook example

Hear **AudiobookFromPDF** in action on Chapter 13 (*Anatomy of the Nervous System*) of OpenStax *Anatomy and Physiology 2e*, generated 100% locally with **Mira (Qwen3-TTS 1.7B GPU)** and **ACE-Step 1.5 XL Turbo** (*Focus Study* auto-ducked background music, −19.2 LUFS):

- **Quick 2-minute sample (MP3 · 2.0 MB):** [examples/chapter13-nervous-system-sample.mp3](examples/chapter13-nervous-system-sample.mp3) *(open and click **View raw** to play in your browser)*
- **Full 1 hr 37 min Chapter 13 Audiobook (M4B with 6 chapter markers, 192 kbps MP3 & VTT/SRT transcripts):** [Download from GitHub Releases (`example-chapter13`)](https://github.com/RorriMaesu/AudiobookFromPDF/releases/tag/example-chapter13)
- Details, measured audio stats, and CC BY-NC-SA 4.0 OpenStax attribution: [examples/README.md](examples/README.md) *(Access for free at [openstax.org](https://openstax.org/details/books/anatomy-and-physiology-2e))*

---

On page 50 of our anatomy textbook, the glossary ends halfway down the page. The chapter recap begins right underneath it. Skip that whole page and you miss the recap. Read it all and your drive turns into a dictionary recital.

**Drive mode** uses bookmark positions and the printed headings to keep the lesson and recap together. You can inspect omissions, restore a passage, edit the spoken text or redo a take. In a real test, the app imported all 1,347 pages of OpenStax Anatomy and Physiology 2e and exported Chapter 19 as a 2 hr 26 min MP3 and M4B using Microsoft David.

## Make your first audiobook

1. **Install or run portable on Windows:** Run **`AudiobookFromPDF-Setup.exe`** (or extract **`AudiobookFromPDF-Portable-win-x64.zip`**) built by `packaging\Build-Windows.ps1`, or run `powershell -ExecutionPolicy Bypass -File Setup-Windows.ps1` from source. You choose where the app installs and where your books and AI models live — works on any drive including single-drive `C:` laptops with zero admin permissions.
2. **Choose your storage & optional AI models:** On first launch, the Welcome Storage Wizard shows every local drive with free space. Open **Models & storage** in the top bar anytime to download optional local GPU packs (**Whisper `small.en`**, **ACE-Step 1.5 Turbo / XL Turbo**, **Qwen3-TTS 1.7B**) directly into your chosen folder with pause/resume and SHA-256 verification, or link an existing ComfyUI portable folder read-only. Windows voices, Ambient Synth music, and FFmpeg mastering work immediately out of the box.
3. Drop a digital PDF into the window, or reopen any project from the **Continue editing** library. Select chapters and physical PDF pages.
4. Choose a narrator (Windows voices or local **Qwen3-TTS GPU**) and **Preview**. Inspect **Skipped** passages, edit text, or tune **Pronunciations**.
5. Open **Background music** (`Ctrl+M`) to enable automatic local music (**ACE-Step 1.5 XL Turbo** on GPU, **Ambient Synth** on CPU, or a custom local track) with automatic mood detection and vocal-preserving audio balancing.
6. Open **YouTube video** (`Ctrl+Y`) to turn on one-click 1080p YouTube study video generation (local **Qwen3-VL 4B** LLM Visual Director & grounded study bullets, synced real PDF diagrams, local **Z-Image-Turbo** / **FLUX.2 [klein] 4B** / **Qwen-Image 2.1** artwork or instant Editorial Canvas, automatic VLM Vision QA + self-healing image retry, live synced captions, live waveform, 1280×720 thumbnail, clickable chapter timestamps, optional study-app link, auto-detected Creative Commons attribution, and an automated `QA-Report.txt`).
7. Open **Export options** (`Ctrl+E`) to set author, narrator credit, cover art, lossless FLAC masters, WebVTT/SRT transcripts, or a copy destination.
8. Select **Create audiobook** (or **Create audiobook + video**) for a single chapter, or click **Queue all** to render every remaining chapter **one-by-one** (`Audio → 1080p Video + 12-pt QA → YouTube Publish + Playlist Sort`), automatically skipping already-completed chapters (`✓ Audio`, `✓ Video`, `✓ YT`), resuming mid-stage, and gracefully continuing local MP4 renders overnight if YouTube's daily upload quota is reached. Completed recordings, music beds, and generated artworks stay cached for instant re-exports, and the app prevents Windows from sleeping mid-export.

## One-click YouTube study videos (MP4 + Thumbnail + Synced PDF Diagrams)

Turn any chapter audiobook into a ready-to-upload **1080p YouTube study video** directly inside **AudiobookFromPDF** (`Ctrl+Y`):

![YouTube video studio dialog showing Dark Study theme, Qwen-Image 2.1 GPU artwork, synced PDF diagrams, live captions, and companion study app settings.](docs/screens/youtube-video.png)

- **Smart Table Engine & AI Conversational Table Narration (`Qwen3-VL 4B`):** Automatically detects bordered & multi-page PDF tables (e.g. Cranial Nerves spanning two pages), mutes robotic cell-by-cell recitals, crops crisp 220 DPI table cards with titles and column headers, and lets local **Qwen3-VL 4B** narrate a natural 2–4 sentence spoken overview (great for both YouTube viewers and eyes-free listeners) while displaying the table on screen.
- **100% Page-Synced Textbook Visuals (`Figure X.Y` · `Table X.Y` · Uncaptioned Photos):** Extracts raster diagrams, pure-vector figures, multi-page tables, and meaningful uncaptioned illustrations at 220 DPI. A 3-tier page-aware Visual Director matches sub-figures (`Figure 1.10a/b`, `Figure 1.19a–d`), staggers multi-figure callouts (`Figures 1.4 and 1.5`), auto-displays every page's textbook graphics while that page is read, and rotates grounded study-note cards on long prose stretches so zero dead zones occur.
- **Premium Listening Flow & Section Musical Breath:** Automatically repairs PDF line-break hyphens (`sub-divided` → `subdivided`), joins wrapped and cross-page bullets, adds natural pauses after bold glossary terms and ALL-CAPS callouts (`Everyday Connection`, `Homeostatic Imbalances`), optionally smooths parenthetical print pointers (`(see Figure 1.12)`) out of TTS while keeping exact visual sync, and introduces calm musical breathing room at major chapter section headings.
- **Fast local GPU artwork (`Z-Image-Turbo` · `FLUX.2 [klein] 4B` · `Qwen-Image 2.1`) + instant CPU fallback:** Select your preferred local image generator right inside **YouTube video** (`Ctrl+Y`) or download fast Apache-2.0 models (**Qwen3-VL 4B**, **Z-Image-Turbo 6B** at ~4s/image, **FLUX.2 [klein] 4B** at ~1.5s/image) directly into any drive/folder via **Models & storage → Download AI Models** using a 10× parallel resumable downloader. Runs strictly sequentially in isolated zero-OOM subprocesses with hash caching, or falls back instantaneously to painted editorial canvases on CPU-only PCs.
- **Automated 13-Point Vision + Technical QA (`QA-Report.txt`):** Visually inspects every generated artwork with **Qwen3-VL 4B** to catch garbled text, blur, or visual artifacts and automatically regenerates failed images (up to 2 self-healing passes) before encoding — then audits 100% textbook visual coverage, max slide dwell (anti-freeze guard), zero raw table-cell leaks, MP4 streams, A/V sync drift, EBU R128 loudness & true peak, thumbnail & PDF figure/table crop legibility, YouTube 10-second chapter rules, companion study link, and OpenStax / Creative Commons attribution.
- **In-App YouTube Channel Sign-In & AI Auto-Publisher ([14-YouTube-Publishing.md](docs/14-YouTube-Publishing.md)):** Sign in to your YouTube channel directly inside **YouTube video (`Ctrl+Y`) → Channel & Auto-Publish** (RFC 8252 PKCE OAuth + Windows DPAPI encrypted tokens). Local **Qwen3-VL 4B** writes 3 SEO title options, a structured description with locked CC attribution, tags, and playlist name, renders **4 distinct `1280×720` thumbnail candidates** (including a **Diagram Study Split** featuring a real extracted PDF diagram), visually ranks them at mobile-feed scale to pick the **★ AI Winner**, enforces the 9-point QA gate, and uploads the MP4 (8 MB resumable chunks), winning thumbnail, auto-playlist entry, and synced English `.srt` captions in one click (**Create + publish to YouTube**).
- **Ready to upload in one click:** Outputs `1080p MP4` (with live synced captions & stereo waveform), 4 AI-ranked `1280×720` thumbnails, `YouTube.txt`, `Publish-Package.json`, and `QA-Report.txt` — or publishes straight to YouTube with duplicate-safe tracking and 2-second metadata/thumbnail updates.

## Easy Windows installer, storage choice & in-app model manager

- **Lightweight Windows Setup Wizard (`AudiobookFromPDF-Setup.exe`, ~90 MB) & Portable ZIP:** No multi-gigabyte weights are bundled inside the installer. Choose any drive or folder for the app and a separate drive/folder for your audiobooks and AI models — no administrator rights required, with clean Windows Settings → Apps uninstallation that keeps your library untouched.
- **First-run Storage Wizard & verified Drive Migration:** Automatically highlights roomy drives while cleanly supporting single-drive `C:` laptops and read-only `Program Files` installs. Move your books library or downloaded AI models to another drive anytime inside **Models & storage → Storage and Diagnostics** with byte-size verification.
- **Built-in Animated Interactive Tutorial & Live Spotlight Tour (`? Tutorial` / `Ctrl+H`):** First-time users get an 8-step, 60 FPS animated visual guide (plus a live interactive spotlight tour over real studio buttons) showing every step from dropping a PDF to auto-publishing to YouTube — with instant 1-click **Skip (`Esc`)** and permanent **Don't show on startup** disable controls.
- **In-app AI Model Downloader:** Download optional local models straight into your chosen folder with high-speed 10× parallel chunked HTTP `Range` downloads, pause/resume, SHA-256 verification, and one-click removal (external linked ComfyUI folders remain strictly read-only).

![Models & storage dialog showing user-chosen model install folder, free disk space, and downloadable local AI packs.](docs/screens/models-manager.png)

## Automatic local background music & broadcast audio balancing

**Locally composed, zero cloud APIs, zero VRAM crashes.** Open **Background music** (`Ctrl+M`) to turn on automatic underscoring for any book.

![Background music dialog showing ACE-Step 1.5 XL Turbo, Auto mood detection, automatic audio balancing, and live narrator preview controls.](docs/screens/background-music.png)

- **Auto mood matching:** Analyzes book structure and prose offline to pick an unobtrusive instrumental mood (*Focus Study*, *Warm Documentary*, *Cinematic Wonder*, *Suspense Underscore*, *Calm Ambient*, or *Warm Lo-Fi Study*), with optional per-chapter variations.
- **ACE-Step 1.5 XL Turbo (Local GPU) + Zero-OOM isolation:** Runs 48 kHz stereo diffusion inside an isolated short-lived subprocess with pre-torch DynamicVRAM (`comfy-aimdo`), stage-by-stage CLIP → DiT → VAE unloading, `torch.inference_mode()` decoding, and equal-power seamless crossfade looping. Any resident Qwen3-TTS GPU worker is automatically released first so TTS and music generation never collide in VRAM. Includes a zero-VRAM **Ambient Synth (CPU)** engine and **Custom Audio File** import.
- **Broadcast-grade auto-balancing:** Measures voice and music loudness independently (ITU-R BS.1770 / EBU R128), carves a vocal clarity EQ pocket (`550 Hz` & `1.8 kHz`), applies **120 ms lookahead smooth sidechain ducking** (`110 ms` attack, `1100 ms` release — zero swallowed consonants, zero choppy pumping), adds graceful chapter intro/outro fades, and masters to **−19 LUFS / −2 dBTP** (or −16 LUFS podcast target) with zero clipping.
- **Verified speech clarity:** Across *Subtle* (+28.5 dB speech-to-music ratio), *Balanced* (+24.4 dB), and *Cinematic* (+20.7 dB), local Whisper `small.en` produced **100% character-identical** transcripts compared to dry narration. [Read the full model research, VRAM telemetry, and audio benchmarks](docs/13-Background-Music.md).

## Local narration on an RTX 5060 Ti

**64.6 seconds of audio in 24.7 seconds.** The standard Qwen worker needed 112.6 seconds for the same eight passages. With the same seeds, every WAV matched byte for byte across Mira and Rowan. The comparison measures new recordings after warm-up and excludes loading and book assembly.

Choose either Qwen voice. The studio checks GPU compatibility automatically and shows the rendering speed as it records. [See the measurements and repeat the test](docs/11-Desktop.md#gpu-acceleration).

**Try another take in about two seconds.** In a desktop test, a five-second retake went from 13.8 to 2.1 seconds with Qwen already loaded. Switching from Mira to Rowan also took 2.1 seconds. The first preview still loads the model. The studio frees it after two idle minutes, or you can choose **Release GPU** at any time between jobs. [See the preview comparison](docs/11-Desktop.md#faster-previews).

## What will the narrator say?

**The narrator can learn from a glossary without reading it aloud.** When the studio recognizes an anatomy glossary, it switches on a small set of corrections tested with the selected voice. In our listening tests the Windows voices read *chyme* like *chime*. Mira already got it right, so she keeps the original spelling.

![Pronunciations shows seven matches across three chapters, a highlighted example, and two listening buttons.](docs/screens/pronunciations.png)

**Fix a term once for the whole book.** Open **Pronunciations → Review automatic** to compare two readings of the same sentence. Choose **Keep original** to skip a correction. For other terms, try an editable suggestion or type your own and select **Apply to book**. Your choices carry into later chapters.

The guide grew from 18 to **225 terms**. On our OpenStax test book, the studio also built 220 phrase suggestions for Mira from the chapter glossaries. [See what runs automatically and how to undo it](docs/12-Pronunciations.md).

If a chapter defines HR as heart rate, the speech engine can read “100 bpm” as “100 beats per minute” and expand HR in the same sentence. The original PDF stays intact. **Speech settings** shows the wording, lets you edit several rules together and adjusts pauses between recordings.

![The speech settings panel shows how a short sentence with HR and bpm will sound.](docs/screens/speech.png)

**Check audio** can sample up to eight recordings or compare every recording in the export against its script. Stop and resume a long check without transcribing the same audio twice. Filter by possible number changes, missing words or other differences. Play the passage, mark it reviewed or jump to the script. Whisper sometimes mishears medical terms, so you decide which takes to replace.

## Review a recurring word once

Whisper heard *oracle* in five recordings of *auricle* in this two-chapter demo. **Audio report → Recurring terms** puts the recordings side by side with the script. Listen to examples, mark matching differences reviewed together, or try a pronunciation and come back to the same sample. [See which findings stay separate](docs/11-Desktop.md#review-recurring-terms).

![The studio highlights auricle in the script and oracle in the local transcript. Five recordings share that difference.](docs/screens/recurring-terms.png)

<details>
<summary><strong>See a local speech check on the demo PDF</strong></summary>

![A real Whisper comparison of six short recordings from the demonstration document.](docs/screens/audio-report.png)

</details>

## Explore the earlier interactive design

![The original browser prototype showing reading modes and a listening time estimate.](docs/screens/reading-plan.png)

1. Download [Listening-Studio.html](prototype/Listening-Studio.html) using GitHub's raw-file download, or extract it from the repository ZIP. Open the saved file in a current desktop browser.
2. Choose **Drive** to keep lesson prose and chapter reviews, **Study** to add definitions and questions, or **Recaps** for a shorter review session. Use the switches to customize any preset.
3. Choose **Chapters** and try **Heart & circulation**. Adjust the estimated speaking rate. The book length updates as you change the plan.
4. Open **Narrator**, try Mira and Rowan, then compare takes A and B. **Save plan** downloads your choices as JSON. It does not make an audiobook yet.

The preview runs offline. It includes original speech examples and chapter metadata. The PDF, private reference recordings and AI models are excluded.

## What we measured in the original layout study

| OpenStax Anatomy and Physiology 2e | Local result |
| --- | ---: |
| PDF pages and chapter count | 1,347 pages · 28 chapters |
| Matched end-section headings | 136 of 136 |
| Interactive link boxes | 187, including 8 across page breaks |
| Glossary material identified | About 55,900 word-like units |
| Drive estimate at 150 words per minute | 50 hr 34 min |
| Estimated listening saved against all chapter regions | **11 hr 25 min** |

The study included some captions that the desktop app now mutes in Drive mode. Desktop estimates use the current script at 150 words per minute. Actual durations vary with the voice, punctuation and pauses.

## Choose a narrator by ear

![The narrator screen playing the second synthetic voice with take controls and a waveform of the selected recording.](docs/screens/narrators.png)

In the HTML prototype, both narrators read the same original passage based on the subject of [heart anatomy](https://openstax.org/books/anatomy-and-physiology-2e/pages/19-1-heart-anatomy). The synthetic voices were designed and rendered locally with Qwen3-TTS. No human voice was cloned for these examples.

<details>
<summary><strong>See chapter selection</strong></summary>

![Chapter selection with measured page ranges and time estimates.](docs/screens/chapters.png)

</details>

## What’s next

- Test pronunciations, abbreviations and paragraph breaks over longer listening sessions.
- Handle scanned pages and books with missing bookmarks. Evaluate a small local classifier for ambiguous sections.
- Test recurring medical pronunciations and compare flagged passages across narrators.
- Add code signing and GitHub Releases automation (native Setup Wizard + optional Inno Setup 6 `packaging/AudiobookFromPDF.iss`) after final redistribution review of third-party licenses.

## Engineering notes

| Topic | Documentation |
| --- | --- |
| Product and editor | [Studio](docs/01-Studio.md) · [PDF to script](docs/02-Script.md) · [Desktop guide](docs/11-Desktop.md) |
| Local AI & audio | [Voice research](docs/03-Voices.md) · [Local models and rollout](docs/10-Local-AI.md) · [Background music & balancing](docs/13-Background-Music.md) · [YouTube auto-publishing](docs/14-YouTube-Publishing.md) |
| Architecture | [Worker contracts and recovery](docs/04-Engineering.md) · [Storage and installation](docs/05-Storage.md) |
| Production | [Sound and export](docs/06-Audio.md) · [Pronunciations](docs/12-Pronunciations.md) · [Acceptance tests](docs/08-Verification.md) |
| Textbooks | [Drive mode](docs/09-Textbook.md) · [Profile JSON](planning/drive-profile.json) · [Measured results](planning/local-results.json) |
| Roadmap | [Original roadmap](docs/07-Delivery.md) · [Prioritized textbook milestone](docs/10-Local-AI.md#revised-implementation-order) · [Issue backlog](planning/backlog.csv) |

The [desktop guide](docs/11-Desktop.md) describes the working PySide6 build. Earlier design documents describe the proposed long-term architecture.

## Contributing safely

Use original fixtures and licensed synthetic samples. Keep PDFs, reference voices, weights, credentials and personal project data out of Git. The approved prototype contains four embedded synthetic demo clips. Review the release file list before publishing. Current source license is undecided. Review code, runtime, voice and weight licenses separately.

## Source and attribution

The HTML prototype uses chapter names and structure from OpenStax, [Anatomy and Physiology 2e](https://openstax.org/details/books/anatomy-and-physiology-2e). The desktop screenshot uses an original example document. This independent project is unaffiliated with OpenStax.

Access for free at openstax.org. [Anatomy and Physiology 2e](https://openstax.org/books/anatomy-and-physiology-2e/pages/1-introduction), OpenStax, © 2026 Rice University. The adapted chapter map and textbook-derived portions are shared under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The adaptation groups sections for listening and adds word counts. The textbook PDF is excluded.

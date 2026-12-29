# Listening Studio for Windows

This first working build turns digital PDFs into audio. It opens in a Windows desktop window, runs extraction and speech in separate processes, and keeps the source PDF where it is. The first screenshot in the README shows a real import of an original demonstration document.

## Open the app

Run **`AudiobookFromPDF-Setup.exe`** to install to any drive or folder without administrator permissions, extract **`AudiobookFromPDF-Portable-win-x64.zip`** for a self-contained portable folder, or double-click **Start-Studio.cmd** from a source checkout. Drop a PDF onto the window, use **Open PDF** (`Ctrl+O`), or pick any recent project under **Continue editing** (**Library** returns to this screen anytime).

### First-run storage choice & in-app model downloads

On first launch without a pre-configured folder, the **Welcome Storage Wizard** lists every local drive with available free space so non-technical users can pick where books, exports, and downloaded AI models live (preferring a roomy non-system drive when present, while working cleanly on single-drive `C:` laptops and read-only `Program Files` installs).

Open **Models & storage** in the top bar anytime to:
- **Download AI Models:** Choose any models folder and download optional local GPU packs (**Qwen3-VL 4B** LLM Visual Director + Vision QA, **Z-Image-Turbo 6B** fast video art, **FLUX.2 [klein] 4B** ultra-fast 4-step video art, **Whisper `small.en`**, **ACE-Step 1.5 Turbo / XL Turbo**, **Qwen3-TTS 1.7B**) with 10× parallel HTTP `Range` pause/resume, SHA-256 verification, and safe managed removal (preserving shared encoders across packs). Windows voices, Ambient Synth music, Editorial Canvas video art, and FFmpeg mastering are built-in and ready immediately with zero downloads.
- **Local AI Status:** Inspect all detected engines and optionally link an existing ComfyUI portable folder read-only without duplicating multi-gigabyte weights.
- **Storage and Diagnostics:** Move your books library or AI models folder to another drive with byte-size verification, clean temporary/preview files, inspect privacy-redacted worker logs (`logs/studio.log`), or copy a one-click diagnostic summary.

### First setup from source on a new PC

Open PowerShell in the repository folder and run the turnkey setup script once:

```powershell
powershell -ExecutionPolicy Bypass -File .\Setup-Windows.ps1
# Optional: link an existing local ComfyUI portable folder for Qwen3-TTS, ACE-Step 1.5, and Whisper:
powershell -ExecutionPolicy Bypass -File .\Setup-Windows.ps1 -PortableAI "M:\ComfyUI"
```

### Build the Windows Setup Wizard (.exe) & Portable ZIP

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\Build-Windows.ps1
```

This keeps all build caches off `C:`, trims unused PySide6/transitive modules (~230 MB unpacked, ~90 MB compressed), verifies both `--check` and frozen `--worker` startup, and produces:
- `dist\AudiobookFromPDF\` — lean standalone desktop folder
- `dist\AudiobookFromPDF-Portable-win-x64.zip` — portable archive with `portable.flag`
- `dist\AudiobookFromPDF-Setup.exe` — native Windows WPF Setup Wizard (lets users pick install + library folders, creates Desktop/Start Menu shortcuts, and registers per-user Windows Apps uninstall)

An optional Inno Setup 6 script is also provided at [packaging/AudiobookFromPDF.iss](../packaging/AudiobookFromPDF.iss) for CI/GitHub Releases.

## Make a listening copy

1. Drop a PDF. The first pass reads all pages to establish context, including for selections that begin halfway through a glossary. Imported text and positions are retained privately. The original is unchanged.
2. Use **Drive** to keep lessons and author-written recaps. Use **Study** for more sections, or **Recaps** when summaries are available. **Customize sections** controls individual categories. Visible link addresses are screened in every mode.
3. Choose physical PDF pages. Page 1 is the first PDF page, regardless of the printed number. Check chapters to include them. Highlight a chapter to browse it, or press **Only this** to limit export to that chapter. The page range intersects the checked chapters.
4. Open **Skipped** to inspect omissions. **Original** shows extracted text. **Restore** and **Skip** override the current preset for a single passage. **Reset passage** clears that passage's edit, take choice and inclusion override.
5. Choose a voice and click **Preview**. **New take** makes a new recording of the selected passage. **Previous take** moves back one version. Windows speech is deterministic, so edit the text to change its delivery. Qwen uses a different seed for a new take. The selected version is used on the next export.
6. Select **Create audiobook**. **Stop** requests cancellation after the current operation. Reopen the same project and start again to reuse completed WAVs. A cached passage must match the voice, spoken text and take number. Each chapter gets a numbered MP3. The final M4B contains chapter markers. Use **Show files** to open the result folder.

For a single chapter from a structured textbook, open the M4B in a player that supports chapters. The studio uses spoken numbered headings and the chapter review as navigation points. Repeated section headings inside the review stay together. Multi-chapter exports keep one marker per chapter.

The studio waits for an explicit export click. A long GPU render can take longer than the book's listening time. Start with a few pages to check pronunciation. Page filtering cannot reconstruct the beginning of a sentence from a page you excluded.

## Adjust narration

**Speech settings** applies to one book. In a recognized textbook, the app enables measurement reading and chapter-specific expansions automatically. In other books, you can opt in. Only a supported abbreviation with a corresponding printed definition in the chapter is eligible for expansion. The app can interpret simple equations using those terms. It does not understand arbitrary math or resolve every ambiguous abbreviation.

**Pronunciations · Auto** means the studio recognized anatomy terms in the glossary and found corrections for this narrator. They apply to new previews and exports by default. Use **Review automatic → Keep original** for one exception or **Turn off for book** for the whole set. Your personal rules take priority.

For another recurring term, highlight it in the script and choose **Pronunciations**. Compare **Original** and **Correction** with the selected voice, then choose **Apply to book**. The [pronunciation guide](12-Pronunciations.md) explains how to find terms, check the chapter counts and undo a rule.

To manage several rules together, open **Speech settings → Add term**. Fill in both columns and check **Any case** to include other capitalizations where supported. Existing exact rules stay exact. The longest whole phrase wins. **What the narrator will say** shows the selected passage after text cleanup. The voice can still pronounce that text differently. When a sentence spans a page turn, preview can include adjoining words from the selected pages. Editing or redoing either half can change a shared recording.

**Natural** uses shorter gaps within paragraphs and longer gaps at headings. **Roomy** gives the listener more time. **Original** preserves the unadjusted gaps in each recording. Changing just this setting reuses recorded speech. The private index maps a joined recording to its source pages and retains precise sample offsets. The editor keeps earlier v4 passage IDs and corrects mixed-case figure references previously treated as captions.

## Check an export

With a local checker configured, choose **Check audio** after export. The checker uses the portable interpreter specified in the optional setup below. It needs OpenAI Whisper, PyTorch, NumPy, imageio-ffmpeg and an existing trusted `ComfyUI/models/whisper/small.en.pt` checkpoint. It starts separately from the speech model. If the GPU is unavailable or has under 3 GiB free, it uses the CPU.

**Quick check** samples up to eight recordings near the beginning and end, across the book and around selected measurements, equations and page turns. **Check every recording** covers every passage in the finished MP3 export, including every exported chapter. You can start a full check directly or from a quick report. The checker reads the chapter tracks, so it cannot verify the M4B container, chapter markers or music playback software.

During a full check the worker decodes one track at a time and transcribes each recording separately. Press **Stop** to pause. Choose the same check to continue. A private SQLite cache stores a transcript for each exact audio segment, model and device configuration. Rechecking still reads the MP3s to identify changed audio. Only a completed check replaces its report. The previous report stays available while a check is paused.

The **Audio report** puts possible quantity, meaning and omission issues ahead of ordinary wording differences. It treats “70 kg” and “70 kilograms” alike, while preserving a changed number, unit or sign. Search by term, page or chapter. Choose **Play sample** to hear the original, then **Mark reviewed** to clear a finding from the queue. Use **Reviewed → Reopen** to bring it back. Decisions stay with this export and reset on a fresh render.

Choose **Fix pronunciation** on a supported wording difference to open the term in context. **Show passage** returns to the editor and selects the first disputed phrase where possible. Whisper can miss words, invent words or transcribe a medical term phonetically. A match does not certify pronunciation, and a flag never triggers an automatic edit. Make a fresh export after editing. The previous report stays with its original audio.

New exports retain the exact spoken script inside their private plan. The checker can still reconstruct plans written by the previous version using that version's splitting rules. With sentence joining enabled, the narrator now favors pauses near commas and other clause boundaries when a sentence exceeds the recording limit. The original PDF and previous recordings remain intact.

### Review recurring terms

When two or more recordings have a wording difference for the same term, **Recurring terms** appears in the audio report. The list starts with the most frequent terms. Each recording counts once, even when the word occurs twice in the passage.

![Five samples in the demo have the same difference between auricle and oracle.](screens/recurring-terms.png)

1. Select a term and click **Play sample** to hear the exported MP3. **Prev** and **Next** step through its recordings. The header tells you which voice made the export and which voice you’ll hear when trying a correction.
2. If the reading sounds right, mark one recording reviewed or use the numbered button for the same script and transcript difference. A search limits the action to the matching recordings. A different transcription of the same word stays open. You can reopen one or several reviewed recordings from this view.
3. If the reading needs work, choose **Fix pronunciation**. Applying or canceling a change returns you to the same sample. Saving a pronunciation leaves the review decision up to you. Use **Create audiobook** to hear saved changes in a new export.
4. **Next to review** skips reviewed recordings and continues to the next term. Return to **Needs review** for remaining findings, including possible quantity or meaning changes, omissions, additions and unrelated differences in the same recording.

For a saved phonetic spelling, the report can show **Book spelling** when the export’s rules identify a single source term. Hover over that text to see the actual prompt sent to the voice. Your current pronunciation settings cannot rewrite a previous export’s report. Marking a finding reviewed changes only the local review list. It never edits the audio or declares a pronunciation correct.

In a complete check of the 734-recording Chapter 19 test export, 69 of 129 flagged recordings fell into 20 recurring terms. Fourteen recordings involved *chordae tendineae* alone. A fifteenth also had an unrelated spelling difference and stayed in individual review. These counts describe transcription differences, not confirmed narration errors.

## Optional Qwen setup

The optional worker uses a **trusted, already installed** ComfyUI portable Python environment. It imports the local Qwen node directly. It does not download models or change the installation. Use only code and voice references you trust and are entitled to use.

- Set the `portable` field in the private data folder's `qwen.json` to the absolute path of the portable root. For example, `{"portable":"M:/ComfyUI"}`.
- The existing installation must include `python_embeded/python.exe`, the `ComfyUI/custom_nodes/ComfyUI-Qwen-TTS/qwen_tts` package, and `ComfyUI/models/qwen-tts/Qwen3-TTS-12Hz-1.7B-Base` with its speech tokenizer. The interpreter needs compatible Torch, Transformers, SoundFile and imageio-ffmpeg packages.
- The development profiles read private synthetic anchors named `voices/Mira.wav` and `voices/Rowan.wav`. Each must say the exact original reference sentence in `studio/speaker.py`. Anchors and model weights are excluded from Git. A fresh checkout can still use installed Windows voices.
- Select an available GPU voice in the list. The worker checks for 8 GiB of free GPU memory before loading. Actual use varies with the script and environment.

## Faster previews

Choose **Preview** with Mira or Rowan. The first new recording loads Qwen. While **GPU ready** is visible, you can try another voice, change a pronunciation, record a new take or start an export using that same model. Each narrator has its own reference. Replaying an existing take with no model loaded uses the saved audio and leaves the GPU free.

![The studio after switching from Mira to Rowan, with the idle countdown and Release GPU control.](screens/preview-ready.png)

The two-minute countdown starts after a preview finishes rendering. **Release GPU** unloads the model without deleting any takes. Switching to Windows speech, importing a book, changing GPU settings, running a new audio check, finishing an export or closing the studio also releases it. Clear **Speech settings → Keep Qwen ready for 2 minutes after previews** to release it after every job for this book.

### Preview comparison on the RTX 5060 Ti

| Action in order | Separate worker per click | Shared worker |
| --- | ---: | ---: |
| First Mira preview | 14.38 s | 13.61 s |
| New take with Mira | 13.79 s | 2.12 s |
| Preview with Rowan | 13.79 s | 2.10 s |
| Switch back to Mira and preview another sentence | 14.37 s | 2.60 s |
| Replay a saved take | 0.23 s | 0.13 s |
| Export the six recordings, including two saved takes | 20.58 s | 9.44 s |

These are single-run desktop measurements from button click to the playback request or finished export. Playback was intercepted during the test. Both runs used CUDA graphs, the same sample PDF and fresh data folders. All five preview WAVs and the exported M4B matched byte for byte. [View the run data](../planning/preview-results.json). Longer passages still take proportionally more synthesis time.

In a separate test, total GPU memory in use was 1,172 MiB before loading, 6,275 MiB with Qwen ready and 1,161 MiB after the idle worker exited. The exit took about one second after the countdown. Replaying the saved take then took 0.31 seconds and left Qwen unloaded. If you share your GPU with another application, **Release GPU** makes roughly 5 GiB available again on this setup.

The studio sends one job at a time over a private pipe. The child loads Qwen only when a recording is missing. Switching between Mira and Rowan reuses the model and refreshes a voice prompt if its reference changes. Opening a different project or changing model configuration requires a new process. Closing the pipe also allows an idle child to exit if the parent goes away.

## GPU acceleration

Choose **Mira** or **Rowan**. With a Qwen voice installed, **Speech settings → Speed up Qwen narration on compatible GPUs** is on by default. Clear it to use the standard implementation for this book. The setting leaves your selected voice and existing takes intact. **New take** deliberately changes the seed, so use the benchmark below for a controlled comparison.

During recording, **Qwen · CUDA graphs** means acceleration is active. A speed of **2× real time** means two seconds of speech were generated per second of rendering. The calculation counts newly synthesized recordings, including their WAV writes. It excludes model startup, reused clips, added pauses and export encoding. An entirely cached render shows **Saved recordings** and skips loading the voice model.

![The Windows app rendering a demonstration chapter with Rowan at 2.53 times real time.](screens/gpu-progress.png)

### Measured on a 16 GB RTX 5060 Ti

| Voice | New audio | Standard | CUDA graphs | Identical WAVs |
| --- | ---: | ---: | ---: | ---: |
| Mira | 32.28 s | 53.82 s | 12.33 s | 4 of 4 |
| Rowan | 32.36 s | 58.74 s | 12.35 s | 4 of 4 |
| Combined | 64.63 s | 112.55 s | 24.69 s | 8 of 8 |

That run was **4.56× faster** for synthesis. Each worker loaded once and rendered an untimed warm-up first. Model setup took 9.4–9.9 seconds for standard Qwen and 10.3–11.4 seconds with acceleration. Peak PyTorch memory reserved during the measured clips was 5,652 MiB with acceleration, 148 MiB more than the largest standard run. These numbers exclude memory held by Windows, other programs and the driver. A short preview spends much of its time loading the model. Longer jobs spread that cost across recordings.

**Textbook export.** A separate run covered nine fresh recordings from “Resting Cardiac Output” on PDF pages 826–827 of the reference book, including an equation and a sentence spanning both pages. Mira generated 109.0 seconds of speech in 40.3 seconds, down from 185.2 seconds. Starting from an imported book, the time including model setup and both exports dropped from 196.5 to 52.1 seconds. All nine WAVs, the MP3 and the chaptered M4B were byte-identical across runs. Both formats decoded successfully. This test covers an excerpt. Full-book throughput will depend on the text, voice, hardware load and storage.

The worker replays the fixed-size audio code prediction loop and the projections on either side of each decoder layer's attention operation. Attention still uses the actual growing context. The model, BF16 precision, sampling parameters, voice prompt, passage boundaries and 24 kHz output stay the same. The [worker implementation](../studio/qwen_fast.py) changes only the model instance inside a single job.

The initial compatibility check covers the desktop RTX 5060 Ti, the tested Qwen implementation file, the 1.7B model layout, PyTorch 2.13.0+cu130 and Transformers 5.15.1. The worker also checks sampled tokens, random generator state and all 28 decoder layers against standard Qwen before enabling replay. Unsupported configurations and failed checks use the standard path. A recoverable replay failure restores normal inference and retries the passage with the same seed. If the GPU process itself fails, resume the export to reuse completed recordings.

### Repeat the comparison

Set up both synthetic voices as described above. Close other GPU jobs. From the project root run `python -B tools/benchmark_qwen.py`. The test starts fresh workers, writes to the private `benchmark` folder, compares SHA-256 hashes and exits with an error on a difference. It never uses the book's cached recordings. [Inspect the original prompts and seeds](../tools/benchmark_qwen.py) or [view the measured run](../planning/gpu-results.json). Matching these clips establishes parity on the tested inputs. It cannot guarantee every future sentence or pronunciation.

## Background music, export options & keyboard shortcuts

- **Background music (`Ctrl+M`):** Automatically detects book mood or lets you choose from six curated instrumental styles (*Focus Study*, *Warm Documentary*, *Cinematic Wonder*, *Suspense Underscore*, *Calm Ambient*, *Warm Lo-Fi Study*), optional per-chapter variation, **ACE-Step 1.5** GPU generation, **Ambient Synth** CPU fallback, or a custom local track. Preview the music alone or **Preview with narrator** to hear the live auto-balanced mix before exporting. See [13-Background-Music.md](13-Background-Music.md) for VRAM architecture and acoustic benchmarks.
- **YouTube study video (`Ctrl+Y`):** Automatically produces a 1080p study MP4 using a local **Qwen3-VL 4B** LLM Visual Director (tailored concept art prompts + 2–3 grounded `✦` study takeaway bullets per section), synced real PDF `Figure X.Y` diagrams, selectable local GPU artwork (**Z-Image-Turbo 6B**, **FLUX.2 [klein] 4B**, **Qwen-Image 2.1**) or instant Editorial Canvas, automatic **VLM Vision QA** with up to 2 self-healing image retries, live bottom-bar captions, live waveform, a 1280×720 `Thumbnail.png`, `YouTube.txt` (clickable chapter timestamps, companion study link, and auto-detected OpenStax/Creative Commons attribution), and a post-encode **`QA-Report.txt`** auditing streams, A/V sync, EBU R128 loudness, chapters, and attribution. Turn on **Automatically create a YouTube video after every audiobook export** for one-click **Create audiobook + video**, or click **Preview 2-min video** / **Create full YouTube video now** on any existing export.
- **Export options (`Ctrl+E`):** Set audiobook title, author, narrator credit, release year, embedded cover artwork (`.jpg`/`.png`) for M4B & MP3, audio bitrates, dry-narration loudness normalization, lossless **FLAC** chapter masters, sample-accurate **WebVTT + SRT** transcripts, and an optional copy destination folder.
- **Models & storage:** Click **Models & storage** in the header to choose where models install, download optional AI packs with pause/resume, link an existing ComfyUI portable folder read-only, move your library or models to another drive, clean temporary/preview files, or copy a privacy-redacted diagnostic report.
- **Keep-awake & crash safety:** Windows sleep is paused automatically while exports or model downloads run, worker `stderr` is logged to `logs/studio.log` with usernames redacted, and uncaught UI errors display a friendly dialog with details instead of closing silently.
- **Shortcuts (`F1`):** `Ctrl+O` open PDF, `Ctrl+S` save edit, `Ctrl+F` find in chapter, `Ctrl+M` background music, `Ctrl+Y` YouTube study video, `Ctrl+P` pronunciations, `Ctrl+E` export options, `Ctrl+Enter` create audiobook.

## Storage and privacy

The desktop app stores only a tiny bootstrap pointer (`%LOCALAPPDATA%\AudiobookFromPDF\config.json`, or `studio-config.json` beside the executable in portable mode) pointing to your chosen **Books & exports** (`data_dir`) and **AI models** (`models_dir`) folders. Source checkouts with `.local` continue using `.local` automatically, and `AUDIOBOOK_DATA` / `AUDIOBOOK_MODELS` environment variables override both. Strict path containment keeps all reads and writes inside your chosen folders. Model caches, logs, temporary work and intermediate recordings live inside your chosen data folder.

Each book has a content fingerprint. Its folder contains a versioned extraction snapshot and settings, a take cache and exports. An export includes the script settings and a page-to-recording index. Treat the entire data folder as private. An hour of cached mono PCM at 24 kHz uses about 173 MB before encoded exports. For a long textbook allow tens of gigabytes. Re-encoding an identical plan replaces its encoded files. Changed plans get separate folders. You can prune temporary/preview files or move your entire library or AI models folder to a larger drive anytime from **Models & storage → Storage and Diagnostics**.

## What has been exercised

The reference PDF produced a plan for 28 lesson tracks, 136 confirmed section headings and 187 interactive panels, eight spanning a page break. PDF pages 50 and 843 retained their recaps. Two addresses split across pages were matched without removing the same biological term in ordinary prose.

The revised Chapter 19 export included five passages previously mistaken for captions. It used 734 recordings, reusing 423 from the earlier Windows voice run. It joined 28 recordings across page boundaries. Both formats decoded end to end at about 2 hours 26 minutes. A separate two-chapter fixture checked the second marker and selective regeneration.

A separate Chapter 13 test with Microsoft David produced 459 recordings covering the lesson and review. Both formats decoded through the final sentence at about 1 hour 35 minutes. The M4B contained six navigation points. The test used project edits to read three tables in row order. Check table content in the script before recording other chapters. Automatic caption filtering alone cannot reconstruct table columns.

The full check on this Microsoft David export took about eight minutes with Whisper small.en on an RTX 5060 Ti. Rechecking the same audio reused all 734 transcripts in 4.7 seconds. The updated comparison flagged 129 recordings, including 122 wording differences. Two apparent omissions were audible in the recordings. Treat this count as a listening queue, not an error rate. A separate nine-recording Mira excerpt had no flags.

Across the 28 lesson tracks, the revised splitting rules preserved the sequence of 423,266 spoken words. Of 60 mid-sentence breaks caused by the recording limit, 48 now land on punctuation, up from six. All six such breaks in Chapter 19 now land on commas. Existing exports keep their previous phrasing until a new render.

From the repository root, run `python -B -m unittest discover -s tests -v` with the configured interpreter. Set `BOOK_PDF` to the private reference PDF path to include the edition-specific test. The default fixtures are original, temporary and generated locally. The GUI test intercepts speaker playback.

## Current limits

- This alpha uses Python, PySide6, PyMuPDF, Windows speech and FFmpeg. The WPF architecture and SQLite project model in the earlier plan remain future options. Review dependency and model licenses, including PyMuPDF's licensing choices, before distributing a build.
- The strongest cleanup depends on well-formed chapter bookmarks and matching headings. A PDF with no matching outline gets conservative text extraction. Multi-column layouts, reading order, figure references, tables, uncommon addresses and equations can still require corrections.
- There is no OCR or LLM classifier in this build. Textless pages are reported and omitted. A scan without selectable text is refused. Spot-checks do not establish full coverage or correct pronunciation. Always check important material against the source.
- Full-book narration and long Qwen sessions remain unverified. Playback length is estimated before conversion. Different encoders may add slight padding at chapter boundaries.

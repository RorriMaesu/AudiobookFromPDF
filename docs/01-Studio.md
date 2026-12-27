# 01 · The studio

An author discovers that the narrator mispronounced a name in chapter nine. Fixing it should take about as long as listening to that paragraph twice. Everything else in the design follows from that promise.

## Who comes first

| Person | Job | Success looks like |
| --- | --- | --- |
| Reader | Take pages 35–48 on a walk | Drop PDF, confirm the first and last lines, choose a voice, get a portable file |
| Author | Prepare a complete book | Approve a narrator once, keep names consistent, replace bad readings, export chapter markers and credits |
| Student | Listen to a dense handout | Keep headings, hear units correctly and jump back to the page behind a sentence |
| Contributor | Add a local engine safely | Implement a small protocol, run the common auditions and report hardware, terms and failures |

The first supported target is Windows 11 x64. Begin with English prose. Preserve Unicode, right-to-left metadata, language tags and original page geometry from day one. Expose additional narration languages only after their normalization, voice and verification paths pass tests.

## Two ways in

**Quick Listen.** Drop a PDF, enter a range or keep All pages, pick a saved voice and press Create draft. Expand a preview to check the opening and closing sentences, the chapter list and any excluded material. Reuse an existing offline voice. When the PDF is straightforward, no chapter-by-chapter prompts are necessary.

**Studio.** Start the same project, inspect the reading order, assign voices, tune the pronunciation library and approve a representative scene. Press Render remaining. Review problems in order of importance. Export an edition when the final timeline is ready. A quick project can open in Studio without re-importing or re-rendering.

**First use.** Choose storage before model setup. Show the exact locations for the application, models, job files, temporary data and exports. Detect compatible local folders on request. Offer a small preset voice download, a local voice pack or a CPU-only setup. Preview the download and expanded sizes. Offer an offline bundle import. Never download models because a user opened a PDF.

## What the window contains

| View | Main action | Information that stays visible |
| --- | --- | --- |
| Library | Open, duplicate as new edition or resume | Cover, book, last position, missing media, unfinished jobs, disk usage |
| Import | Choose pages and inspect selection | Physical page, printed label, first/last lines, word count, image-only pages, warnings |
| Script | Correct reading order and spoken text | Outline at left, script in the center, source page with highlighted box on the right |
| Voices | Audition the same paragraph across voices | Engine and revision, language, quality, rights, estimated size, preview vs production |
| Queue | Run, pause, stop after chapter or limit work | Current passage, completed audio time, retries, ETA range, remaining space and GPU status |
| Review | Resolve the next flagged passage | Reason, source, expected words, detected words, waveform, selected take and candidates |
| Publish locally | Choose what to create | Edition, included chapters, omissions, unresolved issues, filenames, projected sizes and destination |

Keep playback in a persistent lower strip. Selecting a phrase highlights its original PDF region. Clicking a chapter seeks there without changing any approval. Search returns matches in both source spelling and spoken replacements. The same controls work when the original PDF is temporarily unavailable, except page rendering.

## Example session

1. Import a book with an eight-page front section. Select printed pages 1–12. The confirmation shows physical pages 9–20, thumbnails and the text boundaries. A cropped running title is listed under excluded furniture.
2. The first heading appears in both the outline and the text. Keep one spoken title and one chapter marker. Move an endnote to the end of the chapter. Listen to the first two sentences across a page boundary.
3. Try the same short passage in two preset voices. Design a third original voice locally, save its reference and name it “Evening narrator.” Preview a dense paragraph as well as dialogue before applying it to the whole book.
4. The preview estimates hours, disk usage and a range of probable completion times. Choose overnight rendering with an exception list. Close the window to the tray only if enabled. Otherwise checkpoint and stop.
5. Return to three flagged passages. Accept one intentional repetition. Change a name once, inspect the five matches and approve only four. Regenerate those four. Leave a quoted passage with its original pronunciation.
6. Compare a pickup in context. Accept take B, then use Undo and verify take A is still available. Change a scene break from 700 to 950 milliseconds. That change requires zero narration calls.
7. Export a chaptered M4B and per-chapter MP3s. Reopen the M4B, jump to chapter two and confirm the chapter name and spoken opening line. Save the project for a future edition.

## Voice desk

- Show clearly labeled states for Installed, Available, Requires reference, Experimental, Unavailable and Restricted use. Never show a preview recorded with a different engine under a production voice.
- Offer a blind audition with randomized order, matched playback level and an identical excerpt. Let the listener favorite a voice or pick neither. Keep voice identity, delivery instructions and audio playback speed separate.
- A profile contains a stable ID, immutable version, language, engine revision, speaker ID or reference hash, verified transcript, supported controls, defaults, provenance and permitted use. A revised voice creates a new version. Books keep the selected version until intentionally upgraded.
- Voice priority runs from a passage override to a role assignment, a chapter default and then the book default. Show the effective voice next to the line. A missing role pauses that work. There is no invisible substitute halfway through a chapter.
- First release supports one narrator, deliberate chapter or passage overrides and a second role for quotes. Add cast lists, multi-paragraph dialogue and speaker suggestions later. A line containing dialogue, a speech tag and narration needs separately editable spans. Never infer speaker identity solely from quotation marks.
- Offer engine-supported controls only. If a voice cannot whisper or follow style instructions, explain the limit. Provide different-take seeds for stochastic engines. For deterministic engines offer timing, script or voice edits when another seed would do nothing.
- Human recordings are optional and private. Require explicit permission and intended uses for voice references. Keep recording, cleaned reference and transcript independently removable. Exporting an audiobook does not export the voice profile.

## Retake interaction

Select a word, sentence, paragraph, page, chapter or search result set. Highlight exactly what the engine would re-read before submitting. A single word normally expands to its sentence. When that sentence is inside a recorded paragraph, offer the smallest acoustically safe span or a parallel re-recording of the group. Never splice mid-phoneme just to satisfy a selection.

**Try another take** creates a candidate with the same spoken text and voice. **Fix pronunciation** opens a private reading override. **Change delivery** exposes only supported performance controls. **Replace selection** previews the changed script. A pinned take cannot be replaced by a batch job.

Loop approximately three seconds on each side of the change. Keep the neighbors fixed while switching A and B. Match listening gain without altering either file. Show duration difference, flags, and downstream timing changes. **Keep B** changes one selection. **Undo** restores the previous mapping. Retain discarded candidates until the user reviews the cleanup list.

## Automation policy

| Condition | Quick Listen or unattended draft | Studio final |
| --- | --- | --- |
| Confident prose, installed voice | Render without prompts | Same, then apply review policy |
| Possible running header or footnote | Keep uncertain words and flag | Require decision for material exclusions |
| Page unreadable after OCR | Continue other pages, mark draft incomplete | Block until corrected or explicitly excluded |
| Suspect audio | Try the bounded recovery policy and queue alternatives | Resolve material differences before export |
| GPU busy, space low or drive missing | Checkpoint and wait | Same, with a precise recovery action |
| Missing rights evidence for distribution | Keep project local and flag the issue | Withhold a distribution-ready designation |

No automatic upload, network narration, source rewriting, sleep-setting change, PC shutdown or cleanup of an external model folder. Optional keep-awake lasts only during a running job. A notification should say “Chapter 8 finished. Two passages need review.” Hide book titles and text on the lock screen by default.

## Accessibility and feedback

Use standard Windows controls, descriptive automation names, high contrast, visible focus, scalable fonts and reduced motion. Keep status text alongside color. Support text-only review. At 200% display scaling collapse the PDF pane into a tab and keep the selected passage in view.

Space toggles playback outside editors. F6 cycles panes. Ctrl+F finds text. Alt+Left and Alt+Right move between flagged items. Ctrl+Enter generates a candidate with a scope preview. A and B switch takes only in review focus. Ctrl+Z undoes selection or script edits in the focused editor. Test with Narrator and keyboard alone.

## Boundaries for version one

Include local synthesis, chapter organization, one-page and multi-range import, resumable jobs, corrected pronunciations, alternate takes, basic scan support and verified local export. Delay automatic cast inference, exact word-level repair, EPUB or DOCX import, model training, cloud sync, music, sound design, storefront upload and mobile apps. Those additions should never become prerequisites for converting a PDF.

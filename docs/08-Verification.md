# 08 · Test plan

**Current evidence** comes from the short Qwen and Whisper experiment in [the voice research](03-Voices.md). The checks below specify future acceptance criteria. None is marked passed on the strength of a design document.

## Build a small legal fixture library

Generate all CI documents from original text using reproducible layouts. Check in their generator, expected reading order, chapter markers, excluded ranges, approved spoken forms and expected mappings. Render scans from those pages at several DPIs and rotations. Use only synthetic voices and invented metadata. Keep personal book acceptance runs outside the public repository.

| Fixture | Deliberate obstacle | Required evidence |
| --- | --- | --- |
| A · Small novel | Two chapters, chapter two midway down a page, split sentence and one repeated line | Exact text order, two markers, repeated line retained |
| B · Front matter | Roman labels, duplicate Arabic numbers, blank pages, changing running titles | Correct disambiguation, no implicit front matter loss |
| C · Academic | Two columns, wide heading, sidebars, table, diagram, unit, symbol and notes | Human-approved reading order, no invented description, correct values |
| D · Hybrid | Native layer, image-only page, faulty hidden OCR and 90-degree scan | OCR only where needed, one copy of each source region |
| E · Dialogue | Nested quotes, interrupted speech, multiple paragraphs per speaker | No unapproved speaker inference and clear voice precedence |
| F · Difficult words | Names, homographs, periods, currency, decimals, dates, Roman numerals | Correct scope, reversible pronunciation and no premature sentence split |
| G · Failure cases | Password, malformed object, huge image, unreadable font and truncated file | Bounded resource use, explanation or supported recovery |
| H · Long book | 90,000 original or programmatically varied words, repeated periodic check lines | Overnight recovery and first-to-last consistency checks |

## Acceptance matrix

| ID | Action | Pass criterion |
| --- | --- | --- |
| SEL-01 | Choose page 7, then 7–9 and 8–10 | One page first. Final combined set 7–10 with no duplicates |
| SEL-02 | Select printed i–iii and 1–2 with repeated labels | Explicit visual disambiguation before rendering |
| SEL-03 | Select nonadjacent pages and a cut sentence | No unselected words, no accidental join over the gap |
| DOC-01 | Compare the paragraph and column order with hand-authored ground truth | Every gold span in order or visibly unresolved. Zero silent duplications or omissions |
| DOC-02 | Reorder a block, undo, then reopen | Same geometry, text and intended order survive restart |
| DOC-03 | Run hybrid and low-confidence OCR fixtures | No duplicate hidden layer. Uncertain numbers visible before approval |
| DOC-04 | Change a linked PDF after initial import | Fingerprint mismatch creates a review path, never a silent substitution |
| TXT-01 | Change one word, then one global pronunciation rule | Only groups with changed effective input become stale. Locks survive |
| TXT-02 | Edit a pause, cover and chapter display title | Zero synthesis calls unless spoken words are changed |
| VOX-01 | Select two narrators and a chapter override | Preview matches final profile and saved settings after restart |
| VOX-02 | Remove a voice pack and open an old book | Existing audio plays. Affected work waits with exact missing dependency |
| VOX-03 | Select a word inside a longer group | App shows expanded re-recording scope before dispatch |
| JOB-01 | Request three retakes and accept the second | Original preserved, one active take, undo works across reopen |
| JOB-02 | Change text or accept another take during an active job | Late completion cannot override current text or user selection |
| JOB-03 | Force worker termination during synthesis, after file promotion and before DB commit | Lease reconciliation, no double acceptance and no lost prior take |
| JOB-04 | Fill destination, remove scratch drive and remount a different drive under the same letter | Checkpoint and wait. No writes to substitute volumes |
| JOB-05 | Simulate GPU failure, missing model, repeated incorrect ASR and timeout | Retry caps hold, engine never changes silently, unaffected chapters continue where safe |
| JOB-06 | Pause, reboot and resume a long render | Valid completed assets are reused. Counts and checkpoints agree |
| QA-01 | Seed omission, doubled sentence, silence, wrong unit and negation | Fixture-specific alerts reach correct line. ASR misses are logged and block strict qualification |
| QA-02 | Mark a repeated refrain intentional and regenerate another passage | Suppression tied to that refrain and revision only |
| AUD-01 | Accept a take exactly 34,532 samples longer at 24 kHz | Later starts shift by that amount absent trim changes. Other raw asset hashes identical |
| AUD-02 | Export M4B, MP3 and FLAC, then decode completely | Correct titles, order, artwork where supported, no decode errors or missing chapters |
| AUD-03 | Seek near every chapter boundary and end of file | Starts within specified tolerance in reference decoder. Playback confirmed in two selected players |
| AUD-04 | Cancel a replacement export and simulate a full disk | Old edition remains valid. Partial output never appears complete |
| SAFE-01 | Import hostile filenames, embedded actions, markup and unsafe archive entries | Nothing executes, escapes roots, changes controls or opens remote resources |
| SAFE-02 | Run first use through uninstall under a clean Windows account | Redacted write audit shows no app payload on the system volume |
| SAFE-03 | After pack installation deny external network access | Import, OCR, TTS, QA, retake and export succeed without network requests |
| SAFE-04 | Generate diagnostics and a portable project with defaults | Diagnostics exclude credentials, book text and machine identifiers. Archives omit unrequested voice references |
| UX-01 | Use only keyboard and Windows Narrator at 200% scaling | Operable selection, audition, generation, review, undo and export |
| REC-01 | Restore a backup to a new root on a fresh account | All selected takes, chapter structure, ledger and edit history resolve by digest |
| COM-01 | Disconnect a ComfyUI WebSocket while another application is queued | Reconcile owned job, no duplicate submission, no global interrupt or history purge |

## Measurement protocol

Capture device and driver, OS build, model and tokenizer revisions, adapter lockfile hash, seed policy, precision, sample lengths, cold import, load time, warm synthesis time, peak allocated and reserved memory, total observed device use, process RAM, peak disk growth and audit result. Include extra generated seconds from retries, failed segments, manually corrected words, review minutes, choice of player and final marker error.

For comparable speed, measure at least five minutes of representative speech after warmup. Report the ratio of total generation seconds to total generated speech seconds plus end-to-end elapsed time separately. Distinguish cold startup and time lost waiting on resources. Include median and p95 per-passage latency with sample count. Never compare a vendor's server benchmark directly to a desktop measurement.

### Recommended go/no-go gates

- **Alpha:** a novel fixture produces two verified chapters, one voice, an undoable pickup, zero neighboring re-synthesis and a recovery from forced worker exit. A portable environment passes the first storage trace.
- **Beta:** two genuinely distinct selectable voices, accurate range preview, OCR with a correction path, controlled retries, a restored backup, full offline operation, thirty minutes of directed listening and no unresolved high-severity data-loss bugs.
- **Public candidate:** a complete 6–10 hour book with reboot recovery, zero unaccounted spans, zero missing or stale selected recordings, verified marker count, two-player playback, trace-clean packaging and documented rights review. Preserve measured performance and known limitations with the release.
- **Quality targets:** at least 4/5 naturalness and identity continuity on the listening panel, no confirmed dropped or invented lines in the approved edition, no audible hard joins in the sign-off sample and under ten minutes of repair work per finished hour for clean English prose. Report actual results even when targets are missed.

The final manual check is simple. Listen to the opening and ending of every chapter, all flagged passages, five repaired joins and random samples near the beginning, middle and end. Confirm every planned omission. For a commercial release, schedule a complete human listen-through before publication.

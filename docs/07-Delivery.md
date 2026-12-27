# 07 · Implementation plan

Start with a working correction loop. The first milestone ends when someone can hear an error, repair just that passage, close the app, reopen it and seek through both chapters in a real player.

## Sequence and effort

| Phase | Issues | Exit condition | Rough engineering days |
| --- | --- | --- | ---: |
| Foundation | AB-00 to AB-04 | Safe storage, fake engine, real Qwen smoke test, recoverable selections | 10–18 |
| First working Windows build | AB-05 to AB-09 | Digital PDF → two chapters → corrected take → verified M4B | 14–25 |
| Voice and document tools | AB-10 to AB-15 | Presets, scanned pages, outline editing and scoped pronunciation | 21–37 |
| Finishing and automation | AB-16 to AB-18 | Review queue, lossless and MP3 export, unattended completion | 11–19 |
| Release candidate | AB-19 to AB-21 | Clean installation, long-book evidence, privacy and release review | 11–20 |
| Optional extensions | AB-22 to AB-24 | ComfyUI, richer cast tools, revised manuscripts | Estimate separately |

These are planning ranges for one experienced full-time Windows and ML developer. The first usable build is roughly 24–43 engineering days. The wider release candidate totals 67–119 engineering days including the first build, before contingency. Reserve additional time for unavailable wheels, hard PDF layouts, license review, player-specific issues and user listening. Measure again after the first two chapters. No hardware purchase or cloud inference is required by the proposed core.

## First implementation session

1. Set up the private build environment on an approved volume. Add source control exclusions before creating media or models. Keep the sample inputs invented and tiny.
2. Create a .NET solution containing core, host, desktop and tests. Implement the storage resolver, approved-path check, a fake narrator and the first DB migration. Drive first tests with two chapters and ten short groups.
3. Make one command render a synthetic test group, commit it, kill the worker after staging a second group, restart and show why each group was reused or requeued. Use a fake clock for lease tests.
4. Connect the isolated Qwen adapter using the two already-proven model types. Run the sample anchor once, unload VoiceDesign and keep Base warm. Verify a ten-passage batch before adding more engines.
5. Add the actual PDF range picker, editable script and take switch. Add a two-chapter M4B immediately. Demonstrate the repair flow before starting OCR or automatic character assignment.

## Issue queue

Each row is a proposed standalone GitHub issue. See [backlog.csv](../planning/backlog.csv) for editable planning data. Dependencies refer to completed acceptance evidence. Priority 0 builds the first working path, priority 1 prepares public use and priority 2 extends it.

| ID | Work | Needs | Done when | Days |
| --- | --- | --- | --- | ---: |
| AB-00 · P0 | Choose project conventions | — | Record scope, version policy, proposed license decision and approved data roots. | 1–2 |
| AB-01 · P0 | Create portable shell and storage guard | AB-00 | Run from a non-system folder without admin. Refuse an invalid scratch volume before heavy initialization. | 2–4 |
| AB-02 · P0 | Probe adapters and record baseline | AB-01 | Verify one direct Qwen render with an approved anchor and measure local setup, peak usage and speech time. | 2–4 |
| AB-03 · P0 | Build a fake engine and host protocol | AB-01 | Exercise framed messages, cancellation, corrupt output, heartbeat timeout and worker restart. | 2–3 |
| AB-04 · P0 | Persist projects, takes and selections | AB-03 | Close, reopen, switch active audio, undo, recover an interrupted file commit and restore a snapshot. | 3–5 |
| AB-05 · P0 | Import digital PDF ranges | AB-01 | Resolve physical pages, extract positioned text, preview boundaries and retain source provenance. | 3–5 |
| AB-06 · P0 | Create the first two-chapter editor | AB-04 AB-05 | Show source, spoken script and chapter split. Render selected groups through a fake engine. | 3–5 |
| AB-07 · P0 | Integrate Qwen worker and durable queue | AB-02 AB-06 | Run ten groups from a fixed reference, pause and resume. Prevent a stale job from changing the current take. | 3–6 |
| AB-08 · P0 | Audition and accept one repair | AB-07 | Select a passage, compare A/B in context, restore A, preserve all unrelated hashes. | 2–4 |
| AB-09 · P0 | Create and reopen an M4B | AB-08 | Encode two chapters, seek around the edit and verify exact changed offsets against the manifest. | 3–5 |
| AB-10 · P1 | Compare preset and GPU narrators | AB-02 AB-03 | Test Phonon, ZONOS, Kokoro, VoxCPM2 and Ming as resources permit. Record results and support status. | 4–7 |
| AB-11 · P1 | Make a voice manager and audition desk | AB-08 AB-10 | Install or relink an approved pack, preview two voices and save a versioned profile with usage evidence. | 3–6 |
| AB-12 · P1 | Add labels, bookmarks and outline editing | AB-06 | Check overlapping ranges, intermittent front matter, nested headings and a chapter starting inside a page. | 3–5 |
| AB-13 · P1 | Recover reading order and block types | AB-12 | Verify column fixtures, running headers, notes, page-spanning sentences and reversible omissions. | 4–7 |
| AB-14 · P1 | Route scans to local OCR | AB-13 | Handle rotated, hybrid and damaged pages without duplicate narration. Expose uncertain words. | 4–7 |
| AB-15 · P1 | Build the pronunciation desk | AB-08 AB-13 | Preview one occurrence and global changes. Recompute only affected render keys. | 3–5 |
| AB-16 · P1 | Implement review findings and retry budgets | AB-07 AB-15 | Detect missing words, numbers and clipped audio. Limit repairs. Leave uncertain decisions in review. | 4–7 |
| AB-17 · P1 | Finish timeline and export formats | AB-09 AB-16 | Validate M4B, chapter MP3s, lossless masters and a transcript. Staged exports survive cancellation. | 4–7 |
| AB-18 · P1 | Finish Quick Listen and unattended mode | AB-11 AB-14 AB-16 AB-17 | Complete a book or produce a specific exception list without a modal dialog blocking the overnight run. | 3–5 |
| AB-19 · P1 | Package portable install and offline packs | AB-11 AB-18 | Test clean-machine install, verify pack hashes, audit write destinations and restore an older working version. | 4–7 |
| AB-20 · P1 | Run accessibility, long-book and crash tests | AB-19 | Record all release gates, two player results, listening defects, failed attempts, disk trace and restore drill. | 5–9 |
| AB-21 · P1 | Prepare a public release candidate | AB-20 | Document actual supported configurations, notices, source and binary provenance, known limitations and rollback. | 2–4 |
| AB-22 · P2 | Add optional local ComfyUI bridge | AB-09 AB-11 | Verify prompt ownership, offline policy, history lookup, disconnection recovery and safe cancellation. | 4–8 |
| AB-23 · P2 | Extend role editing and language support | AB-15 AB-20 | Approve speaker spans and validate one additional language including normalization and verification. | 6–12 |
| AB-24 · P2 | Import a revised manuscript | AB-20 | Preserve stable selections through a moved chapter and review ambiguous text matches. | 4–8 |

## Decisions to preserve

| Choice | Benefit | Revisit when |
| --- | --- | --- |
| Direct worker first | Control versions, paths, retries and privacy | A ComfyUI graph outperforms it or unlocks an otherwise unavailable engine |
| CPU pack independent of GPU pack | Smaller first download, broad hardware reach | Actual Windows tests show unsuitable speed or pronunciation |
| Stable script and take IDs | Cheap corrections and project recovery | A tested migration improves editability without invalidating saved books |
| Human-controlled publishing | Prevent accidental uploads or inappropriate rights claims | A specific distributor officially supports an integration and the owner requests it |
| English first | A finite set of pronunciation, layout and ASR tests | Another language passes the same end-to-end gates |

## GitHub publication checklist

**Suggested repository** is `AudiobookFromPDF`. Use a private staging branch or local checkout until the owner chooses visibility. A planning release contains no executable. Reserve the first alpha tag for a build that actually completes the two-chapter test.

- Start with the README, docs, issue CSV, test passages and a protective ignore file. Review the proposed Apache-2.0 source license, contribution model and dependency terms with the owner before adding a license file. Maintain third-party notices, model terms and a software bill of materials per release.
- Use short-lived branches and small changes. Every bug report should request steps, engine ID, GPU, Windows version, app version and a redacted trace. Ask for a synthetic reproduction. Never request a whole private book or voice reference in a public issue.
- Run Windows CPU pull-request checks with synthetic fixtures and a fake engine. Include schema, selection, Unicode, stale-job, build, formatting, time-map, package inventory and accidental-media checks. Pin actions and dependency inputs. Keep credentials out of PR workflows.
- Use a trusted, separately triggered Windows GPU test on reviewed code. Never run arbitrary public pull requests on a personal workstation with access to private files. Store redacted metrics only. Record the exact model, adapter, GPU, driver and runtime versions.
- Ship a portable x64 folder archive with release notes, checksums, supported model catalog, offline instructions and known limitations. Sign when an appropriate signing identity is available. Clearly label unsigned builds. Review transitive licenses, PDFium third-party notices, speech runtimes, phonemizers, FFmpeg configuration and voice assets. Avoid automatic weight redistribution.
- Before each push review the staged file list and content. Deny PDF, audio, model, reference, token, environment, local path, database, log, private project and personal metadata leaks even if ignored accidentally. Use a source allowlist for release packaging.
- Before upgrades snapshot databases and pin existing worker versions. Install a new app side by side, run a synthetic test, then offer project migration on a copy. Roll back the binary together with its compatible DB snapshot. Never use an older build to write an unsupported schema.

## Failure modes worth budgeting for

| Risk | Early signal | Action |
| --- | --- | --- |
| One narrator slowly changes accent | End-of-chapter comparison sounds different | Fix the reference and model, shorten context, compare alternative engine |
| Short groups sound choppy | Good individual clips, tiring continuous reading | Test larger coherent groups and actual boundary gaps |
| Warm inference is too slow | Sample projects extend past the night | Compare optimized Qwen, CPU presets and compact challengers before UI polish |
| Runtime installs write to the wrong drive | Trace shows hidden extraction or cache | Replace self-extractors, redirect before startup and retest clean |
| Poor PDF silently loses content | Ledger has gaps, wrong columns or duplicate headings | Require a reading-order preview and explicit resolution |
| An engine cannot be packaged lawfully or reliably | Incompatible runtime, voice or downstream terms | Keep adapter optional, supply a verified alternative and disclose limits |
| Changing upstream code breaks existing projects | Same saved settings sound different after update | Pin the full voice pack, preserve prior audio and make upgrades explicit |

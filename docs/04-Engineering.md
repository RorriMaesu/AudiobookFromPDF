# 04 · Engineering design

Keep the project open and the last approved take playable even if a GPU worker crashes, a model disappears or a ComfyUI update changes a node. The Windows host owns the book. Workers receive one bounded job and return artifacts.

## Components and responsibilities

| Component | Proposed implementation | Why separate it |
| --- | --- | --- |
| Desktop | C# on [.NET 10 LTS](https://dotnet.microsoft.com/en-us/platform/support/policy/dotnet-core), WPF, MVVM, native accessibility and virtualized lists | Fast startup without importing ML frameworks. Use self-contained x64 folder publishing. |
| Project core | C# domain library, typed IDs, versioned events and a headless integration harness | Same editing, queue and export behavior in tests and the GUI |
| Data store | Microsoft.Data.Sqlite, per-project DB, one serialized writer and immutable audio files | Fast recovery without storing gigabytes of sound in database rows |
| Document worker | Isolated .NET child with PdfPig, pinned PDFium build and optional Tesseract process | Bounds malformed-document risk, memory and native crashes |
| Speech worker | Separate, locked Python runtime per compatible engine group, or standalone native adapter | Avoid changing a user's ComfyUI Python, system Python or other AI installations |
| Optional Comfy bridge | Loopback HTTP plus WebSocket using a versioned, allowlisted workflow | Share installed models when explicitly requested without making the server mandatory |
| Verification | Separate CPU or sequential GPU ASR and audio analysis worker | Avoid GPU contention, schedule after a chapter or batch |
| Playback and export | Local Windows audio playback, deterministic sample timeline, FFmpeg and ffprobe subprocesses | Keep preview and export tied to the same accepted plan |

WPF is deliberate for a Windows-only editor with keyboard navigation and large book lists. Avoid a browser runtime or a second web service as a prerequisite. Keep the core UI-independent for future ports. A native DLL is still untrusted when handling a third-party PDF. An ordinary child process offers crash isolation. Use OS restrictions where possible for stronger containment.

## Recommended repository boundaries

| Future path | Responsibility |
| --- | --- |
| `src/Desktop` | Views, commands, audio device selection and accessible progress |
| `src/BookCore` | Script revisions, voice resolution, coverage rules and edit history |
| `src/Storage` | SQLite migrations, file store, space checks and backups |
| `src/Orchestrator` | Worker supervision, scheduler, retry policy and resource management |
| `src/DocumentHost` | PDF import, page rendering, geometry and OCR routing |
| `src/Audio` | Playback, measurements, timeline and export validation |
| `workers/qwen`, `workers/phonon`, `workers/asr` | Isolated adapters, dependency locks and smoke tests |
| `contracts`, `catalog` | Versioned request schemas, supported packs, checksums, terms and capabilities |
| `tests`, `fixtures`, `packaging` | Synthetic documents, fake speech engine, Windows tests and release assembly |

These paths describe implementation work. The planning archive contains the documents and starter materials only.

## Data model and invariants

Use stable random IDs. Order is a separate column. A heading renamed in chapter three must never alter the identity of all later segments. Store timestamps in UTC, time spans in integer samples plus sample rate and source positions as normalized rectangles with page rotation recorded. Use explicit schema versions.

| Entity | Fields to retain | Constraint |
| --- | --- | --- |
| Project, Edition | ID, settings revision, source fingerprint, active manifest, creation time | Each export references one frozen edition |
| Source, Page, Block | File digest, index, label, coordinates, native/OCR text, confidence, inclusion reason | No unaccounted selected source span |
| Section, Span | Parent, order, heading, source ranges, type, role, language, break events | Chapter can begin inside a page |
| ScriptRevision, Rule | Parent revision, display and spoken forms, transformations, occurrence links | No edits to original text. Applied rules are reproducible. |
| VoiceVersion | Model and adapter revision, profile hash, references, settings, permitted uses | Referenced versions remain immutable |
| RenderGroup, Member | Ordered span IDs, target text, legal split points, context hash | Active grouping covers each spoken span exactly once |
| Take | Group, revision, synthesis fingerprint, seed, file ID, sample count, QA status | Immutable audio. Several candidates may coexist. |
| Selection, Lock | Active take, editor version, accepted status, previous selection, lock | At most one current selection per group and edition |
| Job, Attempt | Request ID, expected revision, lease, deadline, parameters, state, error | A late result cannot replace newer work |
| Finding, Decision | Category, severity, source offsets, time interval, detector version, outcome | Dismissals retain the reason and affected take |
| Asset, Export | Relative path, digest, owner, sample format, edition ID, outputs, verification | Purge only assets with no live or protected references |

Use local [SQLite WAL](https://sqlite.org/wal.html), foreign keys, busy timeout and durable commits for accepted edits. Checkpoint periodically. Do not put a live project database on a network share or sync a running WAL as independent files. Use [SQLite online backup](https://www.sqlite.org/backup.html) for a consistent snapshot plus a manifest of referenced assets. A second editor opens read-only unless it acquires a released project lock.

## Host and worker protocol

Launch a pinned executable by absolute path in an app-owned working directory. Send newline-delimited UTF-8 JSON over inherited pipes. Reserve standard output for protocol messages and standard error for redacted diagnostics. Wrap chatty Python imports so their banners cannot corrupt framing. Use a bounded line length and schema validation. Route raw audio through per-job files, never JSON arrays.

1. Worker sends hello with protocol version, engine ID, revision, accelerators, languages, max tokens, sample rates, supported controls, stochastic behavior, reference requirements and network policy. Reject incompatible major versions.
2. Host sends load or probe with an installed pack ID. Worker verifies local assets and returns readiness, device and actual settings. Unsupported controls are errors. No auto-installs.
3. Render includes request ID, deadline, current group revision, voice snapshot ID, expected text, reference handle, seed and bounded settings. See [render-request.json](../planning/render-request.json). Handles resolve only under approved roots. The worker does not need the PDF path.
4. Heartbeat reports stage, elapsed time and optionally tokens or memory. Measure timeout against last progress and an absolute upper bound. Start with five-second heartbeats, a 45-second unresponsive warning, configurable model-load allowance and per-request deadline scaled to expected speech. Test long compilation separately.
5. Success returns job-local asset name, format, channels, frame count, sample rate, effective seed and warnings. Host verifies the file independently. Error returns a typed reason such as MISSING_PACK, GPU_BUSY, GPU_OOM, INVALID_TEXT, TIMEOUT or DISK_FULL.
6. Cancel targets one request. On no response, terminate only an app-owned worker tree after a grace period. Restart cleanly. A shared ComfyUI instance is never killed.

## Durable scheduling

The project moves through imported, scripted, renderable, rendering, review and exported states for guidance. The stored truth is per group. Jobs move through queued, leased, running, validating and completed. Other states include waiting for resources, retryable failure, needs review, cancelled and superseded. A completed job can create a candidate without accepting it.

- Within a project, prioritize requested previews, repairs, then chapters in reading order. Checkpoint after each accepted file. Bound concurrent OCR and encoding to avoid starving playback. Start with one GPU lane for all app workers. Pause at a boundary if another tool starts using the card.
- **Pause** stops new dispatch after the current group. **Stop now** cancels only active app work. **Resume** verifies the asset, revision and lock before skipping. **Stop after chapter** finishes the current section and its checks. Save queue policy locally.
- **Out of memory.** Drop the worker, release the model, lower batching to one, check other GPU use, retry once with a measured-safe profile. If necessary split at an approved clause and record a new group revision. Never switch engine, precision or voice invisibly. Pause on persistent failures.
- **Bad reading.** Preserve the file, try a changed seed once and, if appropriate, one shorter grouping. Cap at three attempts per group per revision. Track a batch-wide extra-audio budget, initially 10%. Suspend the failing category after three consecutive systemic errors. Do not regenerate forever because ASR dislikes a proper noun.
- **Stale job.** A script edit invalidates its pending requests. Associate late results with the old revision or clean them up. A compare-and-swap on selection version forbids overriding a subsequent human choice.

### File commit order

1. Persist the lease and expected fingerprint. Create a unique staging directory on the target asset volume. Stream to a partial file there.
2. Validate container, finite samples, bounds, duration, digest and basic audio quality. Close and flush. Move to an immutable content-addressed path on that same volume. If already present verify the digest.
3. Commit the asset row, take, findings, job outcome and eligible selection together in a short DB transaction. A database transaction cannot atomically rename a filesystem file. Reconcile that gap on startup.
4. On restart, release expired leases after establishing single ownership. Reconcile valid orphans by job and digest, quarantine incomplete files, mark missing selected recordings and queue only missing or outdated groups. Never present a broken selection as done.

## Retake and invalidation rules

Compute a versioned hash of canonical serialized input. Include normalized spoken text, language, applied rule results, speaker and reference digests, model, tokenizer, adapter and runtime revisions, effective controls, seed and only actual conditioning context. Use SHA-256 through the standard library. Keep separate keys for audio processing, timeline and packaging. A globally incremented book revision alone must not invalidate the entire audio cache.

| Change | Synthesized again | Other work |
| --- | --- | --- |
| Title spelling or cover | None unless a spoken title changes | Rewrite metadata and check output |
| Change gap or trim | None | Recheck join and downstream sample offsets |
| Pronunciation rule | Only groups whose resolved inputs change | Show locked conflicts and audition matches |
| Replace narrator | Only groups inheriting that voice | Keep explicit overrides, recheck chapter continuity |
| Reorder chapters | None for independent takes | Rebuild timeline and review new boundaries |
| Different seed for one sentence | One group, plus explicit context dependencies if any | Keep old selection until accepted |
| Edit during generation | Supersede just affected groups | Reject stale completion and retain unaffected work |
| New model release | None automatically | Upgrade explicitly in a branch of the edition |

Keep the voice anchor fixed. Chaining each output as the next reference makes one edit affect the entire remainder of the book and can amplify drift. If an engine requires neighboring context, limit it to an explicit window, record dependencies and preview the real scope.

**Worked example.** Replacing the pilot's first dialogue take with the second changes 151,443 samples to 185,975 at 24 kHz. That is 34,532 extra samples, or 1.4388 seconds. With identical trims and pauses, later starts shift by exactly that difference in the native timeline. Existing surrounding audio stays untouched. Re-encoding a single M4B may still require a full output pass.

## Optional ComfyUI adapter

1. Connect only by explicit choice to a loopback server, initially `http://127.0.0.1:8188`. Use [documented routes](https://docs.comfy.org/development/comfyui-server/comms_routes) and the [WebSocket example](https://github.com/Comfy-Org/ComfyUI/blob/master/script_examples/websockets_api_example.py). Query `/object_info` and preflight the expected class names, slots and output format against the installed node version.
2. Use an API-format graph exported from a known compatible installation. Map VoiceDesign, clone prompt, clone or preset nodes and a tested audio output node. Bind typed text, seed, model and voice fields. Do not accept executable workflows embedded in imported projects.
3. Submit through `/prompt`, persist the client ID and prompt ID, follow `/ws` and reconcile `/history/{prompt_id}` after reconnect. Recover the job-specific audio only, validate it and copy it into the asset store. Treat an unknown submission after timeout as uncertain before retrying.
4. Do not clear global history, free another tool's models or issue a server-wide interrupt on a shared queue. Cancel only owned queued items where supported. If active cancellation is unsafe, discard the eventual result.
5. Warn that text, references or workflow metadata can remain in ComfyUI history, outputs or logs. Models can auto-download if missing. Strict offline mode requires a verified separately configured server or the direct worker. An already running server does not inherit the app's new paths.

Keep the adapter optional until it passes the same offline, privacy, recovery and acoustic tests as the direct worker.

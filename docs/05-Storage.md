# 05 · Storage and installation

Choose the drives before opening the model manager. An installer that asks where to put the program after unpacking several gigabytes into the Windows temporary folder has already missed the point.

## Portable layout

Illustrative paths use two non-system drives. The installer must discover volumes, display usable capacity and allow a single-drive layout too. In storage guard mode, refuse the system volume for application-managed data and offer valid alternatives. A user can still read a source PDF that lives there.

| Purpose | Example location | Ownership |
| --- | --- | --- |
| Source checkout | `M:\AudiobookFromPDF` | Code, docs, synthetic text fixtures |
| Self-contained app | `M:\AudiobookStudio\App\<version>` | Versioned, read-only at runtime |
| Settings, logs and runtime packs | `M:\AudiobookStudio\Data` | Host-managed, user-private |
| New model packs | `M:\AudiobookStudio\Models` | Revision-pinned and shared across books |
| External model roots | Selected existing folders, read-only | Never move, update, link destructively or prune |
| Projects and exports | `T:\AudiobookStudio\Books\<id>` and `T:\AudiobookStudio\Exports` | Managed DB, source overlays, audio and editions |
| Large temporary work | `T:\AudiobookStudio\Scratch\<session>` | Disposable after reconciliation |
| Backups | `M:\AudiobookStudio\Backups\<id>` | Separate copies with retention controls |

Validate actual volume identity after path resolution, including drive-letter changes, directory junctions and redirected profiles. Record volume IDs and marker files. Check read/write access with a small create, flush, rename and delete probe under the proposed root. A drive letter alone does not establish that a volume is local, persistent or physically independent. Require local disk semantics for the active SQLite project.

If a drive disappears, stop at a safe checkpoint. Never redirect to Downloads, Documents, the checkout, a Windows temporary directory or a newly attached device with the same letter. Offer reconnect, locate or migrate. For migration pause, snapshot, copy, verify digests, switch the configuration atomically and keep the original until the owner chooses cleanup.

## Startup before any heavy import

1. Provide a portable folder ZIP and a small bootstrapper that can run without Python, web frameworks or model libraries. Direct users to save and extract it on the target drive. Prefer a self-contained folder build over [single-file unpacking](https://learn.microsoft.com/en-us/dotnet/core/deploying/single-file/overview).
2. Read a compact portable configuration next to the bootstrapper or a supplied absolute configuration path. Put mutable settings outside the versioned binary directory. If missing, show the storage chooser before opening logs, telemetry, caches or model catalogs.
3. Resolve the system volume at runtime, validate roots and permissions, and test each destination separately. Check peak storage for downloads, expansion, final copy and rollback. Stage installs beside their final destination so promotion can be a same-volume rename.
4. Build a private environment for each child process before starting it. Never change machine-level variables, the user's existing AI tools, the page file, driver configuration, global pip settings or registry preferences.
5. Start the host, worker and diagnostics with explicit working directories. Ask each process to return its resolved temp, model and cache roots. Stop setup if a mandatory path points outside approved volumes.
6. A tiny first-run operation can still cause Windows, security software or a driver to write its own files. Promise no deliberate app-managed payload on the system drive. Verify the actual process tree and document residual OS activity.

## Redirect the hidden consumers

The target columns are relative to selected app-owned roots. Set only relevant variables per process. Prefer explicit absolute file arguments whenever a dependency allows them. Test against the versions packaged.

| Consumer | Process-local configuration | Location |
| --- | --- | --- |
| Windows, Python and native temp | `TEMP`, `TMP`, `TMPDIR`, working directory | Scratch/session/temp |
| Hub assets | `HF_HOME`, `HF_HUB_CACHE`, `HF_XET_CACHE`, `HF_ASSETS_CACHE`, explicit model root | Models/hub and Scratch/xet |
| Torch and kernels | `TORCH_HOME`, `TORCH_EXTENSIONS_DIR`, `TORCHINDUCTOR_CACHE_DIR`, `TRITON_CACHE_DIR`, `CUDA_CACHE_PATH` | Data/cache by runtime and device |
| Python and plotting | `PYTHONPYCACHEPREFIX` or `PYTHONDONTWRITEBYTECODE=1`, `NUMBA_CACHE_DIR`, `MPLCONFIGDIR`, `XDG_CACHE_HOME` | Data/cache by worker |
| Runtime acquisition | `UV_CACHE_DIR`, `UV_PYTHON_INSTALL_DIR`, `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR`, `PIP_CACHE_DIR`, explicit venv and interpreter | Data/runtime and Data/packages |
| .NET development | `DOTNET_CLI_HOME`, `NUGET_PACKAGES`, `NUGET_HTTP_CACHE_PATH`, `NUGET_PLUGINS_CACHE_PATH`, `DOTNET_BUNDLE_EXTRACT_BASE_DIR` | Data/dev for builds, deployment folder for runtime |
| OCR and PDF | Explicit OCR language directory, page image paths, thumbnails, native scratch | Models/ocr and Scratch/document |
| FFmpeg and SQLite | Absolute executable, manifest, database, output, journal and work paths. Bound SQLite temp usage. | Book directory, same-volume export staging |
| Speech and verification | Explicit local reference, tokenizer, audio model and ASR model paths. No implicit download root. | Approved read-only library or managed Models |
| Logs and crash data | Redacted rotating logs and explicit dump policy | Data/logs with a size cap |

Review [Hub variables](https://huggingface.co/docs/huggingface_hub/en/package_reference/environment_variables), [uv paths](https://docs.astral.sh/uv/reference/environment/), [CUDA cache behavior](https://docs.nvidia.com/cuda/cuda-programming-guide/05-appendices/environment-variables.html) and the exact runtime source before shipping. Variables are useful controls, not proof. Never overwrite an external package cache with app ownership metadata.

## Model and runtime manager

- **Discover.** Allow folder selection or an explicit known-root scan. Detect checkpoint type, required subfolders, tokenizer, language assets and revision. A folder name or Hugging Face cache stub is insufficient. Verify actual file sizes and expected hashes. Reject untrusted pickle assets and remote Python execution by default.
- **Install.** Show source, revision, terms, separate voice license, bytes to download, expanded bytes, temporary headroom, device requirements and expected capabilities. Fetch only selected packs after confirmation. Resume partial downloads safely. Validate signed catalog and hashes. Promote complete packs atomically.
- **Run.** Use local paths, local-files-only loading, `HF_HUB_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1` and version-appropriate offline settings. Remove inherited service credentials from workers. Test with outbound network unavailable. Disable online fonts, model discovery, analytics and crash submission during conversion. An environment variable alone does not block arbitrary network clients.
- **Repair.** Offer verify, relink, repair in a new directory, roll back and uninstall. Display dependent projects before removing a managed pack. Never remove external weights. Preserve prior models for existing editions or mark them unavailable for future synthesis while retaining playback.
- **GPU setup.** Check [compute capability](https://developer.nvidia.com/cuda/gpus), supported wheel architectures, actual CUDA allocation, representative BF16 or FP16 synthesis, peak use and playback. Select a tested compatible build for the 5060 Ti. Avoid a mandatory CUDA developer toolkit, FlashAttention compilation or system-wide Python changes. Fall back only with explicit user choice.
- **Offline import.** A second computer can prepare an approved versioned pack with manifest and checksums. Validate it identically. Reject absolute paths, traversal, unsafe links and unreasonable expanded sizes before extraction. Avoid shipping upstream weights until redistribution terms have been checked.

## Capacity model

Use bytes internally. Show GiB for storage and decimal kb/s for bitrate. Keep a separate estimate for each volume. A 24 kHz mono recording with 16-bit samples requires 24,000 × 2 × 3,600 = 172,800,000 bytes per hour. Assume uncompressed storage when reserving space. FLAC savings are a bonus.

| Item | Ten hours of audio | Notes |
| --- | ---: | --- |
| 24 kHz mono 16-bit PCM | 1.61 GiB | Preview or delivery reference |
| 24 kHz mono 24-bit PCM | 2.41 GiB | Conservative lossless take budget |
| 24 kHz mono float32 | 3.22 GiB | Possible raw engine output |
| 48 kHz mono float32 | 6.44 GiB | Working master if materialized |
| 96 kb/s AAC | 0.40 GiB | Approximate payload before cover and container |
| 192 kb/s MP3 | 0.80 GiB | Approximate combined chapter payload |

**Example reservation.** Ten hours of 24 kHz float takes plus 25% retained alternates, one 48 kHz float working master, one AAC export, a possible duplicate AAC during replacement and 2 GiB of document scratch total about 13.27 GiB before margin. With 25% margin, budget about 16.6 GiB plus the source, backups and installed packs. Streaming can remove most of the working master. A 48 kHz source, larger scans, simultaneous formats or more alternates require recalculation.

Let the user set a free-space floor per volume. Start at 10 GiB for a large working drive, adjusted for capacity. At dispatch require free bytes to exceed the floor plus the next peak incremental demand. Recheck before each large step and at least once per minute while writing. Preserve earlier exports and pause on a failed check.

### Backups and cleanup

Back up edits and selections after each chapter and before migrations. Provide an optional portable archive with a consistent DB snapshot, checksums, original when authorized, active takes, optional alternatives and a model manifest. Exclude raw human references and embeddings by default. Explain when excluding these prevents future voice regeneration. Verify restore on a different path.

Show storage by source, thumbnails, active takes, alternatives, unused renders, QA, models, exports and failed jobs. A dry-run cleanup lists exact recoverable bytes. Protect undo history, pinned selections, open exports and in-progress files. Delete only positively owned, unreferenced files inside verified roots following explicit confirmation.

## Test the promise

Capture [Process Monitor](https://learn.microsoft.com/en-us/sysinternals/downloads/procmon) traces on a clean Windows account. Place the trace and its backing file on a non-system volume. Inspect create, write, extend, rename and delete activity for the host, children, installers and update tools. Measure during first launch, setup, first GPU compilation, PDF import, OCR, render, QA, export, interrupted download, upgrade and uninstall.

A passing release leaves no model, Python environment, installer expansion, project, temp audio, app log, generated book or app-controlled cache on the system drive. Investigate any app-originated write. Record unavoidable OS or driver events separately. Retest with a missing target, a nearly full volume, disabled internet, spaces, non-ASCII names and a conflicting inherited cache path.

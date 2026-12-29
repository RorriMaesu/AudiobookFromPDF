"""In-app local AI model catalog, parallel resumable HTTP downloader, verification, and cleanup.

Users always choose where models are downloaded and installed. Nothing downloads
automatically without an explicit click.
"""
import concurrent.futures
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.request

import storage


@dataclass(frozen=True)
class ModelFile:
    rel_path: str
    url: str
    size_mb: int
    sha256: str = ""


@dataclass(frozen=True)
class ModelPack:
    id: str
    name: str
    category: str
    hardware: str
    license: str
    summary: str
    subdir: str
    files: tuple

    @property
    def total_mb(self):
        return sum(f.size_mb for f in self.files)

    @property
    def size_label(self):
        mb = self.total_mb
        return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb} MB"


_ACE_BASE = "https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/split_files"
_QWEN_BASE = "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base/resolve/main"
_ZIMAGE_BASE = "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files"
_FLUX2_KLEIN_BASE = "https://huggingface.co/Comfy-Org/flux2-klein/resolve/main/split_files"
_QWEN3_VL_4B = "https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct/resolve/main"

CATALOG = (
    ModelPack(
        id="qwen3_vl_4b",
        name="Qwen3-VL 4B (LLM Director + Vision QA)",
        category="Visual Director & QA",
        hardware="NVIDIA GPU (10–16 GB VRAM · Apache-2.0)",
        license="Apache-2.0",
        summary="Reads your chapter script to plan tailored visual prompts & study-note bullets, then visually inspects every generated artwork and auto-regenerates any flawed image.",
        subdir="llm/Qwen3-VL-4B-Instruct",
        files=(
            ModelFile("config.json", f"{_QWEN3_VL_4B}/config.json", 1),
            ModelFile("chat_template.json", f"{_QWEN3_VL_4B}/chat_template.json", 1),
            ModelFile("generation_config.json", f"{_QWEN3_VL_4B}/generation_config.json", 1),
            ModelFile("preprocessor_config.json", f"{_QWEN3_VL_4B}/preprocessor_config.json", 1),
            ModelFile("video_preprocessor_config.json", f"{_QWEN3_VL_4B}/video_preprocessor_config.json", 1),
            ModelFile("tokenizer_config.json", f"{_QWEN3_VL_4B}/tokenizer_config.json", 1),
            ModelFile("tokenizer.json", f"{_QWEN3_VL_4B}/tokenizer.json", 7),
            ModelFile("vocab.json", f"{_QWEN3_VL_4B}/vocab.json", 3),
            ModelFile("merges.txt", f"{_QWEN3_VL_4B}/merges.txt", 2),
            ModelFile("model.safetensors.index.json", f"{_QWEN3_VL_4B}/model.safetensors.index.json", 1),
            ModelFile("model-00001-of-00002.safetensors", f"{_QWEN3_VL_4B}/model-00001-of-00002.safetensors", 4738),
            ModelFile("model-00002-of-00002.safetensors", f"{_QWEN3_VL_4B}/model-00002-of-00002.safetensors", 3728),
        ),
    ),
    ModelPack(
        id="z_image_turbo",
        name="Z-Image-Turbo 6B (Fast Video Art)",
        category="Video Artwork",
        hardware="NVIDIA GPU (8–16 GB VRAM · ~3s/img)",
        license="Apache-2.0",
        summary="8-step high-quality local image generator for YouTube chapter backdrops and thumbnails. Best balance of speed and visual quality.",
        subdir="image_models",
        files=(
            ModelFile("diffusion_models/z_image_turbo_int8_convrot.safetensors",
                      f"{_ZIMAGE_BASE}/diffusion_models/z_image_turbo_int8_convrot.safetensors", 5914),
            ModelFile("text_encoders/qwen_3_4b_fp8_mixed.safetensors",
                      f"{_ZIMAGE_BASE}/text_encoders/qwen_3_4b_fp8_mixed.safetensors", 5371),
            ModelFile("vae/ae.safetensors",
                      f"{_ZIMAGE_BASE}/vae/ae.safetensors", 320),
        ),
    ),
    ModelPack(
        id="flux2_klein_4b",
        name="FLUX.2 [klein] 4B (Ultra-Fast Video Art)",
        category="Video Artwork",
        hardware="NVIDIA GPU (12–16 GB VRAM · ~1.5s/img)",
        license="Apache-2.0",
        summary="4-step distilled Black Forest Labs image generator for near-instant YouTube thumbnails and section slides. Shares Qwen3-4B encoder with Z-Image-Turbo.",
        subdir="image_models",
        files=(
            ModelFile("diffusion_models/flux-2-klein-4b.safetensors",
                      f"{_FLUX2_KLEIN_BASE}/diffusion_models/flux-2-klein-4b.safetensors", 7392),
            ModelFile("text_encoders/qwen_3_4b_fp8_mixed.safetensors",
                      f"{_ZIMAGE_BASE}/text_encoders/qwen_3_4b_fp8_mixed.safetensors", 5371),
            ModelFile("vae/flux2-vae.safetensors",
                      f"{_FLUX2_KLEIN_BASE}/vae/flux2-vae.safetensors", 321),
        ),
    ),
    ModelPack(
        id="whisper_small_en",
        name="Whisper Speech Checker (small.en)",
        category="Audio Quality Check",
        hardware="CPU or NVIDIA GPU (3 GB VRAM)",
        license="MIT",
        summary="Checks finished chapter MP3s against your script to catch mispronounced or skipped words.",
        subdir="whisper",
        files=(
            ModelFile(
                "small.en.pt",
                "https://openaipublic.azureedge.net/main/whisper/models/f953ad0fd29cacd07d5a9eda5624af0f6bcf2258be67c92b79389873d91e0872/small.en.pt",
                484,
                sha256="f953ad0fd29cacd07d5a9eda5624af0f6bcf2258be67c92b79389873d91e0872",
            ),
        ),
    ),
    ModelPack(
        id="acestep_turbo",
        name="ACE-Step 1.5 Turbo Music (Standard GPU)",
        category="Background Music",
        hardware="NVIDIA GPU (8–12 GB VRAM)",
        license="MIT / Apache-2.0",
        summary="48 kHz stereo instrumental music generator sized for 8–12 GB consumer GPUs.",
        subdir="acestep",
        files=(
            ModelFile("diffusion_models/acestep_v1.5_turbo.safetensors",
                      f"{_ACE_BASE}/diffusion_models/acestep_v1.5_turbo.safetensors", 4905),
            ModelFile("text_encoders/qwen_0.6b_ace15.safetensors",
                      f"{_ACE_BASE}/text_encoders/qwen_0.6b_ace15.safetensors", 1219),
            ModelFile("vae/ace_1.5_vae.safetensors",
                      f"{_ACE_BASE}/vae/ace_1.5_vae.safetensors", 337),
        ),
    ),
    ModelPack(
        id="acestep_xl_turbo",
        name="ACE-Step 1.5 XL Turbo Music (Pro GPU)",
        category="Background Music",
        hardware="NVIDIA GPU (16 GB+ VRAM)",
        license="MIT / Apache-2.0",
        summary="Highest-fidelity 48 kHz stereo music composer with 1.7B semantic arrangement planner.",
        subdir="acestep",
        files=(
            ModelFile("diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors",
                      f"{_ACE_BASE}/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors", 10209),
            ModelFile("text_encoders/qwen_0.6b_ace15.safetensors",
                      f"{_ACE_BASE}/text_encoders/qwen_0.6b_ace15.safetensors", 1219),
            ModelFile("text_encoders/qwen_1.7b_ace15.safetensors",
                      f"{_ACE_BASE}/text_encoders/qwen_1.7b_ace15.safetensors", 3800),
            ModelFile("vae/ace_1.5_vae.safetensors",
                      f"{_ACE_BASE}/vae/ace_1.5_vae.safetensors", 337),
        ),
    ),
    ModelPack(
        id="qwen3_tts_base",
        name="Qwen3-TTS 1.7B Studio Narrator (GPU)",
        category="Narrator Voices",
        hardware="NVIDIA GPU (8 GB+ VRAM)",
        license="Apache-2.0",
        summary="Studio-quality neural narration model with natural pacing and voice-anchor cloning on RTX GPUs.",
        subdir="qwen-tts/Qwen3-TTS-12Hz-1.7B-Base",
        files=(
            ModelFile("config.json", f"{_QWEN_BASE}/config.json", 1),
            ModelFile("generation_config.json", f"{_QWEN_BASE}/generation_config.json", 1),
            ModelFile("preprocessor_config.json", f"{_QWEN_BASE}/preprocessor_config.json", 1),
            ModelFile("tokenizer_config.json", f"{_QWEN_BASE}/tokenizer_config.json", 1),
            ModelFile("vocab.json", f"{_QWEN_BASE}/vocab.json", 3),
            ModelFile("merges.txt", f"{_QWEN_BASE}/merges.txt", 2),
            ModelFile("model.safetensors", f"{_QWEN_BASE}/model.safetensors", 3679),
            ModelFile("speech_tokenizer/config.json", f"{_QWEN_BASE}/speech_tokenizer/config.json", 1),
            ModelFile("speech_tokenizer/configuration.json", f"{_QWEN_BASE}/speech_tokenizer/configuration.json", 1),
            ModelFile("speech_tokenizer/preprocessor_config.json", f"{_QWEN_BASE}/speech_tokenizer/preprocessor_config.json", 1),
            ModelFile("speech_tokenizer/model.safetensors", f"{_QWEN_BASE}/speech_tokenizer/model.safetensors", 651),
        ),
    ),
)

PACKS = {p.id: p for p in CATALOG}


def pack_dir(pack_id, models_root=None):
    pack = PACKS[pack_id]
    base = Path(models_root).resolve() if models_root else storage.MODELS_DIR
    return (base / pack.subdir).resolve()


def _external_comfy_models():
    for name in ("music.json", "qwen.json"):
        cfg = storage.read(storage.DATA / name, {})
        if cfg.get("portable"):
            cand = Path(cfg["portable"]) / "ComfyUI" / "models"
            if cand.is_dir():
                return cand
    return None


def pack_status(pack_id, models_root=None):
    """Report whether a pack is installed in the managed models folder, linked externally, or partial."""
    pack = PACKS[pack_id]
    dest = pack_dir(pack_id, models_root)
    present = 0
    installed_bytes = 0
    partial_bytes = 0
    for f in pack.files:
        target = dest / f.rel_path
        part = target.with_suffix(target.suffix + ".part")
        meta = part.with_suffix(part.suffix + ".meta")
        if target.is_file() and target.stat().st_size > 0:
            present += 1
            installed_bytes += target.stat().st_size
        elif part.is_file():
            if meta.is_file():
                try:
                    md = json.loads(meta.read_text("utf8"))
                    partial_bytes += min(int(md.get("total", 0)), len(md.get("done", [])) * int(md.get("chunk_size", 0)))
                except Exception:
                    partial_bytes += part.stat().st_size
            else:
                partial_bytes += part.stat().st_size

    if present == len(pack.files):
        return dict(state="installed", source="managed", location=str(dest),
                    installed_bytes=installed_bytes, partial_bytes=0)

    # Also detect existing read-only ComfyUI weights so users don't re-download multi-GB files!
    ext = _external_comfy_models()
    if ext:
        ext_present = 0
        for f in pack.files:
            rel = f.rel_path if pack.subdir in {"acestep", "image_models"} else f"{pack.subdir}/{f.rel_path}"
            if (ext / rel).is_file():
                ext_present += 1
        if ext_present == len(pack.files):
            return dict(state="linked", source="comfyui", location=str(ext),
                        installed_bytes=0, partial_bytes=0)

    if partial_bytes > 0 or present > 0:
        return dict(state="partial", source="managed", location=str(dest),
                    installed_bytes=installed_bytes, partial_bytes=partial_bytes)
    return dict(state="available", source="none", location=str(dest),
                installed_bytes=0, partial_bytes=0)


def _probe_range_support(url):
    """Probe whether server supports HTTP 206 byte ranges and return (supports_ranges, total_bytes)."""
    req = urllib.request.Request(url, headers={"User-Agent": "AudiobookFromPDF/1.0", "Range": "bytes=0-0"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            if getattr(resp, "status", 200) != 206:
                return False, int(resp.headers.get("Content-Length") or 0)
            cr = resp.headers.get("Content-Range", "")
            m = re.search(r"/(\d+)$", cr.strip())
            if m:
                return True, int(m.group(1))
    except Exception:
        pass
    return False, 0


def _download_file_parallel(url, part, total_size, progress=None, cancelled=lambda: False,
                            offset_done=0, grand_total=0, label="", max_retries=6,
                            workers=10, chunk_size=16 * 1024 * 1024):
    """High-speed resumable multi-stream HTTP Range downloader (bypasses per-stream CDN throttling)."""
    meta_path = part.with_suffix(part.suffix + ".meta")
    num_chunks = (total_size + chunk_size - 1) // chunk_size
    done_set = set()

    if part.is_file() and meta_path.is_file():
        try:
            md = json.loads(meta_path.read_text("utf8"))
            if (int(md.get("total", -1)) == total_size
                    and int(md.get("chunk_size", -1)) == chunk_size
                    and part.stat().st_size == total_size):
                done_set = set(int(i) for i in md.get("done", []) if 0 <= int(i) < num_chunks)
        except Exception:
            done_set = set()

    if not done_set:
        # Fresh pre-allocation so threads write cleanly at disjoint offsets
        meta_path.unlink(missing_ok=True)
        with part.open("wb") as fh:
            fh.truncate(total_size)

    pending = [i for i in range(num_chunks) if i not in done_set]
    if not pending:
        meta_path.unlink(missing_ok=True)
        return total_size

    def chunk_bounds(idx):
        s = idx * chunk_size
        e = min(total_size - 1, s + chunk_size - 1)
        return s, e, (e - s + 1)

    resumed_bytes = sum(chunk_bounds(i)[2] for i in done_set)
    session_bytes = [0]
    last_report = [0.0]
    t0 = time.monotonic()
    total_for_ui = max(grand_total, offset_done + total_size)
    io_lock = threading.Lock()
    stop_event = threading.Event()

    def save_meta():
        tmp = meta_path.with_suffix(".meta.tmp")
        tmp.write_text(json.dumps(dict(total=total_size, chunk_size=chunk_size, done=sorted(done_set))), encoding="utf8")
        os.replace(tmp, meta_path)

    fh = part.open("r+b")
    try:
        def fetch_chunk(idx):
            start, end, expected = chunk_bounds(idx)
            for attempt in range(max_retries + 1):
                if stop_event.is_set() or cancelled():
                    stop_event.set()
                    raise storage.StudioError("Download paused. Click Download again anytime to resume.")
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "AudiobookFromPDF/1.0", "Range": f"bytes={start}-{end}"},
                )
                chunk_written = 0
                try:
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        if getattr(resp, "status", 200) != 206:
                            raise OSError(f"Expected HTTP 206, got {getattr(resp, 'status', 200)}")
                        pos = start
                        while chunk_written < expected:
                            if stop_event.is_set() or cancelled():
                                stop_event.set()
                                raise storage.StudioError("Download paused. Click Download again anytime to resume.")
                            buf = resp.read(min(256 * 1024, expected - chunk_written))
                            if not buf:
                                break
                            with io_lock:
                                fh.seek(pos)
                                fh.write(buf)
                                pos += len(buf)
                                chunk_written += len(buf)
                                session_bytes[0] += len(buf)
                                now = time.monotonic()
                                if progress and (now - last_report[0] >= 0.2):
                                    elapsed = max(0.05, now - t0)
                                    speed_mb = (session_bytes[0] / 2**20) / elapsed
                                    done_all = offset_done + resumed_bytes + session_bytes[0]
                                    pct = f"{100 * done_all / total_for_ui:.0f}%" if total_for_ui else ""
                                    progress(
                                        done_all,
                                        total_for_ui,
                                        f"Downloading {label or part.stem}  ·  {done_all / 2**20:.1f} MB "
                                        f"{('/ ' + f'{total_for_ui / 2**20:.0f} MB ') if total_for_ui else ''}"
                                        f"{pct}  ·  {speed_mb:.1f} MB/s ({workers}× streams)",
                                    )
                                    last_report[0] = now
                    if chunk_written == expected:
                        with io_lock:
                            fh.flush()
                            done_set.add(idx)
                            save_meta()
                        return expected
                    raise OSError(f"Short chunk {idx}: {chunk_written}/{expected}")
                except storage.StudioError:
                    raise
                except Exception as exc:
                    if chunk_written:
                        with io_lock:
                            session_bytes[0] = max(0, session_bytes[0] - chunk_written)
                    if attempt < max_retries and not stop_event.is_set() and not cancelled():
                        time.sleep(min(8, 1.5 * (attempt + 1)))
                        continue
                    stop_event.set()
                    raise storage.StudioError(
                        f"Network interruption while downloading {label or part.stem}. Progress is saved — click Resume to continue."
                    ) from exc

        actual_workers = max(1, min(workers, len(pending)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=actual_workers) as ex:
            futs = [ex.submit(fetch_chunk, i) for i in pending]
            first_err = None
            for fut in concurrent.futures.as_completed(futs):
                try:
                    fut.result()
                except Exception as exc:
                    stop_event.set()
                    if first_err is None:
                        first_err = exc
            if first_err is not None:
                raise first_err
    finally:
        fh.close()

    meta_path.unlink(missing_ok=True)
    return total_size


def download_file_resumable(url, target, expected_sha256="", progress=None, cancelled=lambda: False,
                            offset_done=0, grand_total=0, label="", max_retries=6,
                            min_parallel_bytes=32 * 1024 * 1024, workers=10):
    """Stream one file over HTTP(S) with parallel multi-stream Ranges (for large files), auto-resume, SHA-256 check, and atomic rename."""
    target = Path(target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size > 0:
        if not expected_sha256 or storage.digest(target).lower() == expected_sha256.lower():
            return target.stat().st_size
        target.unlink(missing_ok=True)

    part = target.with_suffix(target.suffix + ".part")
    written = part.stat().st_size if part.is_file() else 0

    supports_ranges, probed_total = _probe_range_support(url)
    if supports_ranges and probed_total >= min_parallel_bytes:
        chunk_sz = min(16 * 1024 * 1024, max(256 * 1024, probed_total // max(2, workers * 2)))
        written = _download_file_parallel(
            url, part, probed_total,
            progress=progress, cancelled=cancelled,
            offset_done=offset_done, grand_total=grand_total, label=label,
            max_retries=max_retries, workers=workers, chunk_size=chunk_sz,
        )
    else:
        for attempt in range(max_retries + 1):
            if cancelled():
                raise storage.StudioError("Download paused. Click Download again anytime to resume.")
            existing = part.stat().st_size if part.is_file() else 0
            headers = {"User-Agent": "AudiobookFromPDF/1.0"}
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"

            req = urllib.request.Request(url, headers=headers)
            try:
                resp = urllib.request.urlopen(req, timeout=60)
            except urllib.error.HTTPError as exc:
                if exc.code == 416 and existing > 0:
                    part.unlink(missing_ok=True)
                    existing = 0
                    resp = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AudiobookFromPDF/1.0"}), timeout=60)
                elif exc.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                    if progress:
                        progress(offset_done + existing, max(grand_total, offset_done + existing),
                                 f"Server busy (HTTP {exc.code}); resuming {target.name} in {2 * (attempt + 1)}s…")
                    time.sleep(min(10, 2 * (attempt + 1)))
                    continue
                else:
                    raise storage.StudioError(f"Download failed (HTTP {exc.code}) for {target.name}. Check internet connection.") from exc
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                if attempt < max_retries:
                    if progress:
                        progress(offset_done + existing, max(grand_total, offset_done + existing),
                                 f"Connection interrupted; auto-resuming {target.name} (attempt {attempt + 2}/{max_retries + 1})…")
                    time.sleep(min(10, 2 * (attempt + 1)))
                    continue
                raise storage.StudioError(f"Could not connect to download {target.name}. Check your internet connection.") from exc

            try:
                with resp:
                    status_code = getattr(resp, "status", 200)
                    if existing > 0 and status_code != 206:
                        existing = 0
                    content_len = int(resp.headers.get("Content-Length") or 0)
                    file_total = (existing + content_len) if content_len else 0
                    total_for_ui = max(grand_total, offset_done + file_total)
                    mode = "ab" if existing > 0 else "wb"
                    written = existing
                    t0 = time.monotonic()
                    last_report = 0.0
                    with part.open(mode) as dest:
                        while True:
                            if cancelled():
                                raise storage.StudioError("Download paused. Click Download again anytime to resume.")
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            dest.write(chunk)
                            written += len(chunk)
                            now = time.monotonic()
                            if progress and (now - last_report >= 0.15):
                                elapsed = max(0.05, now - t0)
                                speed_mb = ((written - existing) / 2**20) / elapsed
                                done_all = offset_done + written
                                pct = f"{100 * done_all / total_for_ui:.0f}%" if total_for_ui else ""
                                progress(
                                    done_all,
                                    total_for_ui,
                                    f"Downloading {label or target.name}  ·  {done_all / 2**20:.1f} MB "
                                    f"{('/ ' + f'{total_for_ui / 2**20:.0f} MB ') if total_for_ui else ''}"
                                    f"{pct}  ·  {speed_mb:.1f} MB/s",
                                )
                                last_report = now
                    if file_total and written < file_total:
                        raise OSError(f"Incomplete stream ({written}/{file_total} bytes)")
                    break
            except storage.StudioError:
                raise
            except (TimeoutError, OSError, urllib.error.URLError, http.client.HTTPException) as exc:
                if attempt < max_retries:
                    if progress:
                        progress(offset_done + written, max(grand_total, offset_done + written),
                                 f"Network hiccup at {written / 2**20:.0f} MB; auto-resuming {target.name}…")
                    time.sleep(min(10, 2 * (attempt + 1)))
                    continue
                raise storage.StudioError(
                    f"Connection timed out while downloading {target.name}. Your progress is saved — click Resume to continue."
                ) from exc

    if expected_sha256:
        if progress:
            progress(offset_done + written, max(grand_total, offset_done + written),
                     f"Verifying SHA-256 integrity for {target.name}…")
        actual = storage.digest(part)
        if actual.lower() != expected_sha256.lower():
            part.unlink(missing_ok=True)
            raise storage.StudioError(
                f"Integrity check failed for {target.name}. The partial file was removed; please retry."
            )
    os.replace(part, target)
    return written


def download_pack(pack_id, models_root=None, progress=None, cancelled=lambda: False):
    """Download all files for a model pack into the user's chosen models directory."""
    if pack_id not in PACKS:
        raise storage.StudioError("Unknown model pack.")
    pack = PACKS[pack_id]
    root = Path(models_root).resolve() if models_root else storage.MODELS_DIR
    root.mkdir(parents=True, exist_ok=True)
    needed_bytes = int(pack.total_mb * 1024 * 1024)
    storage.capacity(root, needed_bytes)

    dest = pack_dir(pack_id, root)
    dest.mkdir(parents=True, exist_ok=True)
    grand_total = needed_bytes
    offset_done = 0
    for idx, f in enumerate(pack.files, 1):
        target = (dest / f.rel_path).resolve()
        if not target.is_relative_to(root):
            raise storage.StudioError("Invalid model file path.")
        label = f"{pack.name} ({idx}/{len(pack.files)}: {Path(f.rel_path).name})"
        if progress:
            progress(offset_done, grand_total, f"Starting {label}…")
        written = download_file_resumable(
            f.url, target, expected_sha256=f.sha256,
            progress=progress, cancelled=cancelled,
            offset_done=offset_done, grand_total=grand_total, label=label,
        )
        offset_done += max(written, f.size_mb * 1024 * 1024)
    if progress:
        progress(grand_total, grand_total, f"{pack.name} installed in {dest}")
    return pack_status(pack_id, root)


def remove_pack(pack_id, models_root=None):
    """Remove only files owned inside the managed models directory (preserving files shared with other installed packs)."""
    if pack_id not in PACKS:
        raise storage.StudioError("Unknown model pack.")
    pack = PACKS[pack_id]
    root = Path(models_root).resolve() if models_root else storage.MODELS_DIR
    dest = pack_dir(pack_id, root)
    # Keep files still referenced by another installed pack (e.g., shared qwen_3_4b or ace_1.5_vae).
    keep_files = set()
    for other in CATALOG:
        if other.id == pack_id:
            continue
        other_dest = pack_dir(other.id, root)
        if any((other_dest / of.rel_path).is_file() for of in other.files):
            for of in other.files:
                keep_files.add((other_dest / of.rel_path).resolve())
    removed = 0
    for f in pack.files:
        p = dest / f.rel_path
        part = p.with_suffix(p.suffix + ".part")
        meta = part.with_suffix(part.suffix + ".meta")
        for candidate in (p, part, meta):
            candidate = candidate.resolve()
            if candidate in keep_files:
                continue
            if candidate.is_relative_to(root) and candidate.is_file():
                candidate.unlink(missing_ok=True)
                removed += 1
    return removed

"""In-app local AI model catalog, resumable HTTP downloader, verification, and cleanup.

Users always choose where models are downloaded and installed. Nothing downloads
automatically without an explicit click.
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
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

CATALOG = (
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
        if target.is_file() and target.stat().st_size > 0:
            present += 1
            installed_bytes += target.stat().st_size
        elif part.is_file():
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


def download_file_resumable(url, target, expected_sha256="", progress=None, cancelled=lambda: False,
                            offset_done=0, grand_total=0, label="", max_retries=6):
    """Stream one file over HTTP(S) with automatic Range reconnect retries, cancellation, SHA-256 check, and atomic rename."""
    import http.client

    target = Path(target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size > 0:
        if not expected_sha256 or storage.digest(target).lower() == expected_sha256.lower():
            return target.stat().st_size
        target.unlink(missing_ok=True)

    part = target.with_suffix(target.suffix + ".part")
    written = part.stat().st_size if part.is_file() else 0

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
        for candidate in (dest / f.rel_path, (dest / f.rel_path).with_suffix(Path(f.rel_path).suffix + ".part")):
            candidate = candidate.resolve()
            if candidate in keep_files:
                continue
            if candidate.is_relative_to(root) and candidate.is_file():
                candidate.unlink(missing_ok=True)
                removed += 1
    return removed

"""Automated YouTube study-video generator: PDF figures + local Qwen-Image 2.1 art + synced captions.

Turns any finished AudiobookFromPDF export into a ready-to-upload 1080p MP4,
high-impact 1280x720 thumbnail, and YouTube description with clickable chapter
timestamps and auto-detected Creative Commons / OpenStax attribution.
"""
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import storage
from storage import StudioError, capacity, directory, prepare, read, safe, write

THEMES = {
    "dark": {
        "title": "Dark Study (Recommended)",
        "bg": "#0b1121",
        "bg2": "#171f3b",
        "accent": "#7c65f5",
        "mint": "#7cefe0",
        "ink": "#f4f7ff",
        "muted": "#a7b4d4",
        "card_bg": (16, 24, 46, 214),
        "card_border": (124, 101, 245, 76),
        "fig_bg": (252, 253, 255, 248),
        "fig_ink": "#142540",
        "fig_muted": "#4b5e7a",
        "caption_primary": "&H00FFF8F4",
        "caption_outline": "&H00120B08",
        "wave_colors": "0x7cefe0|0x8f7bff",
    },
    "light": {
        "title": "Light Editorial",
        "bg": "#eef3fb",
        "bg2": "#dde6f8",
        "accent": "#6047db",
        "mint": "#087461",
        "ink": "#142540",
        "muted": "#4c5f7d",
        "card_bg": (255, 255, 255, 236),
        "card_border": (96, 71, 219, 64),
        "fig_bg": (255, 255, 255, 252),
        "fig_ink": "#142540",
        "fig_muted": "#4c5f7d",
        "caption_primary": "&H00402514",
        "caption_outline": "&H00F8F9FD",
        "wave_colors": "0x6047db|0x087461",
    },
}

FIGURE_CAPTION_RE = re.compile(r"(?i)^fig(?:ure)?\.?\s+(\d+(?:\.\d+)*)\b[.:]?\s*(.*)")
FIGURE_REF_RE = re.compile(r"(?i)\bfig(?:ure|s)?\.?\s+(\d+(?:\.\d+)+)\b")
CHAPTER_NUM_RE = re.compile(r"(?i)^chapter\s+(\d+)\b[:\-\s]*(.*)")


def global_defaults():
    """Sticky user preferences shared across books (such as companion study app link)."""
    data = read(storage.DATA / "video.json", {})
    return dict(
        companion_label=str(data.get("companion_label", "")).strip(),
        companion_url=str(data.get("companion_url", "")).strip(),
    )


def save_global_defaults(companion_label="", companion_url=""):
    write(storage.DATA / "video.json", dict(
        companion_label=str(companion_label or "").strip(),
        companion_url=str(companion_url or "").strip(),
    ))


def defaults(prefs=None):
    sticky = global_defaults()
    base = dict(
        enabled=False,
        theme="dark",
        art_engine="auto",
        llm_director=True,
        auto_qa=True,
        sync_figures=True,
        live_captions=True,
        show_waveform=True,
        companion_label=sticky["companion_label"],
        companion_url=sticky["companion_url"],
        attribution="auto",
        resolution="1080p",
        fps=24,
        art_steps=14,
    )
    if prefs and isinstance(prefs.get("video"), dict):
        saved = prefs["video"]
        for key in base:
            if key in saved:
                base[key] = saved[key]
        if not base["companion_label"] and sticky["companion_label"] and "companion_label" not in saved:
            base["companion_label"] = sticky["companion_label"]
        if not base["companion_url"] and sticky["companion_url"] and "companion_url" not in saved:
            base["companion_url"] = sticky["companion_url"]
    if base["theme"] not in THEMES:
        base["theme"] = "dark"
    if base["art_engine"] not in {"auto", "z_image_turbo", "flux2_klein_4b", "qwen_image", "canvas"}:
        base["art_engine"] = "auto"
    if base["resolution"] not in {"1080p", "720p"}:
        base["resolution"] = "1080p"
    base["fps"] = max(12, min(30, int(base["fps"])))
    base["art_steps"] = max(8, min(28, int(base["art_steps"])))
    return base


def _portable_root(override=None):
    if override:
        return Path(override)
    for name in ("music.json", "qwen.json"):
        cfg = read(storage.DATA / name, {})
        if cfg.get("portable"):
            return Path(cfg["portable"])
    return None


def discover_image_models(override=None):
    """Locate installed local image generation models (Z-Image-Turbo, FLUX.2 Klein 4B, Qwen-Image 2.1)."""
    root = _portable_root(override)
    if not root:
        return {}
    py = root / "python_embeded" / "python.exe"
    comfy = root / "ComfyUI"
    if not (py.is_file() and (comfy / "comfy" / "sd.py").is_file()):
        return {}

    search_roots = (
        storage.MODELS_DIR / "image_models",
        storage.MODELS_DIR / "qwen_image",
        storage.MODELS_DIR,
        comfy / "models",
    )

    def pick(sub, patterns):
        for base in search_roots:
            folder = base / sub
            if not folder.is_dir():
                continue
            for pat in patterns:
                matches = sorted(folder.glob(pat))
                if matches:
                    return matches[0]
        return None

    found = {}

    # 1. Z-Image-Turbo (6B · 8 steps · CFG 1.0 · ~2-4s/img)
    z_unet = pick("diffusion_models", (
        "z_image_turbo_int8*.safetensors", "z_image_turbo_nvfp4*.safetensors",
        "z_image_turbo_bf16*.safetensors", "z_image_turbo*.safetensors",
    ))
    z_clip = pick("text_encoders", ("qwen_3_4b_fp8*.safetensors", "qwen_3_4b*.safetensors"))
    z_vae = pick("vae", ("ae.safetensors",))
    if z_unet and z_clip and z_vae:
        fp = hashlib.sha256(
            json.dumps([(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in (z_unet, z_clip, z_vae)]).encode("utf8")
        ).hexdigest()[:16]
        found["z_image_turbo"] = dict(
            arch="z_image_turbo",
            python=py, comfy=comfy, unet=z_unet, clip=z_clip, vae=z_vae,
            clip_type="LUMINA2", latent_channels=16, downscale=8,
            steps=8, cfg=1.0, max_art=6,
            label="Z-Image-Turbo 6B (~4s/img)",
            fingerprint=fp,
        )

    # 2. FLUX.2 [klein] 4B (4 steps · CFG 1.0 · ~1.5s/img)
    f2_unet = pick("diffusion_models", ("flux-2-klein-4b*.safetensors", "flux2-klein-4b*.safetensors"))
    f2_clip = pick("text_encoders", ("qwen_3_4b_fp8*.safetensors", "qwen_3_4b*.safetensors", "qwen_3_4b_fp4*.safetensors"))
    f2_vae = pick("vae", ("flux2-vae.safetensors", "flux2_vae*.safetensors"))
    if f2_unet and f2_clip and f2_vae:
        fp = hashlib.sha256(
            json.dumps([(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in (f2_unet, f2_clip, f2_vae)]).encode("utf8")
        ).hexdigest()[:16]
        found["flux2_klein_4b"] = dict(
            arch="flux2_klein_4b",
            python=py, comfy=comfy, unet=f2_unet, clip=f2_clip, vae=f2_vae,
            clip_type="FLUX2", latent_channels=128, downscale=16,
            steps=4, cfg=1.0, max_art=6,
            label="FLUX.2 [klein] 4B (4 steps · ~1.5s/img)",
            fingerprint=fp,
        )

    # 3. Qwen-Image 2.1 (high-fidelity editorial · 14 steps · CFG 3.5)
    q_unet = pick("diffusion_models", ("qwen_image_2.1_int8*.safetensors", "qwen_image_2.1*.safetensors"))
    q_clip = pick("text_encoders", ("qwen3vl_8b*.safetensors",))
    q_vae = pick("vae", ("qwen_image_2.1_vae*.safetensors",))
    if q_unet and q_clip and q_vae:
        fp = hashlib.sha256(
            json.dumps([(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in (q_unet, q_clip, q_vae)]).encode("utf8")
        ).hexdigest()[:16]
        found["qwen_image"] = dict(
            arch="qwen_image",
            python=py, comfy=comfy, unet=q_unet, clip=q_clip, vae=q_vae,
            clip_type="QWEN_IMAGE", latent_channels=64, downscale=16,
            steps=14, cfg=3.5, max_art=3,
            label="Qwen-Image 2.1   ·   Local GPU",
            fingerprint=fp,
        )

    return found


def discover_qwen_image(override=None):
    """Backwards-compatible helper returning Qwen-Image 2.1 metadata if installed."""
    return discover_image_models(override).get("qwen_image")


def best_image_model(requested="auto", override=None):
    """Pick the requested image generator, or the fastest installed GPU model for 'auto'."""
    models = discover_image_models(override)
    if requested == "canvas":
        return None
    if requested in models:
        return models[requested]
    if requested == "auto":
        for pref in ("z_image_turbo", "flux2_klein_4b", "qwen_image"):
            if pref in models:
                return models[pref]
    return None


def art_engines():
    models = discover_image_models()
    best = best_image_model("auto")
    available = {}
    if best:
        available["auto"] = f"Auto (Fastest: {best['label']})"
    else:
        available["auto"] = "Auto (Editorial Canvas  ·  Instant CPU)"
    for key, title in (
        ("z_image_turbo", "Z-Image-Turbo 6B (~3s/img · Recommended)"),
        ("flux2_klein_4b", "FLUX.2 [klein] 4B (~1.5s/img · Fastest)"),
        ("qwen_image", "Qwen-Image 2.1 (High-Fidelity · Slower)"),
    ):
        if key in models:
            available[key] = f"●  {title}"
        else:
            available[key] = f"○  {title}  [Download in Models]"
    available["canvas"] = "Editorial Canvas   ·   Instant CPU (0 MB VRAM)"
    return available


def detect_license(pdf_path):
    """Inspect opening pages of the PDF for OpenStax or Creative Commons attribution notices."""
    result = dict(short_footer="", full_credit="", is_noncommercial=False, license_name="", source_url="")
    if not pdf_path or not Path(pdf_path).is_file():
        return result
    try:
        import fitz
        doc = fitz.open(str(pdf_path))
        blob = "\n".join(doc[i].get_text("text") for i in range(min(6, len(doc))))
        doc.close()
    except Exception:
        return result

    lower = blob.lower()
    url_m = re.search(r"https?://openstax\.org/details/books/[a-z0-9\-]+", blob, re.I)
    source_url = url_m.group(0) if url_m else ("https://openstax.org" if "openstax.org" in lower else "")
    cc_m = re.search(r"CC\s+BY(?:-[A-Z]+)*\s+\d\.\d", blob, re.I)
    lic = cc_m.group(0).upper().replace("  ", " ") if cc_m else ""
    if not lic and "non-commercial" in lower and "sharealike" in lower and "4.0" in lower:
        lic = "CC BY-NC-SA 4.0"
    elif not lic and "creative commons attribution 4.0" in lower:
        lic = "CC BY 4.0"
    is_nc = "NC" in lic or "noncommercial" in lower or "non-commercial" in lower

    if "openstax" in lower:
        short = "Access for free at openstax.org" + (f"  ·  {lic}" if lic else "")
        lic_url = (
            "https://creativecommons.org/licenses/by-nc-sa/4.0/" if "BY-NC-SA" in lic
            else "https://creativecommons.org/licenses/by/4.0/" if "BY 4.0" in lic
            else "https://creativecommons.org/licenses/"
        )
        full = (
            f"Access for free at openstax.org: {source_url or 'https://openstax.org'}\n"
            f"Source textbook content and this audio/video adaptation are shared under "
            f"{lic or 'Creative Commons'} ({lic_url}).\n"
            "Independent educational adaptation unaffiliated with OpenStax."
        )
        return dict(short_footer=short, full_credit=full, is_noncommercial=is_nc,
                    license_name=lic, source_url=source_url)
    if lic:
        return dict(short_footer=f"Source license: {lic}", full_credit=f"Licensed under {lic}.",
                    is_noncommercial=is_nc, license_name=lic, source_url=source_url)
    return result


def extract_chapter_figures(pdf_path, start_page, end_page, out_dir):
    """Extract crisp 220-DPI labeled figures from a PDF page range while preserving captions & credits."""
    figures = {}
    if not pdf_path or not Path(pdf_path).is_file():
        return figures
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    import fitz

    doc = fitz.open(str(pdf_path))
    try:
        p_start = max(0, int(start_page) - 1)
        p_end = min(len(doc), int(end_page))
        for pno in range(p_start, p_end):
            page = doc[pno]
            pw, ph = page.rect.width, page.rect.height
            blocks = sorted(page.get_text("blocks"), key=lambda b: (round(b[1], 1), round(b[0], 1)))
            img_rects = []
            for im in page.get_images(full=True):
                try:
                    r = page.get_image_bbox(im)
                    if r.width >= 55 and r.height >= 45:
                        img_rects.append(r)
                except Exception:
                    pass
            if not img_rects:
                continue

            for idx, b in enumerate(blocks):
                txt = " ".join(b[4].split())
                m = FIGURE_CAPTION_RE.match(txt)
                if not m:
                    continue
                fig_id = m.group(1)
                if fig_id in figures:
                    continue
                cap_top, cap_bot = b[1], b[3]
                caption_parts = [m.group(2).strip()] if m.group(2).strip() else []
                # Join immediate continuation lines of the figure caption.
                for nxt in blocks[idx + 1:]:
                    nt = " ".join(nxt[4].split())
                    if nxt[1] - cap_bot > 14 or not nt or FIGURE_CAPTION_RE.match(nt):
                        break
                    if nt.lower().startswith(("access for free", "interactive link", "chapter ", "figure ")):
                        break
                    if nxt[3] - nxt[1] > 85:
                        break
                    caption_parts.append(nt)
                    cap_bot = nxt[3]
                full_caption = " ".join(caption_parts).strip()

                # Select image bboxes situated directly above this caption.
                above = [r for r in img_rects if r.y1 <= cap_top + 16 and (cap_top - r.y1) <= 220]
                if not above:
                    continue
                # Choose images closest to the caption (avoid grabbing an unrelated top-of-page figure).
                above.sort(key=lambda r: cap_top - r.y1)
                anchor_top = above[0].y0
                picked = [above[0]]
                for r in above[1:]:
                    if r.y1 >= anchor_top - 40:
                        picked.append(r)
                        anchor_top = min(anchor_top, r.y0)
                union = fitz.Rect(picked[0])
                for r in picked[1:]:
                    union |= r

                # Expand slightly for vector callout labels inside the same vertical band.
                for tb in blocks:
                    if tb is b:
                        continue
                    tstr = " ".join(tb[4].split())
                    if (len(tstr) <= 45 and tb[1] >= union.y0 - 16 and tb[3] <= cap_top - 2
                            and tb[0] >= max(18, union.x0 - 80) and tb[2] <= min(pw - 18, union.x1 + 80)):
                        union |= fitz.Rect(tb[:4])

                clip = fitz.Rect(
                    max(14.0, union.x0 - 6.0),
                    max(36.0, union.y0 - 2.0),
                    min(pw - 14.0, union.x1 + 6.0),
                    min(cap_top - 2.0, union.y1 + 4.0),
                )
                if clip.width < 65 or clip.height < 50:
                    continue

                safe_id = re.sub(r"[^0-9A-Za-z._-]+", "_", fig_id)
                out_png = out_dir / f"fig_{safe_id}.png"
                pix = page.get_pixmap(clip=clip, matrix=fitz.Matrix(220 / 72, 220 / 72), alpha=False)
                pix.save(str(out_png))

                credit = ""
                cred_m = re.search(r"\((credit:[^)]+)\)", full_caption, re.I)
                if cred_m:
                    credit = cred_m.group(1).strip()
                # Extract clean title (first sentence or leading phrase)
                title_part = full_caption
                if len(title_part) > 130:
                    sent_m = re.match(r"^(.{25,130}?[.!?])(?:\s|$)", title_part)
                    title_part = sent_m.group(1) if sent_m else (title_part[:125].rsplit(" ", 1)[0] + "…")

                figures[fig_id] = dict(
                    id=fig_id,
                    label=f"Figure {fig_id}",
                    title=title_part or f"Figure {fig_id}",
                    caption=full_caption,
                    credit=credit,
                    page=pno + 1,
                    image=str(out_png),
                    width=pix.width,
                    height=pix.height,
                )
    finally:
        doc.close()
    return figures


def _visual_motif(clean_topic):
    t = clean_topic.lower()
    motifs = (
        (("nervous", "brain", "neural", "neuro", "synap", "spinal", "autonomic", "somatic", "embryo"),
         "bioluminescent glowing neural pathways, intricate dendritic synapses and luminous translucent cerebral waves"),
        (("heart", "cardio", "vascular", "blood", "circulation", "artery", "vein"),
         "luminous glowing crimson and cobalt organic light streams, translucent flowing vascular waves"),
        (("bone", "skelet", "axial", "appendicular", "joint", "cartilage", "osteon"),
         "sculptural luminous pearlescent mineral lattice architecture and delicate translucent organic filaments"),
        (("muscle", "muscular", "fiber", "sarcomere"),
         "flowing luminous crimson and violet woven organic fiber ribbons with volumetric studio depth"),
        (("cell", "tissue", "mitochond", "membrane", "chemical", "molecule", "dna", "inherit"),
         "translucent bioluminescent microscopic cellular spheres, glowing lipid light rings and soft bokeh"),
        (("respirat", "lung", "bronch", "breath"),
         "airy luminous branching crystal-blue botanical filigree suspended in atmospheric mist"),
        (("immune", "lymph", "endocrine", "hormone", "digest", "urinary", "renal", "metabol", "integument", "reproduct"),
         "luminous translucent biomedical glass-art organic currents and glowing microscopic aurora waves"),
    )
    for keywords, motif in motifs:
        if any(k in t for k in keywords):
            return motif
    return f"cinematic atmospheric macro editorial photography and glowing abstract light forms inspired by {clean_topic}"


def _art_prompt(topic, book_title, theme, variant=0):
    style_mood = (
        "deep midnight navy and royal indigo backdrop, vivid luminous cyan-teal and soft electric violet glow, "
        "rich volumetric lighting, high-contrast modern science magazine cover style"
        if theme == "dark" else
        "soft warm ivory and pale slate editorial backdrop, delicate indigo and emerald watercolor light washes, "
        "bright modern science magazine illustration"
    )
    angles = (
        "dramatic wide widescreen hero composition with luminous focal point on the right half",
        "intricate shallow-depth-of-field macro scientific visualization with glowing filaments",
        "sweeping luminous atmospheric network flowing diagonally across the frame",
    )
    clean_topic = re.sub(r"^Chapter\s+\d+\s*[:.\-]?\s*", "", topic or "", flags=re.I).strip()
    clean_topic = re.sub(r"^\d+\.\d+\s+", "", clean_topic).strip() or book_title or "Academic study"
    motif = _visual_motif(clean_topic)
    return (
        f"{motif}, inspired by {clean_topic}, {style_mood}, {angles[variant % len(angles)]}, "
        "ultra detailed, crisp 4k editorial art, no vase, no pedestal, no text, no letters, no numbers, no words, no labels, no watermark"
    )


def _run_image_gen_worker(job_file):
    """Isolated child-process image generator supporting Z-Image-Turbo, FLUX.2 Klein 4B, and Qwen-Image 2.1."""
    spec = json.loads(Path(job_file).read_text("utf8"))
    os.environ["COMFYUI_SKIP_STARTUP_CHECKS"] = "1"
    comfy_dir = Path(spec["comfy"])
    if str(comfy_dir) not in sys.path:
        sys.path.insert(0, str(comfy_dir))

    try:
        import comfy_aimdo.control
        comfy_aimdo.control.init()
    except Exception:
        pass

    import torch
    import numpy as np
    from PIL import Image
    import comfy.sd
    import comfy.sample
    import comfy.model_management as mm
    import comfy.utils

    items = spec["items"]
    total = len(items)
    arch = spec.get("arch", "qwen_image")
    model_name = spec.get("label", arch)
    steps = int(spec.get("steps", 8))
    cfg_scale = float(spec.get("cfg", 1.0))
    channels = int(spec.get("latent_channels", 16))
    downscale = int(spec.get("downscale", 8))
    clip_type = getattr(comfy.sd.CLIPType, spec.get("clip_type", "LUMINA2"))
    w, h = int(spec.get("width", 1280)), int(spec.get("height", 720))
    neg = "text, letters, numbers, words, labels, watermark, signature, blurry, messy, low quality"

    def emit(done, msg):
        print("VIDEO_ART " + json.dumps(dict(done=done, total=total * 3, status=msg)), flush=True)

    emit(0, f"Loading {model_name} text encoder for {total} artwork(s)…")
    clip = comfy.sd.load_clip(ckpt_paths=[spec["clip"]], clip_type=clip_type)
    neg_cond = clip.encode_from_tokens_scheduled(clip.tokenize(neg if cfg_scale > 1.0 else ""))
    pos_conds = []
    for idx, item in enumerate(items, 1):
        emit(idx, f"Encoding prompt {idx} of {total} ({model_name})")
        pos_conds.append(clip.encode_from_tokens_scheduled(clip.tokenize(item["prompt"])))
    del clip
    mm.unload_all_models()
    mm.soft_empty_cache()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    emit(total, f"Loading {model_name} diffusion model…")
    model = comfy.sd.load_diffusion_model(spec["unet"])
    latents_out = []
    for idx, (item, pos_cond) in enumerate(zip(items, pos_conds), 1):
        emit(total + idx - 1, f"Generating artwork {idx} of {total} with {model_name} ({steps} steps)…")
        latent = torch.zeros([1, channels, h // downscale, w // downscale], device=mm.intermediate_device())
        seed = int(item["seed"])
        noise = comfy.sample.prepare_noise(latent, seed)
        with torch.inference_mode():
            samples = comfy.sample.sample(
                model, noise, steps=steps, cfg=cfg_scale, sampler_name="euler", scheduler="simple",
                positive=pos_cond, negative=neg_cond, latent_image=latent, denoise=1.0,
                disable_noise=False, start_step=None, last_step=None, force_full_denoise=True,
                noise_mask=None, callback=None, disable_pbar=True, seed=seed,
            )
        latents_out.append(samples.cpu())
        del latent, noise, samples
    del model, pos_conds, neg_cond
    mm.unload_all_models()
    mm.soft_empty_cache()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    emit(total * 2, f"Decoding {total} artwork image(s)…")
    vae_sd = comfy.utils.load_torch_file(spec["vae"])
    vae = comfy.sd.VAE(sd=vae_sd)
    del vae_sd
    for idx, (item, samples) in enumerate(zip(items, latents_out), 1):
        with torch.inference_mode():
            img = vae.decode(samples)
        arr = (img[0, :, :, :3].clamp(0, 1).cpu().numpy() * 255.0).astype(np.uint8)
        out_path = Path(item["output"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(".part.png")
        Image.fromarray(arr).save(str(tmp))
        os.replace(tmp, out_path)
        emit(total * 2 + idx, f"Saved artwork {idx} of {total}")
    del vae, latents_out
    mm.unload_all_models()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return 0


def ensure_artworks(topics, book_title, cfg, progress=lambda d, t, m: None, cancelled=lambda: False,
                    custom_prompts=None, seed_offsets=None):
    """Return cached or freshly generated local artworks using the selected or fastest local image model."""
    art_dir = directory(storage.DATA / "video_art")
    chosen = best_image_model(cfg["art_engine"])
    if not chosen:
        if cfg["art_engine"] in {"z_image_turbo", "flux2_klein_4b", "qwen_image"}:
            raise StudioError(
                f"The selected image model ({cfg['art_engine']}) is not installed yet. "
                "Open Models & storage -> Download AI Models to install it, or switch Section artwork to Auto."
            )
        return [None] * len(topics), ["Editorial Canvas"] * len(topics), "Editorial Canvas (CPU)"

    outputs = []
    prompts_used = []
    pending = []
    for idx, topic in enumerate(topics):
        custom = (custom_prompts[idx] if custom_prompts and idx < len(custom_prompts) else "") or ""
        prompt = custom.strip() or _art_prompt(topic, book_title, cfg["theme"], variant=idx)
        offset = int(seed_offsets[idx]) if seed_offsets and idx < len(seed_offsets) else 0
        seed = (int(hashlib.sha256(f"{topic}:{idx}:{cfg['theme']}".encode("utf8")).hexdigest()[:8], 16) + offset * 7919) & 0x7FFFFFFF
        key = hashlib.sha256(
            json.dumps([chosen["arch"], prompt, seed, chosen["steps"], chosen["fingerprint"]]).encode("utf8")
        ).hexdigest()[:20]
        target = safe(art_dir / f"{key}.png")
        outputs.append(str(target))
        prompts_used.append(prompt)
        if not (target.is_file() and target.stat().st_size > 10_000):
            pending.append(dict(prompt=prompt, seed=seed, output=str(target)))

    if not pending:
        return outputs, prompts_used, f"{chosen['label']} (cached)"

    if cancelled():
        raise StudioError("Video generation stopped.")

    job_file = safe(directory(storage.DATA / "temp") / f"image_art_{os.getpid()}.json")
    write(job_file, dict(
        arch=chosen["arch"],
        label=chosen["label"],
        comfy=str(chosen["comfy"]),
        unet=str(chosen["unet"]),
        clip=str(chosen["clip"]),
        vae=str(chosen["vae"]),
        clip_type=chosen["clip_type"],
        latent_channels=chosen["latent_channels"],
        downscale=chosen["downscale"],
        width=1280,
        height=720,
        steps=chosen["steps"],
        cfg=chosen["cfg"],
        items=pending,
    ))
    env = dict(
        os.environ,
        AUDIOBOOK_DATA=str(storage.DATA),
        AUDIOBOOK_MODELS=str(storage.MODELS_DIR),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    script_path = storage.ROOT / "studio" / "video.py"
    if not script_path.is_file():
        script_path = Path(__file__).resolve()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    stderr_log = safe(directory(storage.DATA / "logs") / "image-gen-worker.stderr.log")
    try:
        with stderr_log.open("w", encoding="utf8") as err_fh:
            proc = subprocess.Popen(
                [str(chosen["python"]), "-B", "-u", str(script_path), "--image-gen", str(job_file)],
                env=env, stdout=subprocess.PIPE, stderr=err_fh, text=True, bufsize=1,
                creationflags=flags,
            )
            for line in proc.stdout:
                if cancelled():
                    proc.terminate()
                    raise StudioError("Video generation stopped.")
                line = line.strip()
                if line.startswith("VIDEO_ART "):
                    ev = json.loads(line[10:])
                    progress(ev.get("done", 0), max(1, ev.get("total", 1)), ev.get("status", "Generating artwork…"))
            rc = proc.wait()
            if proc.stdout:
                proc.stdout.close()
            if rc != 0:
                if cfg["art_engine"] == "auto":
                    return [None] * len(topics), prompts_used, "Editorial Canvas (CPU fallback)"
                raise StudioError(f"{chosen['label']} failed to generate artwork. Check logs/image-gen-worker.stderr.log.")
    finally:
        job_file.unlink(missing_ok=True)
    return outputs, prompts_used, chosen["label"]


def _ensure_qt():
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication([])
    return app


def _paint_backdrop(p, w, h, art_path, theme_cfg, dim_alpha=155):
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QColor, QLinearGradient, QPixmap, QRadialGradient

    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0.0, QColor(theme_cfg["bg"]))
    grad.setColorAt(1.0, QColor(theme_cfg["bg2"]))
    p.fillRect(0, 0, w, h, grad)

    if art_path and Path(art_path).is_file():
        pix = QPixmap(str(art_path))
        if not pix.isNull():
            scaled = pix.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            sx = (scaled.width() - w) // 2
            sy = (scaled.height() - h) // 2
            p.drawPixmap(0, 0, scaled, sx, sy, w, h)
            overlay = QColor(theme_cfg["bg"])
            overlay.setAlpha(dim_alpha)
            p.fillRect(0, 0, w, h, overlay)
            return

    # Crisp editorial ambient glow rings for instant CPU fallback
    rg1 = QRadialGradient(w * 0.22, h * 0.25, w * 0.45)
    c1 = QColor(theme_cfg["accent"])
    c1.setAlpha(55)
    rg1.setColorAt(0.0, c1)
    rg1.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.fillRect(0, 0, w, h, rg1)

    rg2 = QRadialGradient(w * 0.82, h * 0.72, w * 0.42)
    c2 = QColor(theme_cfg["mint"])
    c2.setAlpha(38)
    rg2.setColorAt(0.0, c2)
    rg2.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.fillRect(0, 0, w, h, rg2)


def render_thumbnail(out_path, book_title, chapter_title, art_path, cfg, license_info=None):
    """Paint a crisp 1280x720 YouTube thumbnail with high-contrast series branding."""
    _ensure_qt()
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

    w, h = 1280, 720
    theme_cfg = THEMES[cfg["theme"]]
    img = QImage(w, h, QImage.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)

    _paint_backdrop(p, w, h, art_path, theme_cfg, dim_alpha=32 if cfg["theme"] == "dark" else 65)

    # Strong directional readability scrim on left 68% while letting right-side artwork shine
    scrim = QLinearGradient(0, 0, w * 0.88, 0)
    base_col = QColor(theme_cfg["bg"])
    scrim.setColorAt(0.0, QColor(base_col.red(), base_col.green(), base_col.blue(), 238))
    scrim.setColorAt(0.50, QColor(base_col.red(), base_col.green(), base_col.blue(), 192))
    scrim.setColorAt(1.0, QColor(base_col.red(), base_col.green(), base_col.blue(), 20))
    p.fillRect(0, 0, w, h, scrim)

    m = CHAPTER_NUM_RE.match(chapter_title)
    badge_text = f"CHAPTER {m.group(1)}" if m else "AUDIOBOOK"
    display_title = (m.group(2).strip() if m and m.group(2).strip() else chapter_title).strip()

    # Accent vertical bar
    p.fillRect(64, 88, 8, 540, QColor(theme_cfg["accent"]))

    # Chapter pill badge
    pill_rect = QRectF(96, 88, 224, 52)
    pill = QPainterPath()
    pill.addRoundedRect(pill_rect, 26, 26)
    p.fillPath(pill, QColor(theme_cfg["accent"]))
    f_badge = QFont("Segoe UI", 18, QFont.Bold)
    p.setFont(f_badge)
    p.setPen(QColor("#ffffff"))
    p.drawText(pill_rect, Qt.AlignCenter, badge_text)

    # Secondary mint tag
    f_tag = QFont("Segoe UI", 16, QFont.Bold)
    p.setFont(f_tag)
    p.setPen(QColor(theme_cfg["mint"]))
    tag_lbl = "FULL AUDIOBOOK  ·  SYNCED DIAGRAMS" if cfg["sync_figures"] else "FULL LOCAL AUDIOBOOK"
    p.drawText(QRectF(340, 88, 600, 52), Qt.AlignVCenter | Qt.AlignLeft, tag_lbl)

    # Main Chapter Title (large, crisp, wrapped)
    f_title = QFont("Segoe UI", 50, QFont.Bold)
    p.setFont(f_title)
    p.setPen(QColor(theme_cfg["ink"]))
    p.drawText(QRectF(96, 174, 860, 310), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, display_title)

    # Book subtitle
    f_sub = QFont("Segoe UI", 22, QFont.DemiBold)
    p.setFont(f_sub)
    p.setPen(QColor(theme_cfg["muted"]))
    p.drawText(QRectF(96, 495, 860, 48), Qt.AlignLeft | Qt.AlignVCenter, book_title)

    # Footer companion + license pill
    footer_bits = []
    if cfg.get("companion_label"):
        footer_bits.append(f"✦  {cfg['companion_label']}")
    if license_info and license_info.get("short_footer"):
        footer_bits.append(license_info["short_footer"])
    if footer_bits:
        f_foot = QFont("Segoe UI", 15, QFont.DemiBold)
        p.setFont(f_foot)
        p.setPen(QColor(theme_cfg["mint"]))
        p.drawText(QRectF(96, 578, 1080, 44), Qt.AlignLeft | Qt.AlignVCenter, "     ·     ".join(footer_bits))

    p.end()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path), "PNG")
    return out_path


def render_slide(out_path, slide, book_title, chapter_title, cfg, width, height, license_info=None):
    """Paint one crisp 1920x1080 (or 1280x720) study-studio slide PNG."""
    _ensure_qt()
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap

    sx, sy = width / 1920.0, height / 1080.0
    theme_cfg = THEMES[cfg["theme"]]
    img = QImage(width, height, QImage.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)

    is_hero = slide["kind"] == "hero"
    _paint_backdrop(p, width, height, slide.get("art"), theme_cfg,
                    dim_alpha=125 if is_hero else 178)

    # ── Top Studio Header Bar ────────────────────────────────────────────────────
    top_h = int(84 * sy)
    card_rgba = theme_cfg["card_bg"]
    p.fillRect(0, 0, width, top_h, QColor(*card_rgba))

    f_top_book = QFont("Segoe UI")
    f_top_book.setPixelSize(int(22 * sy))
    f_top_book.setBold(True)
    p.setFont(f_top_book)
    p.setPen(QColor(theme_cfg["ink"]))
    elided_ch = p.fontMetrics().elidedText(chapter_title, Qt.ElideRight, int(1020 * sx))
    p.drawText(QRectF(42 * sx, 0, 1040 * sx, top_h - 6 * sy), Qt.AlignLeft | Qt.AlignVCenter, elided_ch)

    # Right section pill
    sec_label = slide.get("section") or book_title
    f_sec = QFont("Segoe UI")
    f_sec.setPixelSize(int(19 * sy))
    f_sec.setBold(True)
    p.setFont(f_sec)
    sec_elided = p.fontMetrics().elidedText(sec_label, Qt.ElideRight, int(680 * sx))
    sec_w = min(int(720 * sx), p.fontMetrics().horizontalAdvance(sec_elided) + int(40 * sx))
    sec_rect = QRectF(width - 42 * sx - sec_w, 18 * sy, sec_w, 44 * sy)
    sec_path = QPainterPath()
    sec_path.addRoundedRect(sec_rect, 22 * sy, 22 * sy)
    pill_fill = QColor(theme_cfg["accent"])
    pill_fill.setAlpha(46 if cfg["theme"] == "dark" else 30)
    p.fillPath(sec_path, pill_fill)
    p.setPen(QPen(QColor(theme_cfg["accent"]), max(1.0, 1.5 * sy)))
    p.drawPath(sec_path)
    p.setPen(QColor(theme_cfg["mint"] if cfg["theme"] == "dark" else theme_cfg["accent"]))
    p.drawText(sec_rect, Qt.AlignCenter, sec_elided)

    # Chapter progress bar along bottom edge of top header
    prog_h = max(3, int(4 * sy))
    p.fillRect(0, top_h - prog_h, width, prog_h, QColor(theme_cfg["accent"]).darker(220))
    frac = max(0.0, min(1.0, float(slide.get("progress", 0.0))))
    p.fillRect(0, top_h - prog_h, int(width * frac), prog_h, QColor(theme_cfg["mint"]))

    # ── Main Visual Stage ────────────────────────────────────────────────────────
    stage_y = int(106 * sy)
    stage_h = int((712 if cfg["live_captions"] else 860) * sy)
    stage_x = int(56 * sx)
    stage_w = width - 2 * stage_x

    if is_hero:
        card_rect = QRectF(stage_x + 80 * sx, stage_y + 52 * sy, stage_w - 160 * sx, stage_h - 104 * sy)
        cp = QPainterPath()
        cp.addRoundedRect(card_rect, 26 * sy, 26 * sy)
        p.fillPath(cp, QColor(*card_rgba))
        p.setPen(QPen(QColor(*theme_cfg["card_border"]), max(1.5, 2 * sy)))
        p.drawPath(cp)

        m = CHAPTER_NUM_RE.match(chapter_title)
        badge_txt = f"CHAPTER {m.group(1)}" if m else "AUDIOBOOK STUDY EDITION"
        main_txt = (m.group(2).strip() if m and m.group(2).strip() else chapter_title).strip()

        f_kicker = QFont("Segoe UI")
        f_kicker.setPixelSize(int(22 * sy))
        f_kicker.setBold(True)
        p.setFont(f_kicker)
        p.setPen(QColor(theme_cfg["mint"]))
        p.drawText(QRectF(card_rect.x() + 64 * sx, card_rect.y() + 56 * sy, card_rect.width() - 128 * sx, 40 * sy),
                   Qt.AlignLeft | Qt.AlignVCenter, f"{badge_txt}   ·   {book_title.upper()}")

        f_hero = QFont("Segoe UI")
        f_hero.setPixelSize(int(64 * sy))
        f_hero.setBold(True)
        p.setFont(f_hero)
        p.setPen(QColor(theme_cfg["ink"]))
        p.drawText(QRectF(card_rect.x() + 64 * sx, card_rect.y() + 116 * sy, card_rect.width() - 128 * sx, 250 * sy),
                   Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, main_txt)

        sub = slide.get("subtitle", "")
        if sub:
            f_sub = QFont("Segoe UI")
            f_sub.setPixelSize(int(24 * sy))
            p.setFont(f_sub)
            p.setPen(QColor(theme_cfg["muted"]))
            p.drawText(QRectF(card_rect.x() + 64 * sx, card_rect.bottom() - 110 * sy, card_rect.width() - 128 * sx, 70 * sy),
                       Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, sub)

    elif slide["kind"] == "figure" and slide.get("figure"):
        fig = slide["figure"]
        card_rect = QRectF(stage_x, stage_y, stage_w, stage_h)
        cp = QPainterPath()
        cp.addRoundedRect(card_rect, 22 * sy, 22 * sy)
        p.fillPath(cp, QColor(*theme_cfg["fig_bg"]))
        p.setPen(QPen(QColor(*theme_cfg["card_border"]), max(1.5, 2 * sy)))
        p.drawPath(cp)

        # Figure pill badge top-left inside figure card
        badge_r = QRectF(card_rect.x() + 26 * sx, card_rect.y() + 18 * sy, 185 * sx, 38 * sy)
        bp = QPainterPath()
        bp.addRoundedRect(badge_r, 19 * sy, 19 * sy)
        p.fillPath(bp, QColor(theme_cfg["accent"]))
        f_b = QFont("Segoe UI")
        f_b.setPixelSize(int(18 * sy))
        f_b.setBold(True)
        p.setFont(f_b)
        p.setPen(QColor("#ffffff"))
        p.drawText(badge_r, Qt.AlignCenter, fig["label"].upper())

        # Page indicator top-right
        f_pg = QFont("Segoe UI")
        f_pg.setPixelSize(int(17 * sy))
        p.setFont(f_pg)
        p.setPen(QColor(theme_cfg["fig_muted"]))
        p.drawText(QRectF(card_rect.right() - 220 * sx, card_rect.y() + 18 * sy, 194 * sx, 38 * sy),
                   Qt.AlignRight | Qt.AlignVCenter, f"PDF Page {fig['page']}")

        # Diagram image centered in the card
        img_box = QRectF(card_rect.x() + 34 * sx, card_rect.y() + 66 * sy,
                         card_rect.width() - 68 * sx, card_rect.height() - 158 * sy)
        pix = QPixmap(fig["image"])
        if not pix.isNull():
            scaled = pix.scaled(int(img_box.width()), int(img_box.height()),
                                Qt.KeepAspectRatio, Qt.SmoothTransformation)
            dx = img_box.x() + (img_box.width() - scaled.width()) / 2.0
            dy = img_box.y() + (img_box.height() - scaled.height()) / 2.0
            p.drawPixmap(int(dx), int(dy), scaled)

        # Figure caption + credit cleanly typeset underneath
        cap_box = QRectF(card_rect.x() + 36 * sx, card_rect.bottom() - 84 * sy,
                         card_rect.width() - 72 * sx, 72 * sy)
        f_cap = QFont("Segoe UI")
        f_cap.setPixelSize(int(19 * sy))
        f_cap.setBold(True)
        p.setFont(f_cap)
        p.setPen(QColor(theme_cfg["fig_ink"]))
        cap_text = fig["title"]
        if fig.get("credit") and fig["credit"].lower() not in cap_text.lower():
            cap_text = f"{cap_text}  ({fig['credit']})"
        p.drawText(cap_box, Qt.AlignCenter | Qt.TextWordWrap, cap_text)

    else:
        # Atmospheric Editorial Section Art Slide
        card_rect = QRectF(stage_x, stage_y, stage_w, stage_h)
        cp = QPainterPath()
        cp.addRoundedRect(card_rect, 22 * sy, 22 * sy)
        p.fillPath(cp, QColor(*card_rgba))
        p.setPen(QPen(QColor(*theme_cfg["card_border"]), max(1.5, 2 * sy)))
        p.drawPath(cp)

        art_x = card_rect.x() + 28 * sx
        art_y = card_rect.y() + 28 * sy
        art_w = card_rect.width() * 0.58
        art_h = card_rect.height() - 56 * sy
        art_rect = QRectF(art_x, art_y, art_w, art_h)
        art_clip = QPainterPath()
        art_clip.addRoundedRect(art_rect, 18 * sy, 18 * sy)
        p.save()
        p.setClipPath(art_clip)
        if slide.get("art") and Path(slide["art"]).is_file():
            pix = QPixmap(slide["art"])
            if not pix.isNull():
                scaled = pix.scaled(int(art_w), int(art_h), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                p.drawPixmap(int(art_x - (scaled.width() - art_w) / 2),
                             int(art_y - (scaled.height() - art_h) / 2), scaled)
        else:
            _paint_backdrop(p, width, height, None, theme_cfg, dim_alpha=0)
        p.restore()
        p.setPen(QPen(QColor(*theme_cfg["card_border"]), max(1.0, 1.5 * sy)))
        p.drawPath(art_clip)

        # Right editorial panel: Section heading & grounded LLM/study takeaway bullets
        txt_x = art_rect.right() + 42 * sx
        txt_w = card_rect.right() - txt_x - 34 * sx
        f_k = QFont("Segoe UI")
        f_k.setPixelSize(int(17 * sy))
        f_k.setBold(True)
        p.setFont(f_k)
        p.setPen(QColor(theme_cfg["mint"]))
        kicker = (f"KEY FOCUS  ·  {slide['focus_title'].upper()}" if slide.get("focus_title") else "NOW STUDYING")
        p.drawText(QRectF(txt_x, art_y + 24 * sy, txt_w, 32 * sy), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(kicker, Qt.ElideRight, int(txt_w)))

        f_s = QFont("Segoe UI")
        f_s.setPixelSize(int(36 * sy))
        f_s.setBold(True)
        p.setFont(f_s)
        p.setPen(QColor(theme_cfg["ink"]))
        p.drawText(QRectF(txt_x, art_y + 66 * sy, txt_w, 160 * sy),
                   Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, sec_label)

        bullets = slide.get("bullets") or []
        if bullets:
            # Subtle divider rule above study notes
            p.fillRect(int(txt_x), int(art_y + 228 * sy), int(min(180 * sx, txt_w)), max(2, int(2 * sy)),
                       QColor(theme_cfg["accent"]))
            f_bl = QFont("Segoe UI")
            f_bl.setPixelSize(int(21 * sy))
            p.setFont(f_bl)
            cur_y = art_y + 250 * sy
            for b_txt in bullets[:3]:
                if cur_y > art_rect.bottom() - 46 * sy:
                    break
                p.setPen(QColor(theme_cfg["mint"]))
                p.drawText(QRectF(txt_x, cur_y, 26 * sx, 34 * sy), Qt.AlignLeft | Qt.AlignTop, "✦")
                p.setPen(QColor(theme_cfg["ink"] if cfg["theme"] == "dark" else theme_cfg["muted"]))
                rect = QRectF(txt_x + 28 * sx, cur_y, txt_w - 28 * sx, 118 * sy)
                br = p.boundingRect(rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, b_txt)
                p.drawText(rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, b_txt)
                cur_y += max(56 * sy, br.height() + 20 * sy)
        elif slide.get("note"):
            f_n = QFont("Segoe UI")
            f_n.setPixelSize(int(22 * sy))
            p.setFont(f_n)
            p.setPen(QColor(theme_cfg["muted"]))
            p.drawText(QRectF(txt_x, art_y + 256 * sy, txt_w, 260 * sy),
                       Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, slide["note"])

    # ── Dedicated Frosted Bottom Reading Bar (for live ASS captions) ─────────────
    if cfg["live_captions"]:
        cap_rect = QRectF(stage_x, int(838 * sy), stage_w, int(166 * sy))
        cap_path = QPainterPath()
        cap_path.addRoundedRect(cap_rect, 18 * sy, 18 * sy)
        p.fillPath(cap_path, QColor(*card_rgba))
        p.setPen(QPen(QColor(*theme_cfg["card_border"]), max(1.0, 1.5 * sy)))
        p.drawPath(cap_path)

    # ── Footer Strip (Companion study link + Attribution + Waveform Zone) ────────
    foot_y = int(1018 * sy)
    foot_h = height - foot_y - int(8 * sy)
    footer_parts = []
    if cfg.get("companion_label"):
        footer_parts.append(f"✦  Study Companion: {cfg['companion_label']}  (link in description)")
    attr_txt = ""
    if cfg.get("attribution") == "auto" and license_info and license_info.get("short_footer"):
        attr_txt = license_info["short_footer"]
    elif cfg.get("attribution") and cfg.get("attribution") != "auto":
        attr_txt = str(cfg["attribution"]).strip()
    if attr_txt:
        footer_parts.append(attr_txt)

    if footer_parts:
        f_f = QFont("Segoe UI")
        f_f.setPixelSize(int(18 * sy))
        f_f.setBold(True)
        p.setFont(f_f)
        p.setPen(QColor(theme_cfg["muted"]))
        max_w = int((1440 if cfg["show_waveform"] else 1800) * sx)
        p.drawText(QRectF(stage_x, foot_y, max_w, foot_h), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText("     ·     ".join(footer_parts), Qt.ElideRight, max_w))

    p.end()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path), "PNG")
    return out_path


def _ass_time(seconds):
    s = max(0.0, float(seconds))
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    sec = s % 60
    return f"{h}:{m:02d}:{sec:05.2f}"


def _escape_ass(text):
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _split_caption_chunks(text, max_words=18):
    words = text.split()
    if len(words) <= max_words:
        return [" ".join(words)]
    chunks = []
    cur = []
    for w in words:
        cur.append(w)
        if len(cur) >= max_words or (len(cur) >= 10 and w.endswith((".", "?", "!", ";", ":"))):
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        if chunks and len(cur) <= 4:
            chunks[-1] += " " + " ".join(cur)
        else:
            chunks.append(" ".join(cur))
    return chunks


def write_ass_subtitles(queue, record, ass_path, cfg, width, height, max_seconds=None):
    """Write crisp styled ASS live captions locked cleanly inside the bottom reading bar."""
    theme_cfg = THEMES[cfg["theme"]]
    rate = record["rate"]
    font_size = int(round(36 * (height / 1080.0)))
    margin_lr = int(round(98 * (width / 1920.0)))
    # Alignment 2 (bottom-center); MarginV centers 1-2 caption lines cleanly inside y=838..1004 bar.
    margin_v = int(round(132 * (height / 1080.0)))

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Studio,Segoe UI,{font_size},{theme_cfg['caption_primary']},&H000000FF,"
        f"{theme_cfg['caption_outline']},&H00000000,0,0,0,0,100,100,0,0,1,1.5,0,2,"
        f"{margin_lr},{margin_lr},{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    lines = list(header)
    for (_, text, _, _, _), entry in zip(queue, record["timeline"]):
        t0 = entry["start"] / rate
        dur = max(0.35, entry["audio_frames"] / rate)
        if max_seconds is not None and t0 >= max_seconds:
            break
        chunks = _split_caption_chunks(" ".join(text.split()))
        weights = [max(4, len(c)) for c in chunks]
        total_w = sum(weights)
        cur = t0
        for chunk, w_len in zip(chunks, weights):
            span = dur * (w_len / total_w)
            t1 = min(cur + span, max_seconds) if max_seconds is not None else (cur + span)
            if t1 - cur >= 0.15:
                lines.append(f"Dialogue: 0,{_ass_time(cur)},{_ass_time(t1)},Studio,,0,0,0,,{_escape_ass(chunk)}")
            cur = t1
    ass_path = Path(ass_path)
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.write_text("\n".join(lines) + "\n", encoding="utf8")
    return ass_path


def _fmt_yt_timestamp(seconds):
    total = max(0, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def build_slide_plan(chapter, record, queue, figures, marks, total_duration, artworks, book_title,
                     music_info=None, director_plans=None):
    """Build deterministic millisecond-synced visual slide timeline enriched with LLM Director study notes."""
    rate = record["rate"]
    sec_points = [(s / rate, title) for s, title in marks] if marks else [(0.0, chapter["title"])]
    if not sec_points or sec_points[0][0] > 0.5:
        sec_points.insert(0, (0.0, chapter["title"]))

    plans = list(director_plans or [])

    def plan_at(t):
        if not plans:
            current_idx, current_title = 0, sec_points[0][1]
            for idx, (st, title) in enumerate(sec_points):
                if st <= t + 0.25:
                    current_idx, current_title = idx, title
            return current_idx, current_title, "", []
        chosen = plans[0]
        for pl in plans:
            if pl["start"] <= t + 0.25:
                chosen = pl
        return chosen["slot"], chosen["section"], chosen.get("focus_title", ""), chosen.get("study_bullets", [])

    def art_for(slot_idx):
        if not artworks:
            return None
        return artworks[slot_idx % len(artworks)]

    subtitle_bits = [book_title]
    if music_info and music_info.get("mood"):
        subtitle_bits.append(f"Music: {music_info['mood']} ({music_info.get('balance', 'Balanced')})")
    if figures:
        subtitle_bits.append(f"{len(figures)} synced textbook diagrams")

    s0_idx, s0_sec, s0_focus, s0_bullets = plan_at(0.0)
    events = [
        (0.0, dict(kind="hero", section=chapter["title"], art=art_for(0),
                   subtitle="   ·   ".join(subtitle_bits))),
        (min(6.0, total_duration * 0.25), dict(
            kind="section", section=s0_sec, art=art_for(s0_idx),
            focus_title=s0_focus, bullets=s0_bullets,
            note="Listen along with live synced captions and textbook diagrams.",
        )),
    ]

    if plans:
        for pl in plans[1:]:
            events.append((pl["start"], dict(
                kind="section", section=pl["section"], art=art_for(pl["slot"]),
                focus_title=pl.get("focus_title", ""), bullets=pl.get("study_bullets", []),
                note=f"Studying {pl['section']}.",
            )))
    else:
        for idx, (st, title) in enumerate(sec_points[1:], 1):
            events.append((st, dict(kind="section", section=title, art=art_for(idx),
                                    note=f"Section {idx} of {max(1, len(sec_points) - 1)} in {chapter['title']}.")))

    # Insert synced figure slides right when the narrator references Figure X.Y!
    if figures:
        for (_, text, pages, _, _), entry in zip(queue, record["timeline"]):
            t = entry["start"] / rate
            refs = FIGURE_REF_RE.findall(text)
            for ref in refs:
                if ref in figures:
                    slot_idx, sec_title, focus_t, bullets = plan_at(t)
                    events.append((max(6.0, t), dict(kind="figure", section=sec_title,
                                                     art=art_for(slot_idx), figure=figures[ref])))
                    # Return cleanly to section backdrop + study notes after ~75s if no newer event occurred
                    events.append((t + 75.0, dict(
                        kind="section", section=sec_title, art=art_for(slot_idx),
                        focus_title=focus_t, bullets=bullets,
                        note=f"Continuing {sec_title}.",
                    )))
                    break

    events.sort(key=lambda pair: pair[0])

    # Coalesce events closer than 4.0 seconds (keeping later non-return event) and clamp to duration
    slides = []
    for t, payload in events:
        if t >= total_duration - 0.5:
            continue
        if slides and (t - slides[-1]["start"]) < 4.0:
            if payload["kind"] == "figure" or slides[-1]["payload"]["kind"] != "figure":
                slides[-1]["payload"] = payload
            continue
        # Avoid back-to-back identical figure or identical section slide
        if slides:
            prev = slides[-1]["payload"]
            if (prev["kind"] == payload["kind"] == "figure"
                    and prev["figure"]["id"] == payload["figure"]["id"]):
                continue
            if (prev["kind"] == payload["kind"] == "section"
                    and prev["section"] == payload["section"] and prev.get("art") == payload.get("art")):
                continue
        slides.append(dict(start=t, payload=payload))

    out = []
    for idx, item in enumerate(slides):
        start = item["start"]
        end = slides[idx + 1]["start"] if idx + 1 < len(slides) else total_duration
        dur = max(0.25, end - start)
        pl = dict(item["payload"])
        pl["start"] = start
        pl["duration"] = dur
        pl["progress"] = min(1.0, start / max(1.0, total_duration))
        out.append(pl)
    return out


def write_youtube_metadata(out_txt, book_title, chapter_title, marks, rate, cfg, license_info=None, voice_label="", music_info=None):
    """Write a ready-to-paste YouTube title, chapter timestamps, companion link, and license notice."""
    title_line = f"{book_title} — {chapter_title} (Full Audiobook)"
    if len(title_line) > 98:
        title_line = f"{chapter_title} — {book_title} Audiobook"[:98]

    lines = [
        "=== SUGGESTED YOUTUBE TITLE ===",
        title_line,
        "",
        "=== COPY-PASTE YOUTUBE DESCRIPTION ===",
        f"Full local audiobook edition of {chapter_title} from {book_title}"
        + (" with synced textbook diagrams and live captions." if cfg["sync_figures"] else "."),
        "",
    ]
    if cfg.get("companion_label") or cfg.get("companion_url"):
        lines.append("Interactive Study Companion:")
        if cfg.get("companion_label") and cfg.get("companion_url"):
            lines.append(f"  {cfg['companion_label']}: {cfg['companion_url']}")
        else:
            lines.append(f"  {cfg.get('companion_url') or cfg.get('companion_label')}")
        lines.append("")

    sec_points = [(s / rate, lbl) for s, lbl in marks] if marks else [(0.0, chapter_title)]
    if sec_points[0][0] > 0.5:
        sec_points.insert(0, (0.0, chapter_title))
    lines.append("Chapters:")
    for st, lbl in sec_points:
        lines.append(f"{_fmt_yt_timestamp(st)} {lbl}")
    lines.append("")

    prod = []
    if voice_label:
        prod.append(f"Narrator: {voice_label}")
    if music_info and music_info.get("mood"):
        prod.append(f"Background Music: {music_info['mood']} ({music_info.get('balance', 'Balanced')})")
    prod.append("Produced 100% locally with AudiobookFromPDF (open-source local AI studio).")
    lines.extend(prod)
    lines.append("")

    if cfg.get("attribution") == "auto" and license_info and license_info.get("full_credit"):
        lines.append("Attribution & License:")
        lines.append(license_info["full_credit"])
    elif cfg.get("attribution") and cfg.get("attribution") != "auto":
        lines.append("Attribution & License:")
        lines.append(str(cfg["attribution"]).strip())

    lines.extend([
        "",
        "=== UPLOAD CHECKLIST ===",
        "1. Upload the generated .mp4 video and Thumbnail.png in YouTube Studio.",
        "2. Upload the matching .vtt or .srt file under Subtitles for searchable captions.",
        "3. Paste the Chapters block above into the Description so clickable timeline chapters appear.",
    ])
    if license_info and license_info.get("is_noncommercial"):
        lines.append("4. IMPORTANT (CC BY-NC-SA): Keep YouTube monetization OFF for this non-commercial textbook adaptation.")

    out_txt = Path(out_txt)
    out_txt.write_text("\n".join(lines) + "\n", encoding="utf8")
    return out_txt


def _ff_escape_filter_path(path):
    """Escape a Windows path for FFmpeg's libass filter option."""
    p = Path(path).resolve().as_posix()
    return p.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def _encode_video(concat_file, audio_mp3, ass_path, out_mp4, cfg, width, height, total_duration,
                  progress=lambda d, t, m: None, cancelled=lambda: False):
    from imageio_ffmpeg import get_ffmpeg_exe
    ff = get_ffmpeg_exe()
    tmp_mp4 = safe(Path(out_mp4).with_suffix(".part.mp4"))
    theme_cfg = THEMES[cfg["theme"]]
    fps = int(cfg["fps"])

    filters = [f"[0:v]fps={fps},format=yuv420p[base]"]
    cur = "[base]"
    if cfg["live_captions"] and ass_path and Path(ass_path).is_file():
        esc = _ff_escape_filter_path(ass_path)
        filters.append(f"{cur}ass='{esc}'[captioned]")
        cur = "[captioned]"
    if cfg["show_waveform"]:
        ww, wh = int(round(310 * width / 1920.0)), int(round(42 * height / 1080.0))
        wx = width - int(round(56 * width / 1920.0)) - ww
        wy = height - int(round(12 * height / 1080.0)) - wh
        filters.append(
            f"[1:a]showwaves=s={ww}x{wh}:mode=cline:rate={fps}:colors={theme_cfg['wave_colors']}[wave];"
            f"{cur}[wave]overlay={wx}:{wy}:shortest=1[vout]"
        )
        cur = "[vout]"

    cmd = [
        ff, "-y", "-hide_banner", "-nostdin",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-i", str(audio_mp3),
        "-filter_complex", ";".join(filters),
        "-map", cur, "-map", "1:a:0",
        "-t", f"{total_duration:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        "-progress", "pipe:1", "-nostats",
        str(tmp_mp4),
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    stderr_log = safe(directory(storage.DATA / "logs") / "video-encode.stderr.log")
    total_us = max(1, int(total_duration * 1_000_000))
    try:
        with stderr_log.open("w", encoding="utf8") as err_fh:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=err_fh, text=True, bufsize=1,
                creationflags=flags,
            )
            last_pct = -1
            for line in proc.stdout:
                if cancelled():
                    proc.terminate()
                    proc.wait(timeout=10)
                    raise StudioError("YouTube video export stopped.")
                if line.startswith("out_time_us="):
                    try:
                        us = int(line.split("=", 1)[1].strip())
                        pct = max(0, min(99, int(100 * us / total_us)))
                        if pct != last_pct:
                            progress(pct, 100, f"Encoding 1080p YouTube video  ·  {pct}%")
                            last_pct = pct
                    except ValueError:
                        pass
            rc = proc.wait()
            if proc.stdout:
                proc.stdout.close()
            if rc != 0:
                tail = stderr_log.read_text("utf8", errors="replace")[-500:]
                raise StudioError(f"FFmpeg video encoding failed. See logs/video-encode.stderr.log. ({tail.splitlines()[-1] if tail else ''})")
        os.replace(tmp_mp4, out_mp4)
    finally:
        tmp_mp4.unlink(missing_ok=True)
    return out_mp4


def generate_youtube_video(root, book, prefs, edition, progress=lambda d, t, m: None,
                           cancelled=lambda: False, preview_seconds=None):
    """Build 1080p YouTube MP4(s), Thumbnail PNG(s), YouTube.txt, and automated QA Report."""
    import audio
    import director
    import mixing

    if not re.fullmatch("[0-9a-f]{12}", edition or ""):
        raise StudioError("Create an audiobook export first before generating a YouTube video.")
    folder = safe(root / "exports" / edition)
    plan = read(folder / "plan.json")
    index = read(folder / "index.json")
    cfg = defaults(prefs)
    width, height = (1920, 1080) if cfg["resolution"] == "1080p" else (1280, 720)
    capacity(folder, 512 * 1024**2)

    src_info = read(root / "source.json", {})
    pdf_path = src_info.get("pdf") or cfg.get("source_pdf") or book.get("source") or ""
    license_info = detect_license(pdf_path) if cfg["attribution"] == "auto" else {}
    staging = directory(folder / "video_staging")
    work = plan.get("work") or []
    voice_label = plan.get("voice", "")
    if voice_label.startswith("qwen:"):
        voice_label = f"{voice_label.split(':', 1)[1]} (Qwen3-TTS 1.7B)"
    music_info = plan.get("music")
    book_title = plan.get("title") or book.get("title") or "Audiobook"

    outputs = []
    art_engine_used = "Editorial Canvas (CPU)"
    director_used = "Rule-based planner"
    for track_num, record in enumerate(index, 1):
        if cancelled():
            raise StudioError("YouTube video export stopped.")
        ch_idx = record["chapter"]
        chapter = book["chapters"][ch_idx]
        ch_title = record["title"]
        mp3_path = safe(folder / record["file"])
        if not mp3_path.is_file():
            raise StudioError(f"Missing exported chapter audio: {record['file']}")
        queue = work[track_num - 1][2] if track_num - 1 < len(work) else []
        marks = audio.section_marks(chapter, record["timeline"]) if book.get("structured") else []

        # Estimate exact chapter audio duration from timeline + intro/outro
        rate = record["rate"]
        tl = record["timeline"]
        end_frame = (tl[-1]["start"] + tl[-1]["frames"] + record.get("outro_frames", 0)) if tl else rate * 10
        full_dur = max(1.0, end_frame / rate)
        target_dur = min(full_dur, float(preview_seconds)) if preview_seconds else full_dur

        # 1. Extract real labeled figures directly from the PDF (if enabled)
        figures = {}
        if cfg["sync_figures"] and pdf_path and Path(pdf_path).is_file():
            progress(4, 100, f"Extracting textbook diagrams for {ch_title}…")
            pages = [r["page"] for r in chapter["rows"]]
            if pages:
                figures = extract_chapter_figures(pdf_path, min(pages), max(pages), staging / f"figs_{track_num:03}")

        # 2. LLM Visual Storyboard Director (plans concept art prompts + study-note bullets from transcript)
        active_model = best_image_model(cfg["art_engine"])
        max_art = active_model["max_art"] if active_model else 3
        plan_res = director.plan_chapter_visuals(
            book["title"], ch_title, marks, queue, record,
            theme=cfg["theme"], use_llm=bool(cfg.get("llm_director", True)),
            max_segments=max_art,
            progress=lambda d, t, m: progress(min(14, 6 + int(8 * d / max(1, t))), 100, m),
            cancelled=cancelled,
        )
        director_used = plan_res["label"]
        d_plans = plan_res["plans"]
        sec_titles = [pl["section"] for pl in d_plans] or [ch_title]
        custom_prompts = [pl.get("art_prompt", "") for pl in d_plans]
        seed_offsets = [0] * len(sec_titles)

        # 3. Generate local artwork batch (isolated GPU subprocess -> 0 MB VRAM after exit)
        artworks, prompts_used, art_engine_used = ensure_artworks(
            sec_titles, book["title"], cfg,
            progress=lambda d, t, m: progress(min(26, 15 + int(11 * d / max(1, t))), 100, m),
            cancelled=cancelled,
            custom_prompts=custom_prompts,
            seed_offsets=seed_offsets,
        )

        # 4. Automatic Visual QA Gate + Self-Healing Regeneration (up to 2 automatic retries on failed images!)
        art_qa = []
        retried_art_count = 0
        if cfg.get("auto_qa", True):
            for retry_round in range(3):
                art_entries = [
                    dict(index=i, image=artworks[i], topic=sec_titles[i], prompt=prompts_used[i])
                    for i in range(len(artworks))
                ]
                art_qa = director.inspect_artworks_qa(
                    art_entries, theme=cfg["theme"], use_vlm=bool(cfg.get("llm_director", True)),
                    progress=lambda d, t, m: progress(min(33, 27 + int(6 * d / max(1, t))), 100, m),
                    cancelled=cancelled,
                )
                failed = [r for r in art_qa if not r.get("passed")]
                if not failed or retry_round >= 2 or not active_model:
                    break
                for r in failed:
                    i = r["index"]
                    if r.get("fix_prompt"):
                        custom_prompts[i] = r["fix_prompt"]
                    seed_offsets[i] += 1
                    retried_art_count += 1
                progress(31, 100, f"Auto-QA regenerating {len(failed)} artwork(s) with refined prompt…")
                artworks, prompts_used, art_engine_used = ensure_artworks(
                    sec_titles, book["title"], cfg,
                    progress=lambda d, t, m: progress(31, 100, m),
                    cancelled=cancelled,
                    custom_prompts=custom_prompts,
                    seed_offsets=seed_offsets,
                )

        # 5. Paint high-impact YouTube Thumbnail (1280x720)
        stem = mp3_path.stem
        suffix = " - Preview" if preview_seconds else ""
        thumb_path = safe(folder / f"{stem} - Thumbnail.png")
        progress(35, 100, "Painting YouTube thumbnail…")
        render_thumbnail(thumb_path, book["title"], ch_title, artworks[0] if artworks else None, cfg, license_info)

        # 6. Build synced slide timeline & paint slide PNGs (with LLM study bullets + synced PDF diagrams)
        progress(38, 100, "Building synced slide & diagram timeline…")
        slides = build_slide_plan(
            chapter, record, queue, figures, marks, target_dur, artworks, book["title"],
            music_info=music_info, director_plans=d_plans,
        )
        slides_dir = directory(staging / f"slides_{track_num:03}")
        concat_lines = []
        for s_idx, slide in enumerate(slides):
            if cancelled():
                raise StudioError("YouTube video export stopped.")
            png = safe(slides_dir / f"slide_{s_idx:04d}.png")
            render_slide(png, slide, book["title"], ch_title, cfg, width, height, license_info)
            concat_lines.append(f"file '{png.as_posix()}'")
            concat_lines.append(f"duration {slide['duration']:.4f}")
        if slides:
            concat_lines.append(f"file '{(slides_dir / f'slide_{len(slides) - 1:04d}.png').as_posix()}'")
        concat_file = safe(staging / f"slides_{track_num:03}.ffconcat")
        concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf8")

        # 7. Write styled ASS synced live captions
        ass_path = None
        if cfg["live_captions"] and queue:
            progress(42, 100, "Generating synced live captions…")
            ass_path = write_ass_subtitles(queue, record, staging / f"captions_{track_num:03}.ass",
                                           cfg, width, height, max_seconds=target_dur)

        # 8. Encode 1080p MP4 via FFmpeg
        out_mp4 = safe(folder / f"{stem}{suffix}.mp4")
        t_enc = perf_counter()
        _encode_video(
            concat_file, mp3_path, ass_path, out_mp4, cfg, width, height, target_dur,
            progress=lambda d, t, m: progress(44 + int(50 * d / max(1, t)), 100, m),
            cancelled=cancelled,
        )
        enc_sec = perf_counter() - t_enc

        # 9. Write ready-to-paste YouTube description, timestamps & attribution
        yt_txt = safe(folder / f"{stem} - YouTube.txt")
        write_youtube_metadata(yt_txt, book["title"], ch_title, marks, rate, cfg,
                               license_info=license_info, voice_label=voice_label, music_info=music_info)

        # Save lightweight asset manifest so YouTube AI Copywriter & Thumbnail Lab can reuse exact figures & artworks
        sample_fig_dst = ""
        if figures:
            fig_items = list(figures.items())
            fid, fmeta = fig_items[min(len(fig_items) - 1, 1 if len(fig_items) > 1 else 0)]
            if Path(fmeta["image"]).is_file():
                thumb_assets = directory(folder / "thumbnails")
                dst = safe(thumb_assets / f"figure_{fid.replace('.', '_')}.png")
                dst.write_bytes(Path(fmeta["image"]).read_bytes())
                sample_fig_dst = str(dst)
        write(safe(folder / f"{stem} - Video-Assets.json"), dict(
            book_title=book["title"],
            chapter_title=ch_title,
            artworks=[str(a) for a in artworks if a],
            figures_count=len(figures),
            sample_figure=sample_fig_dst,
            sample_figure_title=(list(figures.values())[min(len(figures) - 1, 1 if len(figures) > 1 else 0)].get("title", "") if figures else ""),
            sections=[pl["section"] for pl in d_plans],
            study_bullets=[b for pl in d_plans for b in (pl.get("study_bullets") or [])],
            duration=round(target_dur, 1),
        ))

        # 10. Post-encode Automated Full QA Audit (A/V sync, loudness, thumbnail, diagrams, chapters, attribution)
        qa_summary = None
        qa_txt_path = None
        if cfg.get("auto_qa", True):
            progress(96, 100, "Running automated final QA audit (A/V sync, loudness, chapters, attribution)…")
            qa_summary = director.run_final_qa_audit(
                out_mp4, thumb_path, yt_txt, slides, figures, art_qa, marks, rate,
                target_dur, cfg, license_info=license_info, retried_art_count=retried_art_count,
            )
            qa_txt_path, _ = director.write_qa_report(folder, f"{stem}{suffix}", qa_summary)

        outputs.append(dict(
            mp4=str(out_mp4),
            thumbnail=str(thumb_path),
            youtube_txt=str(yt_txt),
            qa_report=str(qa_txt_path) if qa_txt_path else "",
            qa_overall=qa_summary["overall"] if qa_summary else "SKIPPED",
            qa_passed=qa_summary["passed_count"] if qa_summary else 0,
            qa_total=qa_summary["total_checks"] if qa_summary else 0,
            slides=len(slides),
            figures=len(figures),
            retried_art=retried_art_count,
            duration=round(target_dur, 1),
            encode_seconds=round(enc_sec, 1),
        ))
        if preview_seconds:
            break

    # Optionally mirror video deliverables to the user's export copy folder
    copy_dest = (prefs.get("export") or {}).get("copy_to", "") if isinstance(prefs, dict) else ""
    if copy_dest and Path(copy_dest).is_dir() and not preview_seconds:
        import shutil
        sub = Path(copy_dest) / audio.filename(book_title)
        sub.mkdir(parents=True, exist_ok=True)
        for v in outputs:
            for key_name in ("mp4", "thumbnail", "youtube_txt", "qa_report"):
                if v.get(key_name) and Path(v[key_name]).is_file():
                    shutil.copy2(Path(v[key_name]), sub / Path(v[key_name]).name)

    qa_badge = f"QA {outputs[0]['qa_overall']} ({outputs[0]['qa_passed']}/{outputs[0]['qa_total']})" if outputs else ""
    progress(100, 100, f"YouTube video, thumbnail, and chapters ready! {qa_badge}".strip())
    return dict(
        path=outputs[0]["mp4"],
        folder=str(folder),
        videos=outputs,
        art_engine=art_engine_used,
        director=director_used,
        qa_overall=outputs[0]["qa_overall"] if outputs else "SKIPPED",
        qa_passed=outputs[0]["qa_passed"] if outputs else 0,
        qa_total=outputs[0]["qa_total"] if outputs else 0,
        preview=bool(preview_seconds),
        total_figures=sum(v["figures"] for v in outputs),
        total_slides=sum(v["slides"] for v in outputs),
    )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in {"--image-gen", "--qwen-image"}:
        sys.exit(_run_image_gen_worker(sys.argv[2]))

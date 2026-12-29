"""Local AI YouTube Publishing Metadata Copywriter & Compliance Packager.

Combines Qwen3-VL 4B SEO copywriting with strict YouTube Data API v3 limits
(100-char title, 5,000-char description, 500-char combined tags, 0:00 chapters)
and locked OpenStax / Creative Commons attribution guardrails.
"""
from pathlib import Path
import re

import director
import storage
from storage import read, safe, write
import thumbnail_lab
import video


def _fmt_dur_human(seconds):
    s = max(0, int(round(seconds)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h} hr {m} min"
    return f"{m} min {sec} sec"


def _sanitize_title(text, fallback):
    clean = " ".join(str(text or "").replace("<", "").replace(">", "").split()).strip()
    if not clean:
        clean = " ".join(str(fallback or "Audiobook Chapter").split())
    if len(clean) > 100:
        clean = clean[:97].rsplit(" ", 1)[0].rstrip(" ·|-:") + "…"
    return clean[:100]


def _sanitize_tags(raw_tags, book_title, chapter_title):
    """Sanitize and trim YouTube tags to strictly fit within YouTube's 500-char combined ceiling."""
    base = list(raw_tags or []) + [
        "audiobook", "study audiobook", book_title, chapter_title, "synced diagrams",
    ]
    cleaned = []
    seen = set()
    total_chars = 0
    for item in base:
        t = " ".join(re.sub(r"[<>#,\"']", "", str(item or "")).split()).strip()
        if not t or len(t) < 2 or len(t) > 48:
            continue
        low = t.lower()
        if low in seen:
            continue
        # YouTube counts quotes + comma overhead for multi-word tags
        cost = len(t) + (3 if " " in t else 1)
        if total_chars + cost > 470:
            break
        seen.add(low)
        cleaned.append(t)
        total_chars += cost
    return cleaned


def _sanitize_hashtags(raw_tags):
    out = []
    seen = set()
    for item in raw_tags or []:
        w = re.sub(r"[^A-Za-z0-9]", "", str(item or "").lstrip("#"))
        if not w or len(w) < 3 or w.lower() in seen:
            continue
        seen.add(w.lower())
        out.append("#" + w[:28])
        if len(out) >= 5:
            break
    return out or ["#Audiobook", "#StudyWithMe", "#Education"]


def _compose_description(
    book_title, chapter_title, hook, learning_points, chapters_lines,
    companion_label, companion_url, hashtags, license_info, custom_attribution="",
    narrator_note="",
):
    """Build a YouTube-ready description (<= 5,000 chars) with mandatory CC attribution locked in."""
    blocks = []
    if hook:
        blocks.append(hook.strip())

    # Companion study CTA right above the fold!
    if companion_url:
        cta_label = companion_label or "Interactive Study Companion"
        blocks.append(f"Study alongside this chapter in {cta_label}:\n{companion_url}")

    if learning_points:
        lp = ["What you'll learn in this chapter:"] + [f"• {pt}" for pt in learning_points[:5]]
        blocks.append("\n".join(lp))

    if chapters_lines:
        blocks.append("Chapters:\n" + "\n".join(chapters_lines))

    # Mandatory license & attribution block (locked against truncation!)
    attr_lines = []
    if custom_attribution and custom_attribution != "auto":
        attr_lines.append(custom_attribution.strip())
    elif license_info and (license_info.get("full_credit") or license_info.get("attribution")):
        attr_lines.append((license_info.get("full_credit") or license_info.get("attribution")).strip())
    if license_info and license_info.get("is_noncommercial"):
        attr_lines.append("Shared free for non-commercial educational study under Creative Commons (non-commercial).")
    if narrator_note:
        attr_lines.append(narrator_note)
    if hashtags:
        attr_lines.append(" ".join(hashtags))
    locked_footer = "\n\n".join(attr_lines).strip()

    body = "\n\n".join(blocks).strip()
    max_body = max(400, 4950 - len(locked_footer) - 4)
    if len(body) > max_body:
        body = body[:max_body - 1].rsplit("\n", 1)[0] + "…"
    return (f"{body}\n\n{locked_footer}".strip() if locked_footer else body)[:5000]


def _extract_chapters_from_yt_txt(yt_txt_path):
    p = Path(yt_txt_path) if yt_txt_path else None
    if not p or not p.is_file():
        return []
    lines = p.read_text("utf8", errors="replace").splitlines()
    out = []
    in_chap = False
    for line in lines:
        s = line.strip()
        if s.lower().startswith("chapters:"):
            in_chap = True
            continue
        if in_chap:
            if not s:
                if out:
                    break
                continue
            if re.match(r"^\d+:\d{2}(?::\d{2})?\s+", s):
                out.append(s)
            elif out:
                break
    return out


def _latest_director_bullets(book_title, chapter_title):
    """Pull cached LLM study bullets & artworks if already generated for this chapter."""
    plan_dir = storage.DATA / "video_plans"
    if not plan_dir.is_dir():
        return [], []
    bullets = []
    sections = []
    for f in sorted(plan_dir.glob("plan_*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:10]:
        data = read(f, {})
        plans = data.get("plans") or []
        if not plans:
            continue
        if any(chapter_title.lower()[:20] in str(p.get("section", "")).lower() for p in plans) or len(plans) >= 2:
            for p in plans:
                if p.get("section"):
                    sections.append(p["section"])
                for b in p.get("study_bullets") or []:
                    bullets.append(b)
            break
    return sections, bullets


def list_export_mp4s(root, edition):
    """Return all non-preview rendered chapter MP4s in an edition folder (in track order)."""
    exp_dir = safe(Path(root) / "exports" / edition)
    mp4s = [p for p in sorted(exp_dir.glob("*.mp4")) if not p.stem.endswith(" - Preview")]
    if not mp4s:
        mp4s = sorted(exp_dir.glob("*.mp4"))
    return mp4s


def _discover_export_artifacts(root, edition, mp4_path=None):
    """Locate the finished MP4, SRT, YouTube.txt, QA-Report, extracted figures, and artworks for one chapter track."""
    exp_dir = safe(Path(root) / "exports" / edition)
    if mp4_path:
        mp4 = Path(mp4_path)
    else:
        mp4s = list_export_mp4s(root, edition)
        if not mp4s:
            raise storage.StudioError("No rendered YouTube MP4 found for this export yet. Create the YouTube video first.")
        mp4 = mp4s[0]
    if not mp4.is_file():
        raise storage.StudioError(f"Rendered MP4 file not found: {mp4.name}")
    stem = mp4.stem
    yt_txt = exp_dir / f"{stem} - YouTube.txt"
    qa_json = exp_dir / f"{stem} - QA-Report.json"
    qa_txt = exp_dir / f"{stem} - QA-Report.txt"
    # Match the exact track's .srt (never another chapter's captions!)
    exact_srt = exp_dir / f"{stem}.srt"
    if not exact_srt.is_file():
        clean_stem = stem[:-10] if stem.endswith(" - Preview") else stem
        exact_srt = exp_dir / f"{clean_stem}.srt"
    srt_path = exact_srt if exact_srt.is_file() else None

    # 1. Prefer Video-Assets.json written by video.py when present
    assets_file = exp_dir / f"{stem} - Video-Assets.json"
    assets_manifest = read(assets_file, {}) if assets_file.is_file() else {}
    artworks = [a for a in (assets_manifest.get("artworks") or []) if a and Path(a).is_file()]
    if not artworks:
        art_dir = exp_dir / "video_art"
        if art_dir.is_dir():
            artworks = [str(a) for a in sorted(art_dir.glob("art_*.png"))]
    if not artworks:
        art_cache = storage.DATA / "video_art"
        if art_cache.is_dir():
            recent = sorted(art_cache.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:6]
            # Order chronologically so Slot 1 (chapter hero art) comes first, not Slot 6 (review)!
            recent.sort(key=lambda p: p.stat().st_mtime)
            artworks = [str(a) for a in recent]

    track_m = re.match(r"^(\d{3})\s*-\s*", stem)
    track_tag = track_m.group(1) if track_m else "001"
    figures = {}
    if assets_manifest.get("sample_figure") and Path(assets_manifest["sample_figure"]).is_file():
        sf = Path(assets_manifest["sample_figure"])
        fm = re.match(r"(?:figure|fig)_(.+)", sf.stem, re.I)
        sf_id = fm.group(1).replace("_", ".") if fm else "1"
        figures[sf_id] = dict(image=str(sf), title=assets_manifest.get("sample_figure_title", "Synced Diagram"))
    for fig_dir in (exp_dir / "video_figures", storage.DATA / "temp" / f"video_{edition}" / f"figs_{track_tag}"):
        if fig_dir.is_dir():
            for fp in sorted(fig_dir.glob("fig_*.png")):
                m = re.match(r"fig_(.+)", fp.stem)
                if m:
                    fid = m.group(1).replace("_", ".")
                    figures[fid] = dict(image=str(fp), title=f"Figure {fid}")
            if figures:
                break

    return dict(
        exp_dir=exp_dir, mp4=mp4, stem=stem, yt_txt=yt_txt,
        qa_json=qa_json, qa_txt=qa_txt, srt=srt_path,
        artworks=artworks, figures=figures, assets_manifest=assets_manifest,
    )


def build_publish_package(
    root, book, prefs, edition, progress=lambda d, t, m: None, cancelled=lambda: False,
    regenerate_thumbnails=True, mp4_path=None,
):
    """Generate the complete AI YouTube publishing package (Titles, Description, Tags, Playlist, & 4 Vision-Ranked Thumbnails)."""
    cfg = video.defaults(prefs)
    artifacts = _discover_export_artifacts(root, edition, mp4_path=mp4_path)
    exp_dir = artifacts["exp_dir"]
    stem = artifacts["stem"]

    # Determine chapter title & clean book title (stripping duplicated " — Chapter ..." suffix)
    chapter_title = re.sub(r"^\d{3}\s*-\s*", "", stem).strip()
    raw_book_title = (prefs.get("export") or {}).get("title") or book.get("title") or "Audiobook"
    book_title = re.split(r"\s+[—–-]\s+Chapter\b", raw_book_title, maxsplit=1, flags=re.I)[0].strip() or raw_book_title

    pdf_src = storage.read(Path(root) / "source.json", {}).get("pdf") or cfg.get("source_pdf")
    license_info = video.detect_license(pdf_src) if pdf_src else {}
    chapters_lines = _extract_chapters_from_yt_txt(artifacts["yt_txt"])
    sections = [re.sub(r"^\d+:\d{2}(?::\d{2})?\s+", "", c) for c in chapters_lines]
    dir_sections, study_bullets = _latest_director_bullets(book_title, chapter_title)
    if not sections:
        sections = dir_sections or [chapter_title]

    qa_data = read(artifacts["qa_json"], {}) if artifacts["qa_json"].is_file() else {}
    duration_sec = 0.0
    for chk in qa_data.get("checks", []):
        m = re.search(r"(\d+(?:\.\d+)?)s\s*\(", chk.get("detail", ""))
        if m:
            duration_sec = float(m.group(1))
            break
    dur_label = _fmt_dur_human(duration_sec) if duration_sec else "Full chapter"

    figures = dict(artifacts["figures"])
    assets_manifest = artifacts.get("assets_manifest") or {}
    if not figures and cfg.get("sync_figures", True) and pdf_src and Path(pdf_src).is_file():
        # Match chapter page range from book metadata so Diagram Study Split shows a real textbook figure!
        chap_match = None
        for ch in book.get("chapters") or []:
            ct = str(ch.get("title", "")).strip()
            if ct and (ct.lower() in chapter_title.lower() or chapter_title.lower() in ct.lower()):
                chap_match = ch
                break
        if chap_match and chap_match.get("rows"):
            pages = [r["page"] for r in chap_match["rows"] if "page" in r]
            if pages:
                figures = video.extract_chapter_figures(
                    pdf_src, min(pages), max(pages), exp_dir / "thumbnails" / "figs",
                )
    figures_count = max(
        len(figures),
        int(assets_manifest.get("figures_count") or 0),
        int(assets_manifest.get("visuals_count") or 0),
    )

    use_llm = bool(cfg.get("llm_director", True))
    progress(10, 100, "AI Copywriter drafting YouTube title, description, and tags…")
    ai_res = director.generate_youtube_metadata(
        dict(
            book_title=book_title,
            chapter_title=chapter_title,
            duration_label=dur_label,
            figures_count=figures_count,
            companion_label=cfg.get("companion_label", ""),
            companion_url=cfg.get("companion_url", ""),
            license_name=license_info.get("license_name", ""),
            sections=sections,
            study_bullets=study_bullets,
        ),
        use_llm=use_llm,
        progress=lambda d, t, m: progress(10 + int(30 * d / max(1, t)), 100, m),
        cancelled=cancelled,
    )
    meta = (ai_res or {}).get("meta") or {}
    copywriter_label = (ai_res or {}).get("label") or "Rule-based YouTube copywriter"

    # Build 3 title options (AI + deterministic safe fallbacks)
    fig_suffix = f" + {figures_count} Synced Diagrams" if figures_count else ""
    fallback_titles = [
        _sanitize_title(f"{chapter_title} | Full Audiobook{fig_suffix}", chapter_title),
        _sanitize_title(f"{book_title}: {chapter_title} (Study Audiobook)", chapter_title),
        _sanitize_title(f"{chapter_title} — Listen & Study with Live Captions", chapter_title),
    ]
    raw_titles = meta.get("titles") or []
    titles = []
    for t in raw_titles:
        st = _sanitize_title(t, chapter_title)
        if st and st not in titles:
            titles.append(st)
    for ft in fallback_titles:
        if len(titles) >= 3:
            break
        if ft not in titles:
            titles.append(ft)

    hook = " ".join(str(meta.get("hook") or "").split()) or (
        f"Listen to the complete {chapter_title} audiobook from {book_title} with synced textbook diagrams, "
        "live captions, and study-paced background music."
    )
    learning_points = director._sanitize_bullets(
        meta.get("learning_points") or study_bullets, max_items=5, max_chars=115,
    )
    tags = _sanitize_tags(meta.get("tags"), book_title, chapter_title)
    hashtags = _sanitize_hashtags(meta.get("hashtags"))
    # Book-level series playlist title (consistent across every chapter in the book!)
    import youtube_publish
    saved_series = youtube_publish.load_series_playlist(root)
    if saved_series and saved_series.get("title"):
        playlist_title = saved_series["title"]
    else:
        playlist_title = _sanitize_title(
            youtube_publish.canonical_series_playlist_title(book_title, has_figures=bool(figures)),
            f"{book_title} — Full Audiobook",
        )
    pinned_comment = " ".join(str(meta.get("pinned_comment") or "").split()) or (
        f"Studying {chapter_title}? Use the chapter timestamps to jump straight to any section"
        + (f", and practice actively with {cfg.get('companion_label') or 'our companion app'}: {cfg.get('companion_url')}" if cfg.get("companion_url") else ".")
    )
    thumbnail_hooks = [
        " ".join(str(h).split())[:36]
        for h in (meta.get("thumbnail_hooks") or [])
        if str(h).strip()
    ]

    description = _compose_description(
        book_title=book_title,
        chapter_title=chapter_title,
        hook=hook,
        learning_points=learning_points,
        chapters_lines=chapters_lines,
        companion_label=cfg.get("companion_label", ""),
        companion_url=cfg.get("companion_url", ""),
        hashtags=hashtags,
        license_info=license_info,
        custom_attribution=cfg.get("attribution", "auto"),
        narrator_note="Produced locally with AudiobookFromPDF (local neural narration, auto-balanced background music, and synced textbook visuals).",
    )

    # Generate 4 distinct 1280x720 thumbnails & run local Vision AI Thumbnail Judge!
    thumb_result = None
    pkg_path = safe(exp_dir / f"{stem} - Publish-Package.json")
    if regenerate_thumbnails or not pkg_path.is_file():
        progress(45, 100, "Thumbnail Lab generating 4 candidates & evaluating with Vision AI…")
        thumb_result = thumbnail_lab.generate_and_rank_thumbnails(
            out_dir=exp_dir,
            stem=stem,
            book_title=book_title,
            chapter_title=chapter_title,
            theme=cfg.get("theme", "dark"),
            artworks=artifacts["artworks"],
            figures=figures,
            figures_count=figures_count,
            companion_label=cfg.get("companion_label", ""),
            license_footer=license_info.get("short_footer", ""),
            thumbnail_hooks=thumbnail_hooks,
            use_vlm=bool(cfg.get("auto_qa", True) and use_llm),
            progress=lambda d, t, m: progress(45 + int(50 * d / max(1, t)), 100, m),
            cancelled=cancelled,
        )
    else:
        existing_pkg = read(pkg_path, {})
        thumb_result = existing_pkg.get("thumbnails")

    package = dict(
        version=1,
        edition=edition,
        book_title=book_title,
        chapter_title=chapter_title,
        mp4=str(artifacts["mp4"]),
        srt=str(artifacts["srt"]) if artifacts["srt"] else "",
        qa_report=str(artifacts["qa_txt"]) if artifacts["qa_txt"].is_file() else "",
        qa_overall=qa_data.get("overall", "UNKNOWN"),
        qa_passed=qa_data.get("passed_count", 0),
        qa_total=qa_data.get("total_checks", 0),
        title=titles[0],
        title_options=titles,
        description=description,
        tags=tags,
        hashtags=hashtags,
        category_id="27",  # Education
        language="en",
        made_for_kids=False,
        playlist_title=playlist_title,
        pinned_comment=pinned_comment,
        is_noncommercial=bool(license_info.get("is_noncommercial", False)),
        license_name=license_info.get("license_name", ""),
        copywriter=copywriter_label,
        thumbnails=thumb_result,
        selected_thumbnail=(thumb_result or {}).get("winner_image", ""),
        selected_thumbnail_id=(thumb_result or {}).get("winner_id", ""),
    )
    write(pkg_path, package)
    progress(100, 100, f"AI publish package ready · Winning thumbnail: {(thumb_result or {}).get('winner_name', 'Default')}")
    return package

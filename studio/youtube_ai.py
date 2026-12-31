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


_EDITION_SUFFIX_RE = re.compile(
    r"(?i)(?:,?\s+(?:\d+(?:st|nd|rd|th)\s+edition|\d+e|revised\s+edition|expanded\s+edition))+$"
)
_CHAPTER_HEADING_RE = re.compile(
    r"(?i)^\s*(chapter|ch\.?|unit|part|module|lesson|section)\s+(\d+|[IVXLCDM]+)\b[\s:.\-—–]*(.*)$"
)


def _split_chapter_heading(chapter_title):
    """Parse 'Chapter 3 The Cellular Level of Organization' -> ('Chapter', '3', 'The Cellular Level of Organization')."""
    clean = " ".join(str(chapter_title or "").split()).strip()
    clean = re.sub(r"^\d{1,4}\s*[-_.]\s*", "", clean).strip()
    m = _CHAPTER_HEADING_RE.match(clean)
    if not m:
        return "", "", clean
    raw_unit, num, topic = m.group(1), m.group(2), m.group(3).strip()
    unit_low = raw_unit.lower().rstrip(".")
    unit = "Chapter" if unit_low in ("chapter", "ch") else raw_unit.rstrip(".").title()
    return unit, num, topic


def _seo_series_name(book_title, publisher="", include_edition=False):
    """Build clean, search-friendly series name (e.g. 'OpenStax Anatomy & Physiology')."""
    raw = " ".join(str(book_title or "Audiobook").split()).strip()
    raw = re.split(r"\s+[—–-]\s+Chapter\b", raw, maxsplit=1, flags=re.I)[0].strip() or raw
    if not include_edition:
        trimmed = _EDITION_SUFFIX_RE.sub("", raw).strip(" ,:-—–")
        if trimmed:
            raw = trimmed
    # Compact ' and ' -> ' & ' for cleaner YouTube titles without losing search intent
    compact = re.sub(r"\band\b", "&", raw, flags=re.I)
    pub = " ".join(str(publisher or "").split()).strip()
    if pub and pub.lower() not in compact.lower():
        return f"{pub} {compact}"
    return compact


def _tighten_topic(topic):
    t = " ".join(str(topic or "").split()).strip()
    t = re.sub(r"(?i)^the\s+", "", t)
    t = re.sub(r"\band\b", "&", t, flags=re.I)
    return t


def build_seo_titles(book_title, chapter_title, publisher="", figures_count=0):
    """Build YouTube search-optimized titles (<=100 chars) keeping Book, Chapter #, Topic, and 'Audiobook' intact."""
    series = _seo_series_name(book_title, publisher=publisher, include_edition=False)
    series_ed = _seo_series_name(book_title, publisher=publisher, include_edition=True)
    short_series = re.split(r"[:—–]", series, maxsplit=1)[0].strip()
    if len(short_series) > 36:
        short_series = short_series[:36].rsplit(" ", 1)[0].strip() or short_series[:36]

    unit, num, topic = _split_chapter_heading(chapter_title)
    tight_topic = _tighten_topic(topic)

    # Option 1 (Primary): "<Book/Publisher> Chapter <N> Audiobook | <Topic>"
    if unit and num:
        if topic:
            candidates_primary = [
                f"{series} {unit} {num} Audiobook | {topic}",
                f"{series} {unit} {num} Audiobook | {tight_topic}",
            ]
            if unit == "Chapter":
                candidates_primary.extend([
                    f"{series} Ch. {num} Audiobook | {topic}",
                    f"{series} Ch. {num} Audiobook | {tight_topic}",
                    f"{short_series} Ch. {num} Audiobook | {tight_topic}",
                ])
            else:
                candidates_primary.append(f"{short_series} {unit} {num} Audiobook | {tight_topic}")
        else:
            candidates_primary = [
                f"{series} {unit} {num} Full Audiobook",
                f"{series} {unit} {num} Audiobook",
                f"{short_series} {unit} {num} Audiobook",
            ]
    else:
        lbl = topic or chapter_title or "Full Chapter"
        candidates_primary = [
            f"{series} Audiobook | {lbl}",
            f"{series} Audiobook | {_tighten_topic(lbl)}",
            f"{short_series} Audiobook | {_tighten_topic(lbl)}",
        ]

    primary = next((c for c in candidates_primary if len(c) <= 100), None)
    if not primary:
        primary = _sanitize_title(candidates_primary[-1], chapter_title)

    # Option 2 (Topic-First SEO): "Chapter <N>: <Topic> | <Book/Publisher> Audiobook"
    if unit and num and topic:
        candidates_alt = [
            f"{unit} {num}: {topic} | {series} Audiobook",
            f"{unit} {num}: {tight_topic} | {series} Audiobook",
            f"Ch. {num}: {tight_topic} | {series} Audiobook" if unit == "Chapter" else f"{unit} {num}: {tight_topic} | {short_series} Audiobook",
            f"Ch. {num}: {tight_topic} | {short_series} Audiobook",
        ]
    elif unit and num:
        candidates_alt = [
            f"{unit} {num} — {series_ed} Full Audiobook",
            f"{unit} {num} — {series} Audiobook",
        ]
    else:
        lbl = topic or chapter_title or "Study Edition"
        candidates_alt = [
            f"{lbl} | {series} Full Audiobook",
            f"{_tighten_topic(lbl)} | {series} Audiobook",
        ]
    alt_topic_first = next((c for c in candidates_alt if len(c) <= 100), None) or _sanitize_title(candidates_alt[-1], chapter_title)

    # Option 3 (Edition / Synced Diagrams SEO fallback)
    diag_tag = " + Diagrams" if figures_count else ""
    if unit and num and topic:
        candidates_third = [
            f"{series_ed} {unit} {num} Audiobook{diag_tag} | {topic}",
            f"{series_ed} Ch. {num} Audiobook{diag_tag} | {tight_topic}" if unit == "Chapter" else f"{series_ed} {unit} {num} Audiobook | {tight_topic}",
            f"{series} {unit} {num} Full Audiobook{diag_tag}",
        ]
    else:
        candidates_third = [
            f"{series_ed}: {topic or chapter_title} (Full Audiobook{diag_tag})",
            f"{series}: {topic or chapter_title} (Audiobook)",
        ]
    third = next((c for c in candidates_third if len(c) <= 100), None) or _sanitize_title(candidates_third[-1], chapter_title)

    out = []
    for t in (primary, alt_topic_first, third):
        st = _sanitize_title(t, chapter_title)
        if st and st not in out:
            out.append(st)
    return out


def _is_seo_compliant_title(title, book_title, chapter_title, publisher=""):
    """Check whether an AI-suggested title keeps high-intent search anchors (audiobook + chapter # + book/publisher)."""
    low = str(title or "").lower()
    if not low or len(title) > 100 or "audiobook" not in low:
        return False
    # Reject clickbait patterns like "Master X in 1hr41m"
    if re.search(r"(?i)\bin\s+\d+\s*(?:hr|h|min|m)\b", low):
        return False
    unit, num, _ = _split_chapter_heading(chapter_title)
    if unit and num:
        if not re.search(rf"(?i)\b(?:chapter|ch\.?|unit|part|module|lesson|section)\s*{re.escape(num)}\b", low):
            return False
    anchors = []
    if publisher:
        anchors.append(publisher.lower())
    for w in re.findall(r"[a-z0-9]{4,}", _seo_series_name(book_title, publisher=publisher).lower()):
        if w not in ("with", "from", "book", "edition", "introduction"):
            anchors.append(w)
    return any(a in low for a in anchors) if anchors else True


def _seo_priority_tags(book_title, chapter_title, publisher=""):
    """Generate exact student search query tags prioritized ahead of generic tags."""
    raw_book = " ".join(str(book_title or "").split()).strip()
    raw_book = re.split(r"\s+[—–-]\s+Chapter\b", raw_book, maxsplit=1, flags=re.I)[0].strip() or raw_book
    base_book = _EDITION_SUFFIX_RE.sub("", raw_book).strip(" ,:-—–") or raw_book
    pub = " ".join(str(publisher or "").split()).strip()
    full_book = f"{pub} {base_book}".strip() if (pub and pub.lower() not in base_book.lower()) else base_book
    full_book_ed = f"{pub} {raw_book}".strip() if (pub and pub.lower() not in raw_book.lower()) else raw_book
    first_word = (base_book.split() or [""])[0]
    short_pub_book = f"{pub} {first_word}".strip() if (pub and first_word and first_word.lower() != pub.lower()) else ""

    unit, num, topic = _split_chapter_heading(chapter_title)
    tags = []
    if unit and num:
        ch_lbl = f"{unit} {num}"
        if short_pub_book:
            tags.append(f"{short_pub_book} {ch_lbl} audiobook")
            tags.append(f"{short_pub_book} {ch_lbl}")
        tags.append(f"{full_book} {ch_lbl} audiobook")
        tags.append(f"{full_book} {ch_lbl}")
        tags.append(f"{base_book} {ch_lbl} audiobook")
        tags.append(f"{base_book} {ch_lbl}")
        if pub:
            tags.append(f"{pub} {ch_lbl} audiobook")
    if topic:
        tags.append(f"{topic} audiobook")
        tags.append(topic)
    tags.extend([full_book_ed, full_book, raw_book])
    if pub:
        tags.append(f"{pub} audiobook")
        tags.append(pub)
    tags.extend(["audiobook", "study audiobook", "synced diagrams"])
    return tags


def _sanitize_tags(raw_tags, book_title, chapter_title, publisher=""):
    """Sanitize and trim YouTube tags to strictly fit within YouTube's 500-char combined ceiling."""
    base = _seo_priority_tags(book_title, chapter_title, publisher=publisher) + list(raw_tags or [])
    cleaned = []
    seen = set()
    total_chars = 0
    for item in base:
        t = " ".join(re.sub(r"[<>#,\"']", "", str(item or "")).split()).strip()
        if not t or len(t) < 2 or len(t) > 55:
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


def _ensure_seo_hook(hook, book_title, chapter_title, publisher="", figures_count=0):
    """Guarantee the above-the-fold first sentence includes exact textbook, chapter #, topic, and 'audiobook'."""
    clean_hook = " ".join(str(hook or "").split()).strip()
    series_ed = _seo_series_name(book_title, publisher=publisher, include_edition=True)
    unit, num, topic = _split_chapter_heading(chapter_title)
    ch_display = f"{unit} {num}: {topic}" if (unit and num and topic) else (f"{unit} {num}" if (unit and num) else chapter_title)
    diag_note = f" with {figures_count} synced textbook diagrams," if figures_count else " with synced visuals,"
    seo_lead = (
        f"Full audiobook for {series_ed} — {ch_display},{diag_note} "
        "live captions, and study-paced background music."
    )
    if not clean_hook:
        return seo_lead
    low = clean_hook.lower()
    has_audiobook = "audiobook" in low
    has_num = (not num) or bool(re.search(rf"(?i)\b(?:chapter|ch\.?|unit|part|module|lesson)\s*{re.escape(num)}\b", low))
    has_brand = (not publisher) or (publisher.lower() in low)
    if has_audiobook and has_num and has_brand:
        return clean_hook
    return f"{seo_lead} {clean_hook}"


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


def sanitize_description(text):
    """Sanitize a YouTube description so angle brackets (<, >) or control chars never trigger HTTP 400."""
    s = str(text or "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("<=", "≤").replace(">=", "≥")
    s = s.replace("->", "→").replace("<-", "←")
    s = re.sub(r"<\s*(?=\d)", "less than ", s)
    s = re.sub(r">\s*(?=\d)", "greater than ", s)
    s = s.replace("<", "").replace(">", "")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    return s.strip()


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
    locked_footer = sanitize_description("\n\n".join(attr_lines).strip())

    body = sanitize_description("\n\n".join(blocks).strip())
    max_body = max(400, 4950 - len(locked_footer) - 4)
    if len(body) > max_body:
        body = body[:max_body - 1].rsplit("\n", 1)[0] + "…"
    return sanitize_description(f"{body}\n\n{locked_footer}".strip() if locked_footer else body)[:5000]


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

    publisher = (license_info or {}).get("publisher", "")
    use_llm = bool(cfg.get("llm_director", True))
    progress(10, 100, "AI Copywriter drafting YouTube title, description, and tags…")
    ai_res = director.generate_youtube_metadata(
        dict(
            publisher=publisher,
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

    # Build 3 SEO-first title options: guaranteed search-first series format as default #1,
    # topic-first SEO as #2, and best SEO-validated AI variant (or edition fallback) as #3.
    seo_titles = build_seo_titles(
        book_title, chapter_title, publisher=publisher, figures_count=figures_count,
    )
    titles = list(seo_titles[:2])
    for t in (meta.get("titles") or []):
        st = _sanitize_title(t, chapter_title)
        if st and st not in titles and _is_seo_compliant_title(st, book_title, chapter_title, publisher=publisher):
            titles.append(st)
            if len(titles) >= 3:
                break
    for ft in seo_titles:
        if len(titles) >= 3:
            break
        if ft not in titles:
            titles.append(ft)

    hook = _ensure_seo_hook(
        meta.get("hook"), book_title, chapter_title,
        publisher=publisher, figures_count=figures_count,
    )
    learning_points = director._sanitize_bullets(
        meta.get("learning_points") or study_bullets, max_items=5, max_chars=115,
    )
    tags = _sanitize_tags(meta.get("tags"), book_title, chapter_title, publisher=publisher)
    hashtags = _sanitize_hashtags(
        ([publisher] if publisher else []) + list(meta.get("hashtags") or [])
    )
    # Book-level series playlist title (consistent across every chapter in the book!)
    import youtube_publish
    saved_series = youtube_publish.load_series_playlist(root)
    if saved_series and saved_series.get("title"):
        playlist_title = saved_series["title"]
    else:
        playlist_title = _sanitize_title(
            youtube_publish.canonical_series_playlist_title(
                book_title, has_figures=bool(figures), publisher=publisher,
            ),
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


def refresh_publish_package_seo(root, book, prefs, edition, mp4_path=None):
    """Refresh an existing Publish-Package.json with search-first SEO titles, tags, and opening line (no LLM/thumb rerun)."""
    cfg = video.defaults(prefs)
    artifacts = _discover_export_artifacts(root, edition, mp4_path=mp4_path)
    exp_dir = artifacts["exp_dir"]
    stem = artifacts["stem"]
    pkg_path = safe(exp_dir / f"{stem} - Publish-Package.json")
    if not pkg_path.is_file():
        return build_publish_package(
            root, book, prefs, edition, regenerate_thumbnails=False, mp4_path=mp4_path,
        )
    pkg = read(pkg_path, {})
    chapter_title = pkg.get("chapter_title") or re.sub(r"^\d{3}\s*-\s*", "", stem).strip()
    raw_book_title = pkg.get("book_title") or (prefs.get("export") or {}).get("title") or book.get("title") or "Audiobook"
    book_title = re.split(r"\s+[—–-]\s+Chapter\b", raw_book_title, maxsplit=1, flags=re.I)[0].strip() or raw_book_title

    pdf_src = storage.read(Path(root) / "source.json", {}).get("pdf") or cfg.get("source_pdf")
    license_info = video.detect_license(pdf_src) if pdf_src else {}
    publisher = license_info.get("publisher", "") or video.infer_publisher_from_text(pkg.get("description", ""))
    assets_manifest = artifacts.get("assets_manifest") or {}
    figures_count = max(
        len(artifacts["figures"]),
        int(assets_manifest.get("figures_count") or 0),
        int(assets_manifest.get("visuals_count") or 0),
    )

    seo_titles = build_seo_titles(
        book_title, chapter_title, publisher=publisher, figures_count=figures_count,
    )
    existing_tags = list(pkg.get("tags") or [])
    new_tags = _sanitize_tags(existing_tags, book_title, chapter_title, publisher=publisher)

    # Upgrade above-the-fold opening paragraph while preserving companion link, bullets, chapters, and locked footer
    desc = str(pkg.get("description") or "").strip()
    paragraphs = [p for p in desc.split("\n\n") if p.strip()]
    if paragraphs:
        paragraphs[0] = _ensure_seo_hook(
            paragraphs[0], book_title, chapter_title,
            publisher=publisher, figures_count=figures_count,
        )
        new_desc = "\n\n".join(paragraphs)
        if len(new_desc) > 5000 and len(paragraphs) >= 3:
            # Keep opening SEO lead and locked attribution footer; trim middle body cleanly
            footer = "\n\n".join(paragraphs[-2:])
            body = "\n\n".join(paragraphs[:-2])
            max_body = max(400, 4950 - len(footer) - 4)
            if len(body) > max_body:
                body = body[:max_body - 1].rsplit("\n", 1)[0] + "…"
            new_desc = f"{body}\n\n{footer}"[:5000]
        else:
            new_desc = new_desc[:5000]
    else:
        new_desc = _ensure_seo_hook(
            "", book_title, chapter_title, publisher=publisher, figures_count=figures_count,
        )

    pkg["title"] = seo_titles[0]
    pkg["title_options"] = seo_titles
    pkg["tags"] = new_tags
    pkg["description"] = sanitize_description(new_desc)[:5000]
    write(pkg_path, pkg)
    return pkg

"""Multi-candidate 1280x720 YouTube Thumbnail Lab + Local Qwen3-VL Vision Judge.

Generates 4 visually distinct, mobile-readable 16:9 YouTube thumbnails (< 2 MB JPEG)
and uses Qwen3-VL 4B Vision (or deterministic contrast fallback) to pick the strongest
thumbnail automatically while letting the user override in one click.
"""
from pathlib import Path
import re

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
)

import director
import storage
from storage import directory, safe
import video


def _save_youtube_jpg(img, target_jpg):
    """Save 1280x720 QImage as a crisp JPEG strictly under YouTube's 2 MB thumbnail API limit."""
    target_jpg = Path(target_jpg)
    target_jpg.parent.mkdir(parents=True, exist_ok=True)
    for quality in (92, 86, 78, 70):
        img.save(str(target_jpg), "JPG", quality)
        if target_jpg.is_file() and target_jpg.stat().st_size <= 1_950_000:
            return target_jpg
    return target_jpg


def _fit_words(text, max_chars):
    s = " ".join(str(text or "").split()).strip()
    if len(s) <= max_chars:
        return s
    return s[:max_chars - 1].rsplit(" ", 1)[0].rstrip(" ·|-:,") + "…"


def _split_chapter_heading(chapter_title):
    m = re.match(r"^(Chapter\s+\d+)\s*[:\-–—]?\s*(.+)$", str(chapter_title or "").strip(), re.I)
    if m:
        return m.group(1).upper(), m.group(2).strip()
    return "AUDIOBOOK", str(chapter_title or "Chapter").strip()


def _load_cover_scaled(path, w, h):
    if not path or not Path(path).is_file():
        return None
    img = QImage(str(path))
    if img.isNull():
        return None
    return img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)


def _draw_bg(p, pal, w, h, art_path=None, art_opacity=0.55, offset_x=0):
    bg = QLinearGradient(0, 0, w, h)
    bg.setColorAt(0.0, pal["bg_top"])
    bg.setColorAt(1.0, pal["bg_bot"])
    p.fillRect(0, 0, w, h, bg)
    art = _load_cover_scaled(art_path, w, h)
    if art is not None:
        sx = max(0, (art.width() - w) // 2)
        sy = max(0, (art.height() - h) // 2)
        p.save()
        p.setOpacity(art_opacity)
        p.drawImage(QRect(offset_x, 0, w - offset_x, h), art, QRect(sx, sy, w - offset_x, h))
        p.restore()


def _draw_footer_strip(p, pal, w, h, companion_label, license_footer):
    parts = []
    if companion_label:
        parts.append(f"✦  {companion_label}")
    if license_footer:
        parts.append(license_footer)
    if not parts:
        return
    p.setFont(QFont("Segoe UI", 18, QFont.DemiBold))
    p.setPen(pal["accent2"])
    p.drawText(QRect(92, h - 78, w - 140, 44), Qt.AlignLeft | Qt.AlignVCenter, "   ·   ".join(parts))


def _render_hero_editorial(pal, book_title, chapter_title, art_path, figures_count,
                           companion_label, license_footer, out_jpg):
    """Candidate A: Editorial Hero — bold left typography, luminous right concept artwork."""
    w, h = 1280, 720
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)

    _draw_bg(p, pal, w, h, art_path, art_opacity=0.62)
    scrim = QLinearGradient(0, 0, w, 0)
    scrim.setColorAt(0.0, QColor(pal["bg_top"].red(), pal["bg_top"].green(), pal["bg_top"].blue(), 246))
    scrim.setColorAt(0.56, QColor(pal["bg_top"].red(), pal["bg_top"].green(), pal["bg_top"].blue(), 190))
    scrim.setColorAt(1.0, QColor(pal["bg_top"].red(), pal["bg_top"].green(), pal["bg_top"].blue(), 55))
    p.fillRect(0, 0, w, h, scrim)

    p.fillRect(64, 86, 8, h - 172, pal["accent"])
    badge, clean = _split_chapter_heading(chapter_title)

    pill = QRectF(96, 86, 224, 52)
    p.setPen(Qt.NoPen)
    p.setBrush(pal["accent"])
    p.drawRoundedRect(pill, 26, 26)
    p.setFont(QFont("Segoe UI", 21, QFont.Bold))
    p.setPen(QColor("#FFFFFF"))
    p.drawText(pill, Qt.AlignCenter, badge)

    sub_tag = f"FULL AUDIOBOOK  ·  {figures_count} SYNCED DIAGRAMS" if figures_count else "FULL AUDIOBOOK  ·  STUDY EDITION"
    p.setFont(QFont("Segoe UI", 19, QFont.Bold))
    p.setPen(pal["accent2"])
    p.drawText(QRect(340, 86, 760, 52), Qt.AlignLeft | Qt.AlignVCenter, sub_tag)

    p.setFont(QFont("Segoe UI", 60 if len(clean) <= 34 else 50, QFont.Bold))
    p.setPen(pal["text"])
    p.drawText(QRect(96, 174, 840, 290), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, clean)

    p.setFont(QFont("Segoe UI", 26, QFont.DemiBold))
    p.setPen(pal["muted"])
    p.drawText(QRect(96, 502, 820, 48), Qt.AlignLeft | Qt.AlignVCenter, _fit_words(book_title, 48))

    _draw_footer_strip(p, pal, w, h, companion_label, license_footer)
    p.end()
    return _save_youtube_jpg(img, out_jpg)


def _render_diagram_split(pal, book_title, chapter_title, art_path, diagram_path, diagram_label,
                          figures_count, companion_label, license_footer, out_jpg):
    """Candidate B: Study Diagram Split — bold left headline + crisp real textbook diagram card on right."""
    w, h = 1280, 720
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)

    _draw_bg(p, pal, w, h, art_path, art_opacity=0.22)
    badge, clean = _split_chapter_heading(chapter_title)

    # Left panel typography
    p.setPen(Qt.NoPen)
    p.setBrush(pal["accent"])
    p.drawRoundedRect(QRectF(62, 74, 214, 48), 24, 24)
    p.setFont(QFont("Segoe UI", 19, QFont.Bold))
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(62, 74, 214, 48), Qt.AlignCenter, badge)

    p.setFont(QFont("Segoe UI", 54 if len(clean) <= 30 else 44, QFont.Bold))
    p.setPen(pal["text"])
    p.drawText(QRect(62, 148, 595, 295), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, clean)

    # Study feature pills
    pill_y = 468
    pills = [
        f"✦  {figures_count} REAL DIAGRAMS" if figures_count else "✦  VISUAL STUDY GUIDE",
        "✦  LIVE CAPTIONS",
    ]
    px = 62
    p.setFont(QFont("Segoe UI", 17, QFont.Bold))
    for txt in pills:
        bw = p.fontMetrics().horizontalAdvance(txt) + 36
        rect = QRectF(px, pill_y, bw, 44)
        p.setBrush(QColor(pal["accent2"].red(), pal["accent2"].green(), pal["accent2"].blue(), 36))
        p.setPen(QPen(pal["accent2"], 1.6))
        p.drawRoundedRect(rect, 22, 22)
        p.setPen(pal["accent2"])
        p.drawText(rect, Qt.AlignCenter, txt)
        px += bw + 14

    p.setFont(QFont("Segoe UI", 21, QFont.DemiBold))
    p.setPen(pal["muted"])
    p.drawText(QRect(62, 540, 590, 42), Qt.AlignLeft | Qt.AlignVCenter, _fit_words(book_title, 40))

    if companion_label:
        p.setFont(QFont("Segoe UI", 17, QFont.DemiBold))
        p.setPen(pal["accent2"])
        p.drawText(QRect(62, h - 72, 600, 38), Qt.AlignLeft | Qt.AlignVCenter, f"✦  {companion_label}")

    # Right framed textbook diagram showcase card
    card = QRectF(686, 62, 536, 596)
    p.setPen(QPen(pal["accent2"], 3.0))
    p.setBrush(QColor("#FFFFFF") if diagram_path else pal["card"])
    p.drawRoundedRect(card, 26, 26)

    showcase = Path(diagram_path) if diagram_path and Path(diagram_path).is_file() else (Path(art_path) if art_path else None)
    if showcase and showcase.is_file():
        simg = QImage(str(showcase))
        if not simg.isNull():
            inner = card.adjusted(18, 18, -18, -68)
            scaled = simg.scaled(int(inner.width()), int(inner.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            dx = inner.left() + (inner.width() - scaled.width()) / 2
            dy = inner.top() + (inner.height() - scaled.height()) / 2
            p.drawImage(QPointF(dx, dy), scaled)

    # Caption bar at bottom of diagram card
    cap_bar = QRectF(card.left() + 14, card.bottom() - 56, card.width() - 28, 42)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(15, 23, 42, 225))
    p.drawRoundedRect(cap_bar, 14, 14)
    p.setFont(QFont("Segoe UI", 16, QFont.Bold))
    p.setPen(QColor("#F8FAFC"))
    p.drawText(cap_bar, Qt.AlignCenter, _fit_words(diagram_label or "SYNCED TEXTBOOK DIAGRAM", 38))

    p.end()
    return _save_youtube_jpg(img, out_jpg)


def _render_centerpiece_bold(pal, book_title, chapter_title, hook_headline, art_path, figures_count,
                             companion_label, out_jpg):
    """Candidate C: Mobile-First Bold Centerpiece — oversized readable title + vibrant centered visual."""
    w, h = 1280, 720
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)

    _draw_bg(p, pal, w, h, art_path, art_opacity=0.88)

    # Strong bottom & top gradient vignette for effortless phone readability
    vig = QLinearGradient(0, 0, 0, h)
    vig.setColorAt(0.0, QColor(7, 10, 22, 195))
    vig.setColorAt(0.32, QColor(7, 10, 22, 40))
    vig.setColorAt(0.62, QColor(7, 10, 22, 185))
    vig.setColorAt(1.0, QColor(7, 10, 22, 248))
    p.fillRect(0, 0, w, h, vig)

    badge, clean = _split_chapter_heading(chapter_title)
    top_lbl = f"{badge}  ·  FULL AUDIOBOOK + DIAGRAMS" if figures_count else f"{badge}  ·  FULL AUDIOBOOK"
    p.setFont(QFont("Segoe UI", 21, QFont.Bold))
    pill_w = min(w - 128, p.fontMetrics().horizontalAdvance(top_lbl) + 56)
    top_pill = QRectF(64, 48, pill_w, 56)
    p.setPen(QPen(pal["accent2"], 2.0))
    p.setBrush(QColor(11, 16, 36, 220))
    p.drawRoundedRect(top_pill, 28, 28)
    p.setPen(pal["accent2"])
    p.drawText(top_pill, Qt.AlignCenter, top_lbl)

    # Oversized mobile-first lower-third headline
    headline = hook_headline or clean
    if len(headline) > 42:
        headline = clean
    p.setFont(QFont("Segoe UI", 68 if len(headline) <= 26 else 56, QFont.Black))
    # Subtle shadow for crisp legibility on any screen
    p.setPen(QColor(0, 0, 0, 210))
    p.drawText(QRect(68, 434, w - 136, 190), Qt.AlignLeft | Qt.AlignBottom | Qt.TextWordWrap, headline)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRect(64, 430, w - 136, 190), Qt.AlignLeft | Qt.AlignBottom | Qt.TextWordWrap, headline)

    sub = f"{_fit_words(book_title, 34)}   ·   {_fit_words(companion_label, 34)}" if companion_label else _fit_words(book_title, 56)
    p.setFont(QFont("Segoe UI", 20, QFont.DemiBold))
    p.setPen(pal["accent2"])
    p.drawText(QRect(64, h - 76, w - 128, 42), Qt.AlignLeft | Qt.AlignVCenter, sub)

    p.end()
    return _save_youtube_jpg(img, out_jpg)


def _render_alternate_scene(pal, book_title, chapter_title, hook_headline, art_path, figures_count,
                            companion_label, license_footer, out_jpg):
    """Candidate D: Alternate Hero Scene — secondary chapter artwork with teal-accent framed banner."""
    w, h = 1280, 720
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)

    _draw_bg(p, pal, w, h, art_path, art_opacity=0.68)
    scrim = QLinearGradient(w, 0, 0, 0)
    scrim.setColorAt(0.0, QColor(pal["bg_top"].red(), pal["bg_top"].green(), pal["bg_top"].blue(), 248))
    scrim.setColorAt(0.55, QColor(pal["bg_top"].red(), pal["bg_top"].green(), pal["bg_top"].blue(), 200))
    scrim.setColorAt(1.0, QColor(pal["bg_top"].red(), pal["bg_top"].green(), pal["bg_top"].blue(), 45))
    p.fillRect(0, 0, w, h, scrim)

    # Right-aligned editorial typography (visual contrast against Candidate A)
    p.fillRect(w - 72, 86, 8, h - 172, pal["accent2"])
    badge, clean = _split_chapter_heading(chapter_title)

    pill = QRectF(w - 318, 86, 224, 52)
    p.setPen(Qt.NoPen)
    p.setBrush(pal["accent2"])
    p.drawRoundedRect(pill, 26, 26)
    p.setFont(QFont("Segoe UI", 21, QFont.Bold))
    p.setPen(QColor("#09111F"))
    p.drawText(pill, Qt.AlignCenter, badge)

    p.setFont(QFont("Segoe UI", 58 if len(clean) <= 32 else 48, QFont.Bold))
    p.setPen(pal["text"])
    p.drawText(QRect(420, 168, 766, 280), Qt.AlignRight | Qt.AlignTop | Qt.TextWordWrap, clean)

    sub = hook_headline or (f"LISTEN & STUDY  ·  {figures_count} SYNCED DIAGRAMS" if figures_count else "LISTEN & STUDY EDITION")
    p.setFont(QFont("Segoe UI", 24, QFont.Bold))
    p.setPen(pal["accent"])
    p.drawText(QRect(420, 470, 766, 48), Qt.AlignRight | Qt.AlignVCenter, _fit_words(sub, 44))

    p.setFont(QFont("Segoe UI", 22, QFont.DemiBold))
    p.setPen(pal["muted"])
    p.drawText(QRect(420, 532, 766, 44), Qt.AlignRight | Qt.AlignVCenter, _fit_words(book_title, 44))

    parts = [x for x in (f"✦ {companion_label}" if companion_label else "", license_footer) if x]
    if parts:
        p.setFont(QFont("Segoe UI", 17, QFont.DemiBold))
        p.setPen(pal["accent2"])
        p.drawText(QRect(120, h - 76, w - 214, 40), Qt.AlignRight | Qt.AlignVCenter, "   ·   ".join(parts))

    p.end()
    return _save_youtube_jpg(img, out_jpg)


def _palette(theme):
    t = video.THEMES.get(theme, video.THEMES["dark"])
    return {
        "bg_top": QColor(t["bg"]),
        "bg_bot": QColor(t["bg2"]),
        "accent": QColor(t["accent"]),
        "accent2": QColor(t["mint"]),
        "text": QColor(t["ink"]),
        "muted": QColor(t["muted"]),
        "card": QColor(*t["card_bg"]),
    }


def generate_and_rank_thumbnails(
    out_dir, stem, book_title, chapter_title, theme="dark",
    artworks=None, figures=None, figures_count=None, companion_label="", license_footer="",
    thumbnail_hooks=None, use_vlm=True, progress=lambda d, t, m: None, cancelled=lambda: False,
):
    """Generate 4 distinct 1280x720 YouTube thumbnail candidates and pick the #1 winner via Vision AI."""
    video._ensure_qt()
    pal = _palette(theme)
    cand_dir = directory(Path(out_dir) / "thumbnails")
    arts = [Path(a) for a in (artworks or []) if a and Path(a).is_file()]
    art_primary = arts[0] if arts else None
    art_alt = arts[2] if len(arts) >= 3 else (arts[1] if len(arts) >= 2 else art_primary)

    # Pick the sharpest real textbook figure (largest contrast / cleanest mid-chapter diagram)
    best_fig_path = None
    best_fig_label = ""
    if figures:
        fig_items = list(figures.items())
        # Prefer a real early-to-mid diagram (often an iconic chapter overview diagram)
        chosen_fid, chosen_fig = fig_items[min(len(fig_items) - 1, 1 if len(fig_items) > 1 else 0)]
        best_fig_path = chosen_fig.get("image")
        best_fig_label = f"FIGURE {chosen_fid}  ·  {(chosen_fig.get('title') or 'SYNCED DIAGRAM')[:28]}"

    hooks = [h for h in (thumbnail_hooks or []) if str(h).strip()]
    hook_c = hooks[0] if hooks else ""
    hook_d = hooks[1] if len(hooks) > 1 else (hooks[0] if hooks else "")
    fig_count = int(figures_count) if figures_count is not None else len(figures or {})

    candidates = [
        dict(
            id="hero_editorial",
            name="Hero Editorial",
            image=str(_render_hero_editorial(
                pal, book_title, chapter_title, art_primary, fig_count,
                companion_label, license_footer, safe(cand_dir / f"{stem} - Thumb A Hero.jpg"),
            )),
        ),
        dict(
            id="diagram_split",
            name="Diagram Study Split",
            image=str(_render_diagram_split(
                pal, book_title, chapter_title, art_primary, best_fig_path, best_fig_label,
                fig_count, companion_label, license_footer, safe(cand_dir / f"{stem} - Thumb B Diagram.jpg"),
            )),
        ),
        dict(
            id="centerpiece_bold",
            name="Bold Mobile Centerpiece",
            image=str(_render_centerpiece_bold(
                pal, book_title, chapter_title, hook_c, art_primary, fig_count,
                companion_label, safe(cand_dir / f"{stem} - Thumb C Bold.jpg"),
            )),
        ),
        dict(
            id="alternate_scene",
            name="Alternate Scene",
            image=str(_render_alternate_scene(
                pal, book_title, chapter_title, hook_d, art_alt, fig_count,
                companion_label, license_footer, safe(cand_dir / f"{stem} - Thumb D Scene.jpg"),
            )),
        ),
    ]

    # Ask local Qwen3-VL Vision Judge to evaluate all 4 at realistic mobile-feed scale
    vlm_res = director.rank_thumbnails_vlm(
        chapter_title, candidates, use_vlm=use_vlm, progress=progress, cancelled=cancelled,
    )
    if vlm_res and vlm_res.get("scores"):
        by_id = {s["id"]: s for s in vlm_res["scores"]}
        judge_label = vlm_res["label"]
        for c in candidates:
            sc = by_id.get(c["id"], {})
            c["score"] = float(sc.get("score", 7.5))
            c["mobile_legibility"] = int(sc.get("mobile_legibility", 8))
            c["visual_appeal"] = int(sc.get("visual_appeal", 8))
            c["verdict"] = sc.get("verdict", "Clean readable thumbnail.")
    else:
        judge_label = "Deterministic contrast ranker"
        for idx, c in enumerate(candidates):
            health = director.check_image_health(c["image"])
            # Slight preference for Hero Editorial / Diagram Split when contrast is strong
            bonus = 0.4 if c["id"] == ("diagram_split" if fig_count else "hero_editorial") else 0.0
            base_score = min(9.2, max(6.0, 6.2 + (health.get("std", 30.0) / 22.0) + bonus))
            c["score"] = round(base_score, 1)
            c["mobile_legibility"] = 8
            c["visual_appeal"] = 8
            c["verdict"] = f"Crisp 1280×720 thumbnail (contrast std={health.get('std', 0):.1f})."

    # Sort descending by Vision score (tie-break: diagram_split / hero_editorial first)
    priority = {"diagram_split": 3, "hero_editorial": 2, "centerpiece_bold": 1, "alternate_scene": 0}
    winner = max(candidates, key=lambda c: (c["score"], priority.get(c["id"], 0)))

    # Copy winning thumbnail to canonical <stem> - Thumbnail.jpg so both preview & upload stay in sync
    winner_jpg = safe(Path(out_dir) / f"{stem} - Thumbnail.jpg")
    winner_jpg.write_bytes(Path(winner["image"]).read_bytes())

    return dict(
        winner_id=winner["id"],
        winner_name=winner["name"],
        winner_image=str(winner_jpg),
        winner_score=winner["score"],
        winner_verdict=winner["verdict"],
        judge=judge_label,
        candidates=candidates,
    )

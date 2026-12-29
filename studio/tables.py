"""PDF table detection, multi-page stitching, crisp 220 DPI cropping, and natural spoken summaries.

Detects bordered PDF tables (including OpenStax colored header/title banners and multi-page
continuation tables such as Table 13.3 Cranial Nerves) so raw cell text never leaks into
verbatim TTS narration while high-legibility table PNGs sync automatically to video slides.
"""
import hashlib
import json
from pathlib import Path
import re

from storage import directory, safe

TABLE_CAPTION_RE = re.compile(r"(?i)^table\s+(\d+(?:\.\d+)*)\b(?:[\s.:—–-]+(.*))?$")


def _clean_cell(val):
    if val is None:
        return ""
    return " ".join(str(val).replace("\u00ad", "").split()).strip()


def _looks_like_prose_paragraph(text, width, table_width):
    """Avoid swallowing ordinary prose paragraphs sitting just above a table."""
    s = " ".join(text.split()).strip()
    if not s:
        return True
    if TABLE_CAPTION_RE.match(s):
        return False
    # Multi-sentence or long full-width paragraph ending with sentence punctuation
    if len(s) > 95 and s.endswith((".", "!", "?")) and width >= table_width * 0.72:
        return True
    if len(s) > 140:
        return True
    return False


def _header_banner_top(page, grid_rect):
    """Find OpenStax / textbook colored title & column-header rectangles touching above grid_rect."""
    gx0, gy0, gx1, _ = grid_rect
    gwidth = max(1.0, gx1 - gx0)
    top_y = gy0
    # Iteratively grow upward across adjacent banner bands sharing the table's horizontal span
    rects = []
    for item in page.get_cdrawings():
        r = item.get("rect")
        if not r:
            continue
        rx0, ry0, rx1, ry1 = r
        rw = rx1 - rx0
        rh = ry1 - ry0
        if rw >= gwidth * 0.80 and abs(rx0 - gx0) <= 18 and abs(rx1 - gx1) <= 18 and 8 <= rh <= 68:
            rects.append((rx0, ry0, rx1, ry1))
    # Merge touching rectangles immediately above top_y (up to 90pt above grid top)
    changed = True
    while changed:
        changed = False
        for _, ry0, _, ry1 in rects:
            if ry0 < top_y - 1 and ry1 >= top_y - 8 and ry0 >= gy0 - 95 and ry0 >= 36:
                top_y = ry0
                changed = True
    return top_y


def detect_page_tables(page, page_num):
    """Detect genuine structured tables on a single PyMuPDF page with full header + caption boxes."""
    page_w = float(page.cropbox.width or 612.0)
    page_h = float(page.cropbox.height or 792.0)
    # Fast pre-filter: a genuine bordered table has >= 3 horizontal lines, >= 2 vertical lines, or a "table " label
    drawings = page.get_cdrawings()
    h_rules = 0
    v_rules = 0
    for item in drawings:
        r = item.get("rect")
        if not r:
            continue
        rw = r[2] - r[0]
        rh = r[3] - r[1]
        if rw >= 110 and rh <= 3.5:
            h_rules += 1
        elif rh >= 24 and rw <= 3.5:
            v_rules += 1
        elif rw >= 110 and 12 <= rh <= 90:
            # Filled row stripe or cell rectangle
            h_rules += 1
        if h_rules >= 4 or v_rules >= 2:
            break
    if h_rules < 4 and v_rules < 2:
        raw_txt = page.get_text("text") or ""
        if "table " not in raw_txt.lower():
            return []

    try:
        found = page.find_tables()
    except Exception:
        return []
    raw_tables = getattr(found, "tables", None) or []
    if not raw_tables:
        return []

    text_blocks = [b for b in page.get_text("blocks") if b[6] == 0]
    results = []

    for idx, tab in enumerate(raw_tables):
        try:
            matrix = tab.extract()
        except Exception:
            continue
        if not matrix:
            continue
        gx0, gy0, gx1, gy1 = [float(v) for v in tab.bbox]
        gw, gh = gx1 - gx0, gy1 - gy0
        if gw < 110 or gh < 24:
            continue

        # Clean cell matrix and reject degenerate 1-column boxes or prose callouts
        cleaned_rows = []
        col_count = 0
        non_empty_cells = 0
        for row in matrix:
            cells = [_clean_cell(c) for c in (row or ())]
            col_count = max(col_count, len(cells))
            if any(cells):
                non_empty_cells += sum(1 for c in cells if c)
                cleaned_rows.append(cells)
        if col_count < 2 or not cleaned_rows or non_empty_cells < 4:
            continue

        # Reject false-positive 2-column prose spreads (e.g. Key Terms glossary pages)
        avg_cell_len = sum(len(c) for r in cleaned_rows for c in r if c) / max(1, non_empty_cells)
        if col_count == 2 and len(cleaned_rows) <= 2 and avg_cell_len > 220:
            continue

        # Expand upward to include OpenStax / textbook header & title banners
        banner_top = _header_banner_top(page, (gx0, gy0, gx1, gy1))
        header_top = banner_top
        table_id = ""
        title = ""
        header_blocks = []

        # Inspect text blocks immediately above grid_rect (up to max(banner_top, gy0 - 78))
        search_top = max(36.0, min(banner_top - 4.0, gy0 - 78.0))
        above_candidates = []
        for b in text_blocks:
            bx0, by0, bx1, by1, btxt = float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4])
            if by1 > gy0 + 4.0 or by0 < search_top:
                continue
            if bx1 < gx0 - 10.0 or bx0 > gx1 + 10.0:
                continue
            if by0 < page_h * 0.052:  # running header
                continue
            flat = _clean_cell(btxt)
            if not flat:
                continue
            # Always keep blocks inside detected colored banner rects; otherwise guard against prose
            inside_banner = (banner_top < gy0 - 4.0) and (by0 >= banner_top - 4.0)
            if not inside_banner and _looks_like_prose_paragraph(flat, bx1 - bx0, gw):
                continue
            above_candidates.append((by0, bx0, bx1, by1, flat, inside_banner))

        # Check for a caption immediately below grid_rect (OpenStax places "TABLE 13.1" below)
        caption_bottom = gy1
        caption_text = ""
        for b in text_blocks:
            bx0, by0, bx1, by1, btxt = float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4])
            if gy1 - 3.0 <= by0 <= gy1 + 26.0 and bx0 >= gx0 - 12.0 and bx0 <= gx1:
                flat = _clean_cell(btxt)
                m = TABLE_CAPTION_RE.match(flat)
                if m:
                    table_id = m.group(1)
                    caption_text = _clean_cell(m.group(2) or "")
                    caption_bottom = max(caption_bottom, by1)
                    break

        # Also check above_candidates for "TABLE X.Y" caption (common in non-OpenStax PDFs)
        for by0, bx0, bx1, by1, flat, inside_banner in sorted(above_candidates):
            m = TABLE_CAPTION_RE.match(flat)
            if m:
                if not table_id:
                    table_id = m.group(1)
                if m.group(2) and not title:
                    title = _clean_cell(m.group(2))
                header_top = min(header_top, by0)
            else:
                header_blocks.append((by0, bx0, bx1, by1, flat, inside_banner))

        # Identify centered/top title banner vs column header band inside header_blocks
        if header_blocks:
            # Keep only contiguous band touching grid_rect or inside colored banners
            header_blocks.sort(key=lambda item: (round(item[0], 1), item[1]))
            # Filter out stray disconnected lines far above the header cluster
            kept = []
            cursor_top = gy0
            for blk in reversed(header_blocks):
                by0, bx0, bx1, by1, flat, inside_banner = blk
                gap = cursor_top - by1
                if inside_banner or gap <= 32.0:
                    kept.append(blk)
                    cursor_top = min(cursor_top, by0)
                else:
                    break
            kept.reverse()
            if kept:
                header_top = min(header_top, min(b[0] for b in kept))
                # Topmost single centered/narrow line >= 16pt above the column headers is the table title
                first = kept[0]
                if len(kept) >= 2 and (kept[1][0] - first[3]) >= 8.0 and not title:
                    title = first[4]
                    col_header_blocks = kept[1:]
                elif len(kept) == 1 and not title and first[0] <= gy0 - 18.0 and (first[2] - first[1]) < gw * 0.85:
                    title = first[4]
                    col_header_blocks = []
                else:
                    col_header_blocks = kept
            else:
                col_header_blocks = []
        else:
            col_header_blocks = []

        if not title and caption_text:
            title = caption_text

        # Build column headers cleanly by aligning header-band words onto the table's exact column X intervals
        headers = []
        data_rows = cleaned_rows
        if col_header_blocks:
            col_bounds = []
            try:
                for row_cells in tab.rows:
                    if row_cells.cells and len(row_cells.cells) == col_count and all(c is not None for c in row_cells.cells):
                        col_bounds = [(float(c[0]), float(c[2])) for c in row_cells.cells]
                        break
            except Exception:
                col_bounds = []
            if col_bounds:
                hy0 = min(b[0] for b in col_header_blocks) - 2.0
                hy1 = max(b[3] for b in col_header_blocks) + 2.0
                words = [
                    w for w in page.get_text("words")
                    if w[1] >= hy0 and w[3] <= hy1 and w[0] >= gx0 - 8.0 and w[2] <= gx1 + 8.0
                ]
                buckets = [[] for _ in col_bounds]
                for w in words:
                    cx = (w[0] + w[2]) * 0.5
                    best_c = min(range(len(col_bounds)), key=lambda ci: (
                        0.0 if col_bounds[ci][0] - 2 <= cx <= col_bounds[ci][1] + 2
                        else min(abs(cx - col_bounds[ci][0]), abs(cx - col_bounds[ci][1]))
                    ))
                    buckets[best_c].append((round(w[1], 1), w[0], w[4]))
                for bkt in buckets:
                    bkt.sort(key=lambda item: (item[0], item[1]))
                    hdr = _clean_cell(" ".join(item[2] for item in bkt))
                    if hdr:
                        headers.append(hdr)
            if not headers:
                col_header_blocks.sort(key=lambda b: (b[1], b[0]))
                headers = [b[4] for b in col_header_blocks if b[4]]
        elif len(cleaned_rows) >= 2:
            # Heuristic: if first row has short labels and differs from row 2, treat as header
            first_row = cleaned_rows[0]
            if all(len(c) <= 45 for c in first_row) and sum(1 for c in first_row if c) >= 2:
                headers = [c for c in first_row if c]
                data_rows = cleaned_rows[1:]

        # Compute crisp visual crop box & strict text exclusion box
        pad_x = 6.0
        pad_y = 5.0
        crop_x0 = max(4.0, gx0 - pad_x)
        crop_y0 = max(4.0, header_top - pad_y)
        crop_x1 = min(page_w - 4.0, gx1 + pad_x)
        crop_y1 = min(page_h - 4.0, max(gy1, caption_bottom) + pad_y)

        # Capture exact row Y boundaries so very tall tables (e.g. 10-row Cranial Nerves) can split cleanly into widescreen cards!
        row_ys = []
        try:
            for tr in tab.rows:
                if tr.bbox and tr.bbox[3] > tr.bbox[1]:
                    row_ys.append([round(float(tr.bbox[1]), 2), round(float(tr.bbox[3]), 2)])
        except Exception:
            row_ys = []

        # Exclusion box covers title + column headers + grid + caption label cleanly
        exclude_box = [
            round(gx0 - 4.0, 2),
            round(header_top - 3.0, 2),
            round(gx1 + 4.0, 2),
            round(max(gy1, caption_bottom) + 3.0, 2),
        ]
        crop_box = [round(crop_x0, 2), round(crop_y0, 2), round(crop_x1, 2), round(crop_y1, 2)]

        results.append(dict(
            page=page_num,
            index=idx,
            table_id=table_id,
            title=title,
            headers=headers,
            rows=data_rows,
            col_count=col_count,
            grid_box=[round(gx0, 2), round(gy0, 2), round(gx1, 2), round(gy1, 2)],
            crop_box=crop_box,
            exclude_box=exclude_box,
            row_ys=row_ys,
        ))

    return results


def stitch_chapter_tables(raw_tables):
    """Merge multi-page continuation tables (e.g. Table 13.3 across pp. 556-557) into logical groups."""
    ordered = sorted(raw_tables, key=lambda t: (t["page"], t["grid_box"][1], t["index"]))
    groups = []
    auto_seq = 1

    for tab in ordered:
        can_stitch = False
        if groups:
            prev = groups[-1]
            last_part = prev["parts"][-1]
            consecutive_page = (tab["page"] == last_part["page"] + 1)
            same_id = bool(tab["table_id"] and prev["table_id"] == tab["table_id"])
            same_geom = (
                consecutive_page
                and tab["col_count"] == prev["col_count"]
                and abs(tab["grid_box"][0] - last_part["grid_box"][0]) <= 18.0
                and abs(tab["grid_box"][2] - last_part["grid_box"][2]) <= 18.0
                and tab["grid_box"][1] <= 170.0
                and (not tab["title"] or tab["title"].lower() == prev["title"].lower())
            )
            if same_id and consecutive_page:
                can_stitch = True
            elif not tab["table_id"] and same_geom:
                can_stitch = True

        part = dict(
            page=tab["page"],
            crop_box=tab["crop_box"],
            exclude_box=tab["exclude_box"],
            grid_box=tab["grid_box"],
            row_count=len(tab["rows"]),
            row_ys=tab.get("row_ys") or [],
        )
        if can_stitch:
            prev = groups[-1]
            prev["parts"].append(part)
            if tab["page"] not in prev["pages"]:
                prev["pages"].append(tab["page"])
            # Avoid duplicating repeated header row at top of continuation page
            new_rows = list(tab["rows"])
            if new_rows and prev["rows"] and new_rows[0] == prev["rows"][0]:
                new_rows = new_rows[1:]
            prev["rows"].extend(new_rows)
            if not prev["title"] and tab["title"]:
                prev["title"] = tab["title"]
            if not prev["headers"] and tab["headers"]:
                prev["headers"] = list(tab["headers"])
        else:
            tid = tab["table_id"] or f"P{tab['page']}-{auto_seq}"
            if not tab["table_id"]:
                auto_seq += 1
            groups.append(dict(
                table_id=tid,
                numbered=bool(tab["table_id"]),
                title=tab["title"] or (f"Table {tid}" if tab["table_id"] else f"Reference Table (Page {tab['page']})"),
                pages=[tab["page"]],
                col_count=tab["col_count"],
                headers=list(tab["headers"]),
                rows=list(tab["rows"]),
                parts=[part],
            ))

    for g in groups:
        g["label"] = f"Table {g['table_id']}" if g["numbered"] else f"Table (Page {g['pages'][0]})"
        g["fingerprint"] = hashlib.sha256(
            json.dumps([g["table_id"], g["title"], g["headers"], g["rows"][:25]], ensure_ascii=False).encode("utf8")
        ).hexdigest()[:16]
    return groups


def line_in_table(rect, page_tables, margin=2.0):
    """Return True if a PDF text line's center or majority area sits inside any table exclusion box."""
    if not page_tables:
        return False
    lx0, ly0, lx1, ly1 = rect
    cx = (lx0 + lx1) * 0.5
    cy = (ly0 + ly1) * 0.5
    for tab in page_tables:
        ex0, ey0, ex1, ey1 = tab["exclude_box"]
        if (ex0 - margin) <= cx <= (ex1 + margin) and (ey0 - margin) <= cy <= (ey1 + margin):
            return True
    return False


def deterministic_table_summary(table_group):
    """Generate a natural, listener-friendly spoken overview without requiring an LLM."""
    label = table_group.get("label") or "This table"
    title = (table_group.get("title") or "").strip()
    headers = [h for h in (table_group.get("headers") or []) if h]
    rows = [r for r in (table_group.get("rows") or []) if any(r)]
    n_rows = len(rows)

    if title and title.lower() != label.lower() and not title.lower().startswith("table "):
        intro = f"{label} on screen summarizes {title}"
    else:
        intro = f"{label} on screen organizes the key reference details for this section"

    if headers:
        col_list = ", ".join(headers[:4])
        if len(headers) > 4:
            col_list += ", and related attributes"
        intro += f", comparing {col_list}."
    else:
        intro += "."

    # Prefer a descriptive name/structure column when the first column is a mnemonic or index
    name_col = 0
    for ci, h in enumerate(headers):
        hl = h.lower()
        if any(k in hl for k in ("name", "structure", "organ", "term", "group", "type", "stage", "hormone", "muscle")):
            name_col = ci
            break
    elif_skip_first = bool(headers and any(k in headers[0].lower() for k in ("mnemonic", "#", "no.", "number")))

    highlights = []
    seen = set()
    for row in rows:
        best = ""
        if name_col < len(row) and len(row[name_col].strip()) >= 3:
            best = row[name_col].strip()
        if not best:
            start_ci = 1 if elif_skip_first and len(row) > 1 else 0
            for cell in row[start_ci:start_ci + 3]:
                c = cell.strip()
                if len(c) >= 3 and not re.fullmatch(r"[IVXLCDM\d#.\-]+", c):
                    best = c
                    break
        if not best:
            best = next((c.strip() for c in row if c.strip()), "")
        if best and best.lower() not in seen:
            seen.add(best.lower())
            highlights.append(best[:48])
        if len(highlights) >= 3:
            break

    parts = [intro]
    if n_rows >= 3 and len(highlights) >= 2:
        parts.append(
            f"Across {n_rows} entries—including {', '.join(highlights[:-1])}, and {highlights[-1]}—"
            "it lays out the full side-by-side comparison so you can scan every detail visually while we continue."
        )
    elif highlights:
        parts.append(
            f"Key entries highlighted here include {', '.join(highlights)}, giving you a clear visual reference alongside the chapter."
        )
    return " ".join(parts)


def _render_tall_split_cards(page, part, mat, out_dir, safe_id, start_idx):
    """Split a tall portrait table (>= 8 rows, height > 1.12x width) into 2 crisp widescreen cards with repeated header."""
    import pymupdf as fitz
    from PySide6.QtGui import QImage, QPainter, QColor
    from PySide6.QtCore import QRect

    cx0, cy0, cx1, cy1 = part["crop_box"]
    gx0, gy0, gx1, gy1 = part["grid_box"]
    row_ys = part.get("row_ys") or []
    if len(row_ys) < 8 or (cy1 - cy0) <= (cx1 - cx0) * 1.12:
        return None
    mid = len(row_ys) // 2
    split_y = row_ys[mid][0]
    if split_y - gy0 < 60 or gy1 - split_y < 60:
        return None

    # Card A: top header + first half of rows (with crisp bottom border)
    clip_a = fitz.Rect(cx0, cy0, cx1, min(cy1, split_y + 2.0))
    pix_a = page.get_pixmap(matrix=mat, clip=clip_a, alpha=False)
    path_a = out_dir / f"table_{safe_id}_part{start_idx}.png"
    pix_a.save(str(path_a))

    # Card B: repeated header band (cy0..gy0) composited cleanly atop second half of rows (split_y..cy1)
    hdr_h = gy0 - cy0
    clip_hdr = fitz.Rect(cx0, cy0, cx1, gy0 + 1.5) if hdr_h >= 14 else None
    clip_b = fitz.Rect(cx0, max(gy0, split_y - 1.5), cx1, cy1)
    pix_b = page.get_pixmap(matrix=mat, clip=clip_b, alpha=False)
    path_b = out_dir / f"table_{safe_id}_part{start_idx + 1}.png"
    if clip_hdr is not None:
        pix_h = page.get_pixmap(matrix=mat, clip=clip_hdr, alpha=False)
        img_h = QImage(pix_h.samples, pix_h.width, pix_h.height, pix_h.stride, QImage.Format_RGB888).copy()
        img_b = QImage(pix_b.samples, pix_b.width, pix_b.height, pix_b.stride, QImage.Format_RGB888).copy()
        w = max(img_h.width(), img_b.width())
        h = img_h.height() + img_b.height()
        combo = QImage(w, h, QImage.Format_RGB888)
        combo.fill(QColor("#ffffff"))
        painter = QPainter(combo)
        painter.drawImage(QRect(0, 0, img_h.width(), img_h.height()), img_h)
        painter.drawImage(QRect(0, img_h.height(), img_b.width(), img_b.height()), img_b)
        painter.end()
        combo.save(str(path_b), "PNG")
        bw, bh = w, h
    else:
        pix_b.save(str(path_b))
        bw, bh = pix_b.width, pix_b.height

    part_a = dict(part, crop_box=[cx0, cy0, cx1, round(split_y, 2)], image=str(path_a), width=pix_a.width, height=pix_a.height)
    part_b = dict(part, crop_box=[cx0, round(split_y, 2), cx1, cy1], image=str(path_b), width=bw, height=bh)
    return [part_a, part_b]


def extract_chapter_tables(pdf_path, start_page, end_page, out_dir, dpi=220):
    """Detect, stitch, and render crisp 220 DPI table PNG cards for a chapter's page span."""
    import pymupdf as fitz

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = []
    with fitz.open(str(pdf_path)) as doc:
        p1 = max(1, int(start_page))
        p2 = min(doc.page_count, int(end_page))
        for pno in range(p1, p2 + 1):
            raw.extend(detect_page_tables(doc[pno - 1], pno))
        groups = stitch_chapter_tables(raw)

        mat = fitz.Matrix(dpi / 72.0, dpi / 72.0)
        for g in groups:
            safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", g["table_id"])
            rendered_parts = []
            for part in g["parts"]:
                page = doc[part["page"] - 1]
                split_cards = _render_tall_split_cards(page, part, mat, out_dir, safe_id, len(rendered_parts) + 1)
                if split_cards:
                    rendered_parts.extend(split_cards)
                    continue
                clip = fitz.Rect(part["crop_box"])
                pix = page.get_pixmap(matrix=mat, clip=clip, alpha=False)
                fname = f"table_{safe_id}_part{len(rendered_parts) + 1}.png"
                img_path = out_dir / fname
                pix.save(str(img_path))
                rp = dict(part, image=str(img_path), width=pix.width, height=pix.height)
                rendered_parts.append(rp)
            # Clean canonical filename when table has just 1 part
            if len(rendered_parts) == 1:
                old_p = Path(rendered_parts[0]["image"])
                canon = out_dir / f"table_{safe_id}.png"
                if old_p != canon and old_p.exists():
                    old_p.replace(canon)
                    rendered_parts[0]["image"] = str(canon)
            total_parts = len(rendered_parts)
            for idx, rp in enumerate(rendered_parts, 1):
                rp["part_index"] = idx
                rp["part_count"] = total_parts
            g["parts"] = rendered_parts
            g["image"] = rendered_parts[0]["image"] if rendered_parts else ""
    return groups


def table_matrix_preview(table_group, max_rows=14):
    """Compact text representation of a table for local LLM summarization."""
    lines = []
    if table_group.get("headers"):
        lines.append("Columns: " + " | ".join(table_group["headers"]))
    rows = table_group.get("rows") or []
    for r in rows[:max_rows]:
        lines.append(" | ".join(c for c in r if c))
    if len(rows) > max_rows:
        lines.append(f"... (+{len(rows) - max_rows} more rows)")
    return "\n".join(lines)[:2400]

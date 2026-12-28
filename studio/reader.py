"""Native text extraction. Runs in a child process, with no network or model dependency."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import re

from policy import ADDRESS, DIRECTIVE, clean, normalize
from storage import StudioError, digest, project, read, write

VERSION = 4
SECTIONS = {
    "key terms": "terms", "glossary": "terms", "vocabulary": "terms",
    "chapter review": "recap", "chapter summary": "recap", "summary": "recap",
    "interactive link questions": "quiz", "review questions": "quiz",
    "critical thinking questions": "quiz", "practice questions": "quiz",
}
CHAPTER = re.compile(r"^chapter\s+(?:\d+|[IVXLCDM]+)\b", re.I)
CAPTION = re.compile(r"^(?:FIGURE|TABLE)\s+\d")


def caption_tail(previous, row):
    """Recognize a small-print figure caption carried over a page break."""
    if (not previous or previous["kind"] != "caption" or
            not previous["raw"].startswith("FIGURE ") or
            previous["raw"].rstrip().endswith((".", "!", "?")) or
            not row["raw"][:1].islower()):
        return False
    top, bottom = row.get("box"), previous.get("box")
    return bool(top and bottom and row["page"] == previous["page"] + 1
                and bottom[3] > 680 and top[1] < 78 and abs(top[0] - bottom[0]) < 2
                and top[3] - top[1] <= 10.2 * len(row["raw"].splitlines()))


def restore_prose(book):
    """Correct older v4 snapshots in memory, keeping all row IDs and private edits."""
    for chapter in book["chapters"]:
        previous = None
        for row in chapter["rows"]:
            if (book.get("structured") and row["kind"] in {"lesson", "caption"}
                    and caption_tail(previous, row)):
                row["kind"] = "caption"
            elif row["kind"] == "caption" and not CAPTION.match(row["raw"]):
                row["kind"] = "lesson"
            previous = row
    return book


def read_book(root):
    return restore_prose(read(root / f"book-v{VERSION}.json"))


@dataclass
class Line:
    rect: tuple
    size: float
    value: str
    block: int

    @property
    def y(self):
        return self.rect[1]

    @property
    def label(self):
        return self.value.lower().strip(" :")


def extract(page):
    import pymupdf as pdf
    flags = pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES & ~pdf.TEXT_PRESERVE_LIGATURES
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", ()):
            spans = line["spans"]
            value = "".join(s["text"] for s in spans).strip()
            if value:
                yield Line(line["bbox"], max(s["size"] for s in spans), value, block["number"])


def borders(page):
    """Thin horizontal rules underneath OpenStax interactive panels."""
    width = page.cropbox.width
    return sorted(r[1] for item in page.get_cdrawings() for r in [item["rect"]]
                  if r[2] - r[0] > width * .73 and r[3] - r[1] < 2.5)


def reading_order(lines, width):
    # A chapter review often starts below two columns of definitions.
    # Each heading creates a separate band BEFORE left/right ordering.
    left = [l for l in lines if l.rect[2] < width * .51]
    right = [l for l in lines if l.rect[0] > width * .50]
    if (len(left) >= 2 and len(right) >= 2 and len(left) + len(right) == len(lines)
            and max(min(x.y for x in left), min(x.y for x in right)) <
                min(max(x.y for x in left), max(x.y for x in right))):
        return (sorted(left, key=lambda l: (round(l.y), l.rect[0])) +
                sorted(right, key=lambda l: (round(l.y), l.rect[0])))
    return sorted(lines, key=lambda l: (round(l.y), l.rect[0]))


def outline(doc):
    entries = [(n, float(info["to"].y) if hasattr(info.get("to"), "y") else 0.,
                level, normalize(t)) for level, t, n, info in doc.get_toc(simple=False)
               if 1 <= n <= doc.page_count and t.strip() and info.get("kind") == 1]
    counts = Counter(t.lower() for _, _, _, t in entries)
    numbered = [(n, y, t) for n, y, _, t in entries if CHAPTER.match(t)]
    structured = (len(numbered) >= 2 and counts["key terms"] >= 2
                  and counts["chapter review"] >= 2)
    chapters = numbered or [(n, y, t) for n, y, lv, t in entries
                            if lv == 1 and t.lower() not in SECTIONS]
    chapters.sort()
    marks = defaultdict(list)
    for n, y, _, t in entries:
        if t.lower() in SECTIONS:
            marks[n].append((y, t.lower()))
    if structured:
        end = next((n for n, _, lv, t in entries if lv == 1 and n > chapters[-1][0]
                    and t.lower() in ("references", "index", "answer key")), None)
        if end:
            chapters.append((end, 0, "Back matter"))
    return chapters, marks, structured


def add_rows(chapter, lines, n, kind, metrics):
    """Store original text and the enclosing PDF coordinates, even for muted material."""
    if not lines:
        return
    group = []
    marker = None

    def emit():
        if not group:
            return
        raw = "\n".join(l.value for l in group)
        candidate = raw
        if chapter["rows"]:
            prior = chapter["rows"][-1]
            if (prior["page"] + 1 == n and prior["kind"] == marker and
                    re.search(r"(?i)\(https?://[^)\s]+/$", prior["raw"])):
                # A trailing link fragment may start the next physical page. Keep
                # the page's original wording and exclude just the fragment.
                candidate = re.sub(r"^[\w.%-]+\)\s*", "", raw, count=1)
                if candidate != raw:
                    metrics["cross_page_links"] += 1
        text = clean(candidate)
        if ADDRESS.search(normalize(raw)):
            metrics["masked"] += 1
        box = [round(fn(line.rect[i] for line in group), 2)
               for i, fn in enumerate([min, min, max, max])]
        key = f"{n}:{metrics['rows']}"
        metrics["rows"] += 1
        # Keep the same block boundaries as v4. "Figure 5 shows..." can be
        # the start or middle of an ordinary paragraph, including after a page turn.
        role = "lesson" if marker == "caption" and not CAPTION.match(raw) else marker
        chapter["rows"].append(dict(id=key, page=n, kind=role, raw=raw, text=text,
                                    box=box, words=len(text.split())))
        group.clear()

    for line in lines:
        tag = kind
        if kind == "lesson" and (line.value.upper().startswith(("FIGURE ", "TABLE "))
                                 or (marker == "caption" and group and group[-1].block == line.block)):
            tag = "caption"
        # Some exporters put just the last URL component in a separate text block.
        wrapped = (group and re.search(r"(?i)(?:https?://|www\.)\S*[/=#?&_-]$", group[-1].value)
                   and re.match(r"^[\w.%~+/-]+[)\]?#&]", line.value))
        if group and not wrapped and (marker != tag or group[-1].block != line.block
                      or (line.size >= 11 and abs(group[-1].size - line.size) > 1)
                      or line.value.startswith("•")):
            emit()
        marker = tag
        group.append(line)
    emit()


def panel(chapter, spans, metrics):
    # Keep self-contained opening facts where a box also contains instructions.
    metrics["panels"] += 1
    if len(spans) > 1:
        metrics["cross_page"] += 1
    first = True
    for n, lines in spans:
        start = len(chapter["rows"])
        add_rows(chapter, lines, n, "activity", metrics)
        for row in chapter["rows"][start:]:
            value = normalize(row["raw"])
            if value.upper() == "INTERACTIVE LINK" or not first:
                continue
            first = False
            if DIRECTIVE.match(value) or not re.match(r"^[A-Z]", value):
                continue
            dest = ADDRESS.search(value)
            before = value[:dest.start()] if dest else value
            prefix = re.match(r"^(.+[.?!])(?:\s|$)", before)
            if prefix and not re.search(r"(?i)\b(?:watch|visit|click|video|animation|interactive link)\b", prefix[1]):
                fact = clean(prefix[1])
                if fact and row["text"].startswith(fact):
                    # Split the displayed text too, so restoring the activity never repeats its introduction.
                    index = chapter["rows"].index(row, start)
                    intro = dict(row, id=row["id"] + ":intro", kind="lesson", raw=prefix[1],
                                 text=fact, words=len(fact.split()))
                    row["raw"] = value[len(prefix[1]):].lstrip()
                    row["text"] = clean(row["raw"])
                    row["words"] = len(row["text"].split())
                    chapter["rows"].insert(index, intro)
                    metrics["openings"] += 1


def inspect_document(doc, path, progress):
    if doc.needs_pass:
        raise StudioError("This PDF is locked. Open an unlocked copy.")
    if not doc.is_pdf or not doc.page_count:
        raise StudioError("Choose a PDF with at least one readable page.")
    starts, marks, structured = outline(doc)
    title = normalize(doc.metadata.get("title") or path.stem)[:180] or "Untitled book"
    by_page = defaultdict(list)
    for p, y, name in starts:
        by_page[p].append((y, name))
    chapters, missing, boundaries = [], [], []
    metrics = Counter()
    chapter = None
    kind = "extra" if structured else "lesson"
    pending = None
    for n, page in enumerate(doc, 1):
        if n == 1 or n % 10 == 0 or n == doc.page_count:
            progress(n, doc.page_count, "Finding chapters and reading order")
        width, height = page.cropbox.width, page.cropbox.height
        lines = list(extract(page))
        if structured:
            lines = [l for l in lines if .051 * height <= l.y <= .945 * height]
        else:
            lines = [l for l in lines if not ((l.y < height * .07 or l.y > height * .92)
                                             and re.fullmatch(r"(?:Page )?\d+(?: of \d+)?", l.value, re.I))]
        if not lines:
            missing.append(n)
        events = []
        for j, (y, name) in enumerate(by_page[n]):
            match = next((l for l in lines if l.label == name.lower() or
                          (CHAPTER.match(name) and l.label == CHAPTER.match(name)[0].lower())), None)
            top = match.y if match else y
            if j == 0 and (structured or top < .14 * height or not chapter):
                top = 0.
            events.append((top, 0, name))
        for target, label in marks[n]:
            choices = [l for l in lines if l.label == label and abs(l.y - target) <= 8]
            if choices:
                heading = min(choices, key=lambda l: abs(l.y - target))
                events.append((heading.y, 1, label))
                boundaries.append([n, round(heading.y, 2), label])
            else:
                # No confirmed heading. Do not extend a suppression into the new section.
                events.append((target, 1, "unconfirmed"))
                metrics["unconfirmed"] += 1
        rules = []
        if structured and (pending or any(l.value == "INTERACTIVE LINK" for l in lines)):
            rules = borders(page)
            for l in lines:
                if l.value == "INTERACTIVE LINK":
                    events.append((l.y, 2, "start"))
                    end = next((y for y in rules if y > l.y + 1), None)
                    if end is not None:
                        events.append((end, 2, "stop"))
            if pending:
                events.append((rules[0] if rules else 0, 2, "stop"))
        if chapter is None and not any(top <= 0 and order == 0 for top, order, _ in events):
            chapter = dict(title="Front matter" if structured else title, rows=[])
            chapters.append(chapter)
        prev = float("-inf")
        for top, order, token in sorted(events) + [(float("inf"), 3, "")]:
            section = reading_order([l for l in lines if prev <= l.y < top], width)
            if section:
                if pending is not None:
                    pending.append((n, section))
                else:
                    add_rows(chapter, section, n, kind, metrics)
            prev = top
            if order == 3:
                continue
            if pending is not None:
                if pending:
                    panel(chapter, pending, metrics)
                pending = None
            if order == 0:
                chapter = dict(title=token, rows=[])
                chapters.append(chapter)
                kind = "extra" if structured and token == "Back matter" else "lesson"
            elif order == 1:
                kind = SECTIONS.get(token, "lesson")
            elif token == "start":
                pending = []
    if pending:
        panel(chapter, pending, metrics)
    chapters = [c for c in chapters if c["rows"]]
    if not chapters:
        raise StudioError("No selectable text was found. This edition needs OCR before it can be narrated.")
    return dict(version=VERSION, title=title, pages=doc.page_count, structured=structured, missing=missing,
                chapters=chapters, metrics=dict(metrics), boundaries=boundaries)


def scan(path, progress):
    import pymupdf
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise StudioError("Choose a readable PDF file.")
    progress(0, 1, "Checking the PDF")
    signature = path.stat()
    key = digest(path)
    target = project(key) / f"book-v{VERSION}.json"
    if not target.exists():
        with pymupdf.open(path) as doc:
            result = inspect_document(doc, path, progress)
        if path.stat().st_mtime_ns != signature.st_mtime_ns:
            raise StudioError("The PDF changed during import. Please reopen it.")
        write(target, result)
    write(project(key) / "source.json", dict(pdf=str(path.resolve())))
    return key

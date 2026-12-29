"""Speech policy shared by the reader, the editor and both speech workers."""
import re
from storage import StudioError

KINDS = {
    "lesson": "Lessons",
    "table_summary": "Table overviews",
    "recap": "Chapter recaps",
    "terms": "Key terms",
    "quiz": "Questions",
    "activity": "Web activities",
    "caption": "Captions",
    "table": "Raw table cells",
    "extra": "Front and back matter",
}
PRESETS = {
    "Drive": ["lesson", "table_summary", "recap"],
    "Study": ["lesson", "table_summary", "recap", "terms", "quiz", "activity", "caption", "extra"],
    "Recaps": ["recap"],
}
COMPOUND_PREFIXES = {
    "non", "anti", "self", "pre", "post", "semi", "co", "ex", "mid", "multi",
    "high", "low", "long", "short", "cross", "well", "full", "half", "two",
    "three", "four", "x", "t", "b", "c", "d", "l", "r",
}

# Mask destinations, never annotation labels. Keep sentence punctuation outside a URL.
DOMAIN = r"(?:[a-z0-9-]+\.)+(?:org|com|net|edu|gov|mil|int|info|io|me|co|us|uk|ca|au|de|fr|ai|app|dev|biz|xyz|online|museum|example|test)\b"
ADDRESS = re.compile(
    r"(?i)(?<![\w@])(?:"
    r"(?:https?|ftp)\s*:\s*/\s*/\s*[^\s<>]+|www\s*\.\s*[^\s<>]+|"
    r"(?:mailto:)?[\w.%+-]+@[\w.-]+\.[a-z]{2,}|"
    r"(?:doi\s*:\s*)?10\.\d{4,9}/[^\s<>]+|"
    + DOMAIN + r"(?:[/?#][^\s<>]*)?)"
)
SUSPECT = re.compile(r"(?i)\b(?:https?\s*:\s*/|www\s*\.|doi\s*:\s*10\.)|[\w.-]+@[\w.-]+\.")
DIRECTIVE = re.compile(
    r"(?i)^(?:\d+\s*[.)]\s*)?(?:(?:please|now)\s+)?"
    r"(?:visit|watch|view|click|go to|follow|explore|access|check out|listen to|"
    r"(?:read|see|open|use|try)\s+(?:the|this|a|these)\s+(?:web|site|link|video|article|interactive|simulation|animation|online))\b"
)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"‘])")
SPOKEN_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=\(?[A-Z0-9“"‘])')


def _rejoin_line_hyphen(match):
    left, right = match.group(1), match.group(2)
    if left.lower() in COMPOUND_PREFIXES:
        return f"{left}-{right}"
    return f"{left}{right}"


def normalize(text):
    # Preserve ordinary line breaks as spaces, except inside a wrapped destination or hyphenated word.
    text = text.replace("\u00ad", "").replace("\u200b", "").replace("\r", "")
    text = re.sub(r"(?i)\b(ht|htt|http)\s*\n\s*(?=t?ps?:|s?:)", r"\1", text)
    text = re.sub(r"(?i)(\w)\.\s*\n\s*(?=(?:org|com|edu|gov|net)\b)", r"\1.", text)
    text = re.sub(r"(?i)((?:https?://|www\.)\S*?[/#?&=._%-])\s*\n\s*(?=\w)", r"\1", text)
    text = re.sub(r"(?i)(https?://\S+)\s*\n\s*(?=[a-z0-9_-]+[/?#=&])", r"\1", text)
    text = re.sub(r"(?i)\b(https?)\s*:\s*/\s*/\s*", r"\1://", text)
    # Rejoin PDF end-of-line word breaks (e.g. "sub-\ndivided" -> "subdivided", "high-\nfrequency" -> "high-frequency")
    text = re.sub(r"\b([A-Za-z]{2,})-\s*\n\s*([a-z]{2,})\b", _rejoin_line_hyphen, text)
    return " ".join(text.split()).strip()


def mask(match):
    token = match.group()
    tail = ""
    while token and (token[-1] in ".,;:!?\"’”" or
                     (token[-1] == ")" and token.count(")") > token.count("(")) or
                     (token[-1] == "]" and token.count("]") > token.count("["))):
        tail = token[-1] + tail
        token = token[:-1]
    return " " + tail


def clean(raw):
    s = normalize(raw)
    if ADDRESS.search(s):
        kept = []
        for part in SENTENCE.split(s):
            if ADDRESS.search(part):
                if DIRECTIVE.match(part) or re.match(
                        r"(?i)^if you are unfamiliar .+?a version is available on\b", part):
                    continue
                part = ADDRESS.sub(mask, part)
                part = re.sub(r"\(\s*\)|\[\s*\]", " ", part)
                part = re.sub(r"(?i)\s+(?:at|on|via|from|see|available at)\s*(?=[.,!?;]|$)", "", part)
            kept.append(part)
        s = " ".join(kept)
    s = re.sub(r"\s+([,.!?;:])", r"\1", " ".join(s.split()))
    return s if any(ch.isalnum() for ch in s) else ""


def speech(raw):
    spoken = clean(raw)
    if not spoken or ADDRESS.search(spoken) or SUSPECT.search(spoken):
        raise StudioError("This passage has an incomplete link or no words. Edit or skip it before narrating.")
    return spoken


def clause_cut(sentence, limit):
    """Use a pause near the budget, outside parenthetical asides and quoted lists."""
    floor = int(limit * .60)
    breaks, conjunctions = [], []
    depth = 0
    for i, char in enumerate(sentence[:limit + 1]):
        if char in "([“":
            depth += 1
        elif char in ")]”":
            depth = max(0, depth - 1)
        elif char == " " and i >= floor and not depth:
            if sentence[i-1] in ",;:—":
                breaks.append(i)
            elif sentence.startswith((" and ", " or ", " but ", " because ", " which ", " while "), i):
                conjunctions.append(i)
    candidates = breaks or conjunctions
    if candidates:
        # A little more context helps the next take when a long sentence
        # otherwise ends with just one or two words on their own.
        return next((i for i in reversed(candidates) if len(sentence) - i >= 48), candidates[-1])
    return sentence.rfind(" ", 0, limit + 1)


def parts(text, limit=320, prefer_clauses=True):
    """Bound inference length without dropping the tail of long sentences."""
    current = ""
    # A complete sentence in parentheses is a good place to pause. Otherwise
    # a long aside may push just its last word into a recording of its own.
    boundaries = SPOKEN_SENTENCE if prefer_clauses else SENTENCE
    for sentence in boundaries.split(text):
        if len(current) + len(sentence) + 1 > limit and current:
            yield current
            current = ""
        while len(sentence) > limit:
            cut = (clause_cut(sentence, limit) if prefer_clauses
                   else sentence.rfind(" ", 0, limit + 1))
            if cut < 1:
                cut = limit
            yield sentence[:cut]
            sentence = sentence[cut:].lstrip()
        current = (current + " " + sentence).strip()
    if current:
        yield current


def defaults(book):
    return dict(
        kinds=PRESETS["Drive"][:], first=1, last=book["pages"],
        chapters=list(range(len(book["chapters"]))), overrides={}, edits={}, takes={},
        table_summaries=True, smooth_refs=True,
    )


def includes(row, prefs):
    if row["id"] in prefs.get("overrides", {}):
        return bool(prefs["overrides"][row["id"]])
    kind = row["kind"]
    kinds = prefs.get("kinds", [])
    if kind == "table_summary":
        if prefs.get("table_summaries") is False:
            return False
        if "table_summary" in kinds:
            return True
        # Seamless migration for older saved prefs (before table_summary existed)
        return ("table_summaries" not in prefs) and ("lesson" in kinds)
    return kind in kinds


def wording(row, prefs):
    return prefs["edits"].get(row["id"], row["text"])


def selection(book, prefs):
    chosen = set(prefs["chapters"])
    for i, chapter in enumerate(book["chapters"]):
        if i not in chosen:
            continue
        chosen_rows = [r for r in chapter["rows"] if prefs["first"] <= r["page"] <= prefs["last"]
                       and includes(r, prefs) and wording(r, prefs)]
        if chosen_rows:
            yield i, chapter["title"], chosen_rows

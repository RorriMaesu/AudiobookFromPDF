"""Compile a reversible spoken script for a single chapter, before any voice is loaded."""
from collections import Counter
from dataclasses import dataclass
import re

from medical import active
from policy import ADDRESS, SUSPECT, parts, speech, wording
from storage import StudioError

# Only activate an ambiguous short form if this chapter explicitly defines it.
TERMS = {
    "CO": "cardiac output", "HR": "heart rate", "SV": "stroke volume",
    "EDV": "end diastolic volume", "ESV": "end systolic volume",
    "AV": "atrioventricular", "SA": "sinoatrial", "MI": "myocardial infarction",
    "NE": "norepinephrine", "ECG": "electrocardiogram",
    "CPR": "cardiopulmonary resuscitation",
}
PLURALS = {"HR", "SV", "EDV", "ESV", "MI", "ECG"}
DEFINITIONS = {
    key: re.compile(r"(?i:\b" + phrase.replace(" ", r"[ -]") + r")\s*\(" + key + r"\)")
    for key, phrase in TERMS.items()
}
BODY = {"lesson", "recap", "table_summary"}
PAREN_REF_RE = re.compile(
    r"\s*\(\s*(?:(?:also\s+)?see\s+|compare\s+(?:with\s+)?)?"
    r"(?:fig(?:ures?|s)?\.?|tables?\.?)\s+\d+(?:\.\d+)+(?:\s*[a-z])?"
    r"(?:\s*(?:,|and|&|to|–|-)\s*(?:(?:fig(?:ures?|s)?\.?|tables?\.?)\s+)?\d+(?:\.\d+)+(?:\s*[a-z])?)*\s*\)",
    re.I,
)
GLOSSARY_LEAD_RE = re.compile(
    r"^([A-Z][a-z]+(?:\s+[a-zA-Z]+){0,2}(?:\s*\([^)]{2,28}\))?)\s+"
    r"(Describes|Refers|Indicates|Means|Contains|Produces|Divides|Separates|Covers|Connects|Forms|Represents|Consists)\b"
)
CALLOUT_MAP = {
    "EVERYDAY CONNECTION": "Everyday Connection",
    "HOMEOSTATIC IMBALANCES": "Homeostatic Imbalances",
    "CAREER CONNECTION": "Career Connection",
    "INTERACTIVE LINK": "Interactive Link",
    "DISORDERS OF THE...": "Disorders of the",
    "AGING AND THE...": "Aging and the",
    "INTRODUCTION": "Introduction",
}
MAJOR_SECTION = re.compile(r"^\d+\.\d+\s+[A-Z]")
UNITS = {
    "bpm": "beat per minute", "mV": "millivolt", "ms": "millisecond",
    "mL": "milliliter", "L": "liter", "cm": "centimeter", "mm": "millimeter",
    "m2": "square meter", "m²": "square meter",
    "cm2": "square centimeter", "cm²": "square centimeter",
    "mm2": "square millimeter", "mm²": "square millimeter",
    "m3": "cubic meter", "m³": "cubic meter",
    "cm3": "cubic centimeter", "cm³": "cubic centimeter",
    "kg": "kilogram", "lb": "pound", "mg": "milligram", "µg": "microgram", "μg": "microgram",
    "mL/min": "milliliter per minute", "L/min": "liter per minute",
    "mmHg": "millimeter of mercury", "Hz": "hertz", "%": "percent",
}
NUMBER = r"\d+(?:\.\d+)?"
MEASURE = re.compile(
    rf"(?<![\w.])([−–+\-]?{NUMBER})(?:\s*([–-])\s*([−+\-]?{NUMBER}))?"
    r"(\s*|-)(mL/\s*min|L/\s*min|mm\s*Hg|bpm|mV|ms|mL|L|cm[23²³]|mm[2²]|m[23²³]|cm|mm|kg|lb|mg|[μµ]g|Hz|%)(?![\w/])")
EQUATION = re.compile(r"\b([A-Z]{2,4})\s*=\s*([A-Z]{2,4})\s*([×–−-])\s*([A-Z]{2,4})\b")
ION = re.compile(r"(?<!\w)(Ca2\+|Na\+|K\+|Cl−|Cl-)(?!\w)")
ION_NAMES = {"Ca2+": "calcium two plus", "Na+": "sodium plus", "K+": "potassium plus",
             "Cl−": "chloride minus", "Cl-": "chloride minus"}
END = re.compile(r"""[.!?]["'”’)\]]*$""")
SECTION = re.compile(r"^(?:chapter\s+\d+\b|\d+\.\d+\s+[A-Z]|chapter review$)", re.I)


def settings(prefs, structured):
    return dict(units=prefs.get("units", structured), terms=prefs.get("terms", structured),
                flow=prefs.get("flow", True), pace=prefs.get("pace", "Natural"),
                smooth_refs=prefs.get("smooth_refs", True),
                table_summaries=prefs.get("table_summaries", True),
                replacements=prefs.get("replacements", {}), folded_terms=prefs.get("folded_terms", []))


def signed(number):
    if number.startswith("+"):
        return "plus " + number[1:]
    if number.startswith(("−", "–", "-")):
        return "minus " + number[1:]
    return number


def measure(match):
    left, dash, right, separator, raw = match.groups()
    unit = UNITS[raw.replace(" ", "")]
    if (separator != "-" and (dash or not re.fullmatch(r"[−–+\-]?1(?:\.0+)?", left))
            and unit not in ("hertz", "percent")):
        if unit.startswith(("square ", "cubic ")):
            unit = unit + "s"
        else:
            noun, sep, suffix = unit.partition(" ")
            unit = noun + "s" + sep + suffix
    return signed(left) + (" to " + signed(right) if dash else "") + " " + unit


def can_fold(source):
    # Mixed-case units and short abbreviations such as CO have other meanings.
    return (len(source) >= 4 and not (source.isupper() and len(source) <= 6)
            and source not in UNITS
            and all(ch.isalpha() or ch in " '-’" for ch in source))


def custom_rules(pairs, folded=()):
    result = {}
    for source, target in pairs:
        source, target = source.strip(), target.strip()
        if not source and not target:
            continue
        if not source or not target or len(source) > 64 or len(target) > 120:
            raise StudioError("Enter both a term (up to 64 characters) and a pronunciation (up to 120).")
        if source in result:
            raise StudioError("Each written term can have only one pronunciation.")
        if not any(c.isalnum() for c in source) or not any(c.isalnum() for c in target):
            raise StudioError("Each term and pronunciation needs at least one letter or number.")
        if any(ADDRESS.search(x) or SUSPECT.search(x) or any(c in x for c in "<>\r\n")
               for x in (source, target)):
            raise StudioError("Use plain words without links, line breaks or markup.")
        result[source] = target
    if len(result) > 512:
        raise StudioError("Use up to 512 personal pronunciation rules per book.")
    spellings = Counter(name.casefold() for name in result)
    for term in set(folded).intersection(result):
        if not can_fold(term):
            raise StudioError("Keep exact capitalization for abbreviations, numbers and symbols.")
        if spellings[term.casefold()] > 1:
            raise StudioError("Two rules cover the same capitalization. Keep one or use exact case.")
    return result


def rule_pattern(keys, folded=()):
    if not keys:
        return None
    alternatives = []
    for key in sorted(keys, key=len, reverse=True):
        pattern = re.escape(key)
        alternatives.append(f"(?i:{pattern})" if key in folded else pattern)
    return re.compile(r"(?<!\w)(?:" + "|".join(alternatives) + r")(?!\w)")


class Pronunciation:
    def __init__(self, chapter, prefs, structured):
        self.options = settings(prefs, structured)
        self.learned = {}
        if self.options["terms"]:
            evidence = " ".join(r["text"] for r in chapter["rows"] if r["kind"] in BODY)
            for code, pattern in DEFINITIONS.items():
                if pattern.search(evidence):
                    self.learned[code] = TERMS[code]
                    if code in PLURALS:
                        self.learned[code + "s"] = TERMS[code] + "s"
        folded = set(self.options["folded_terms"])
        self.custom = custom_rules(self.options["replacements"].items(), folded)
        automatic = active(prefs)
        self.custom.update(automatic)
        folded.update(automatic)
        self.folded = {k.casefold(): k for k in folded if k in self.custom}
        self.matcher = rule_pattern({**self.learned, **self.custom}, folded)
        self.personal = rule_pattern(self.custom, folded) if self.learned else None

    def custom_key(self, token):
        return token if token in self.custom else self.folded.get(token.casefold())

    def automatic(self, match):
        token = match[0]
        # Let listeners hear the short form when it is first introduced.
        if match.start() and match.string[match.start()-1] == "(" and match.string[match.end():match.end()+1] == ")":
            return " ".join(token)
        term = self.learned.get(token, token)
        if match.start() == 0 or match.string[:match.start()].rstrip().endswith((".", "?", "!")):
            term = term.capitalize()
        return term

    def expand(self, match):
        key = self.custom_key(match[0])
        if key is not None:
            return self.custom[key]
        term = self.automatic(match)
        if self.personal:
            # Apply personal pronunciation to automatic expansions, never to
            # the output of another personal rule.
            term = self.personal.sub(lambda m: self.custom.get(self.custom_key(m[0]), m[0]), term)
        return term

    def formula(self, match):
        left, a, op, b = match.groups()
        if all(code in self.learned for code in (left, a, b)):
            return f"{left} equals {a} {'times' if op == '×' else 'minus'} {b}"
        return match[0]

    def prepare(self, row, prefs):
        value = speech(wording(row, prefs))
        edited = row["id"] in prefs.get("edits", {})
        if self.options["flow"]:
            is_bullet = value.startswith("•")
            value = value.removeprefix("•").strip()
            # Normalize ALL-CAPS textbook callout box headers into warm spoken title case
            if not edited and value.upper() in CALLOUT_MAP:
                value = CALLOUT_MAP[value.upper()]
            # Insert a natural colon pause on unpunctuated bold glossary items ("Anterior (or ventral) Describes...")
            if is_bullet and not edited:
                gm = GLOSSARY_LEAD_RE.match(value)
                if gm:
                    value = f"{gm.group(1)}: {gm.group(2).lower()}{value[gm.end():]}"
            # A heading and its paragraph can share one PDF text block.
            first, delim, body = row["raw"].partition("\n")
            if (delim and not edited and len(first) < 82 and
                    value.startswith(first + " ") and body[:1].isupper() and
                    re.fullmatch(r"[A-Z][A-Za-z ':&-]+", first) and
                    (first.isupper() or all(word[0].isupper() or word in {"of", "the", "in", "and", "to"}
                                           for word in first.split()))):
                value = first + ". " + value[len(first):].lstrip()
        # Smooth out parenthetical-only print pointers like "(see Figure 1.12)" in TTS speech
        # while video.py still reads the original un-smoothed source row to sync that exact diagram!
        if self.options.get("smooth_refs", True) and not edited and row.get("kind") == "lesson":
            smoothed = PAREN_REF_RE.sub("", value)
            if smoothed != value:
                smoothed = re.sub(r"\s+([,.!?;:])", r"\1", " ".join(smoothed.split())).strip()
                if any(ch.isalnum() for ch in smoothed):
                    value = smoothed
        value = EQUATION.sub(self.formula, value)
        if self.options["units"]:
            value = MEASURE.sub(measure, value)
            value = re.sub(r"(?<!\w)(\d+(?:\.\d+)?)–(\d+(?:\.\d+)?)\b", r"\1 to \2", value)
            value = ION.sub(lambda m: ION_NAMES[m[0]], value)
        return value

    def line(self, row, prefs):
        value = self.prepare(row, prefs)
        if self.matcher:
            value = self.matcher.sub(self.expand, value)
        if self.learned:
            value = re.sub(r"\b([Aa])n (?=(?:heart rate|stroke volume|myocardial infarction|sinoatrial|norepinephrine)\b)",
                           r"\1 ", value)
            value = re.sub(r"\b([Aa]) (?=(?:electrocardiogram|end diastolic volume|end systolic volume|atrioventricular)\b)",
                           r"\1n ", value)
        return speech(value)


@dataclass(frozen=True)
class Piece:
    text: str
    ids: tuple
    pages: tuple
    after: str


def continuation(previous, row, before, after):
    if previous["kind"] == "table_summary" or row["kind"] == "table_summary":
        return False
    if previous["kind"] != row["kind"] or row["kind"] not in BODY:
        return False
    if row["page"] - previous["page"] not in (0, 1) or END.search(before):
        return False
    if row["text"].startswith("•"):
        return False
    if before.endswith((":", "...")) or SECTION.match(before):
        return False
    if previous["text"].startswith("•"):
        # This PDF uses hanging indents for wrapped learning objectives & directional terms.
        a, b = previous.get("box"), row.get("box")
        starts_lower = after.lstrip('“"‘(')[:1].islower()
        if not (a and b and starts_lower and len(before.split()) >= 4):
            return False
        if previous["page"] == row["page"]:
            return bool(4 < b[0] - a[0] < 24 and -2 <= b[1] - a[3] <= 4)
        # Wrapped bullet continuing cleanly onto the top of the next page
        return bool(row["page"] == previous["page"] + 1 and a[3] > 660 and b[1] < 110)
    if re.search(r"\((?:see\s*)?$", before, re.I) or re.match(r"^(?:Figure|Table) \d", after):
        return True
    if len(before.split()) < 4:
        return False
    if after.lstrip('“"‘(')[:1].islower():
        return True
    # A recap sometimes crosses columns immediately before an abbreviation.
    a, b = previous.get("box"), row.get("box")
    return bool(a and b and a[3] > 680 and b[1] < a[1]
                and (previous["page"] != row["page"] or b[0] > a[2])
                and re.search(r"\b(?:to|of|the|a|an|and|or|in|from|by|with)$", before, re.I)
                and re.match(r"^[A-Z]{2,6} [a-z]", after))


def split_group(group, prefer_clauses=True, next_is_major_section=False, smooth_refs=False, edits=()):
    combined, spans = "", []
    for row, text in group:
        if combined:
            combined += " "
        spans.append((len(combined), len(combined) + len(text), row))
        combined += text
    # Also smooth parenthetical print refs that spanned two PDF blocks (e.g. "(see" + "Figure 1.15)")
    if (smooth_refs and len(group) > 1
            and all(r.get("kind") == "lesson" and r["id"] not in edits for r, _ in group)):
        smoothed = PAREN_REF_RE.sub("", combined)
        if smoothed != combined:
            smoothed = re.sub(r"\s+([,.!?;:])", r"\1", " ".join(smoothed.split())).strip()
            if any(ch.isalnum() for ch in smoothed):
                # Map spans cleanly to the smoothed string
                combined = smoothed
                spans = [(0, len(combined), r) for r, _ in group]
    cursor = 0
    for part in parts(combined, prefer_clauses=prefer_clauses):
        i = combined.index(part, cursor)
        cursor = i + len(part)
        members = [r for start, end, r in spans if start < cursor and end > i]
        if cursor < len(combined):
            after = "sentence" if END.search(part) else "phrase"
        elif next_is_major_section:
            # Give major numbered section transitions a calm musical breath so music blooms briefly!
            after = "section"
        elif members[0].get("kind") == "table_summary":
            after = "table"
        elif members[0]["raw"].strip().upper() in CALLOUT_MAP:
            after = "callout"
        elif members[0]["text"].startswith("•"):
            after = "item"
        elif SECTION.match(part) or (len(part.split()) <= 8 and not END.search(part)):
            after = "heading"
        else:
            after = "paragraph"
        yield Piece(part, tuple(r["id"] for r in members), tuple(r["page"] for r in members), after)


def _is_major_section_heading(row, text):
    return bool(
        row.get("kind") == "lesson"
        and MAJOR_SECTION.match(text)
        and len(text) <= 110
        and not END.search(text)
    )


def compile_chapter(chapter, rows, prefs, structured, legacy=False):
    speaker = Pronunciation(chapter, prefs, structured)
    if legacy:
        speaker.personal = None
    prefer_clauses = speaker.options["flow"] and not legacy
    smooth = bool(speaker.options.get("smooth_refs", True))
    edits = prefs.get("edits", {})
    group = []
    for row in rows:
        try:
            text = speaker.line(row, prefs)
        except StudioError as exc:
            raise StudioError(f"Page {row['page']}. {exc}") from exc
        if group:
            previous, before = group[-1]
            if not speaker.options["flow"] or not continuation(previous, row, before, text):
                next_major = speaker.options["flow"] and _is_major_section_heading(row, text)
                yield from split_group(group, prefer_clauses, next_is_major_section=next_major,
                                       smooth_refs=smooth, edits=edits)
                group = []
        group.append((row, text))
    if group:
        yield from split_group(group, prefer_clauses, smooth_refs=smooth, edits=edits)

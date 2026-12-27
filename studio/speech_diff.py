"""Comparison only. Never substitute the recognizer's version into the spoken script."""
from decimal import Decimal
from difflib import SequenceMatcher
import re

from medical import GUIDE
from narration import TERMS

NUMERALS = {word: str(i) for i, word in enumerate((
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen").split())}
SCALES = {"thousand": 1000, "million": 1000000, "billion": 1000000000}
INITIALS = re.compile(r"\b(?:" + "|".join(r"[ .-]+".join(code) for code in
                      (*TERMS, "BPM", "DNA", "RNA", "ATP", "EKG", "MRI", "CT", "PNS", "CNS", "CSF")) + r")\b")
# Canonicalize only following a number. Keep each physical unit distinct.
MEASUREMENTS = {
    "kg": "kilogram", "lb": "pound", "lbs": "pound", "μg": "microgram",
    "mcg": "microgram", "mg": "milligram", "g": "gram",
    "ml": "milliliter", "l": "liter", "cm": "centimeter", "mm": "millimeter",
    "ms": "millisecond", "mv": "millivolt", "mmhg": "millimeter of mercury",
    "bpm": "beat per minute", "hz": "hertz",
}
UNITS = set(MEASUREMENTS.values()) | {"beat", "minute", "second", "percent"}
NUMBER = re.compile(r"\d+(?:\.\d+)?")
MEANING = frozenset("no never not without cannot absent before after left right increase decrease "
                    "increases decreases above below higher lower more less".split())
LABELS = ("No transcript", "Quantity", "Meaning", "Missing", "Extra", "Wording", "Matched")
COMPOUNDS = re.compile(r"\b(?:(?:pre|after)[ -]load|brain[ -]stem|heart[ -]strings?|hemi[ -]blocks?|"
                       r"chemo[ -]receptors?|blood[ -]stream|heart[ -]beats?)\b")
NERVE_NUMBERS = {v: str(i) for i, v in enumerate("I II III IV V VI VII VIII IX X XI XII".split(), 1)}


def label_number(match):
    kind, major, minor = match.groups()
    major, minor = NUMERALS.get(major, major), NUMERALS.get(minor, minor)
    if major.isdecimal() and minor.isdecimal():
        return f"{kind} {major}.{minor}"
    return match[0]


def tokens(text):
    text = INITIALS.sub(lambda m: re.sub("[ .-]", "", m[0]), text)
    # Restrict ambiguous number formats to the labels that disambiguate them.
    text = re.sub(r"\b(?i:cranial nerve) ([IVX]+)\b",
                  lambda m: "cranial nerve " + NERVE_NUMBERS.get(m[1], m[1]), text)
    text = text.casefold().replace("’", "'")
    text = re.sub(r"\b(table|figure|section) (\w+) point (\w+)\b",
                  label_number, text)
    text = re.sub(r"(?<=\d)°", " degrees ", text)
    text = re.sub(r"\bgrey\b", "gray", text)
    text = COMPOUNDS.sub(lambda m: re.sub("[ -]", "", m[0]), text)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"(?<=\d)[–-](?=\d)", " to ", text)
    text = re.sub(r"(?<!\w)[−-](?=\d)", "minus ", text)
    text = re.sub(r"(?<!\w)\+(?=\d)", "plus ", text)
    text = text.replace("%", " percent ").replace("=", " equals ").replace("×", " times ")
    text = re.sub(r"\b(ml|l)/\s*min\b", r"\1 per minute", text)
    text = re.sub(r"\bmm\s+hg\b", "mmhg", text)
    result = []
    for word in re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+(?:'[^\W\d_]+)?", text):
        word = NUMERALS.get(word, word)
        if result and NUMBER.fullmatch(result[-1]):
            if word in SCALES and len(result[-1]) <= 16:
                value = Decimal(result[-1]) * SCALES[word]
                result[-1] = format(value.normalize(), "f")
                continue
            if word in MEASUREMENTS:
                result.extend(MEASUREMENTS[word].split())
                continue
            if word.endswith("s") and word[:-1] in UNITS:
                word = word[:-1]
        result.append(word)
    return result


def compare(expected, heard):
    # Join a hyphenated transcription only when the other text contains that compound.
    def compounds(text, other):
        allowed = set(tokens(other))
        return re.sub(r"\b([A-Za-z]+)-([A-Za-z]+)\b",
                      lambda m: m[1]+m[2] if (m[1]+m[2]).casefold() in allowed else m[0], text)
    a, b = tokens(compounds(expected, heard)), tokens(compounds(heard, expected))
    return [{"expected": " ".join(a[start:end]), "heard": " ".join(b[left:right])}
            for tag, start, end, left, right in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
            if tag != "equal"]


def pronunciation_pairs(rules):
    """Only consider phonetic cues that leave quantities and meaning words alone."""
    for source, cue in rules.items():
        # Don't reinterpret numbers, unit expressions or arbitrary sentence edits.
        # Some tested Windows cues are spelled as single words.
        if (("-" not in cue and GUIDE.get(source) != cue)
                or not re.fullmatch(r"[A-Za-z -]+", cue)
                or not re.fullmatch(r"[A-Za-z'’ -]+", source)):
            continue
        words = tokens(source) + tokens(cue)
        if any(w in MEANING or w in UNITS or w in MEASUREMENTS or NUMBER.fullmatch(w)
               or w in {"plus", "minus", "times", "equals"} for w in words):
            continue
        yield source, cue


def matches_written_term(expected, heard, rules):
    """Accept a normal spelling of a phonetic hint only if the entire clip matches."""
    alternate = expected
    for source, cue in pronunciation_pairs(rules):
        if re.search(r"(?<!\w)" + re.escape(source) + r"(?!\w)", heard, re.I):
            alternate = re.sub(r"(?<!\w)" + re.escape(cue) + r"(?!\w)", lambda _: source, alternate)
    return alternate != expected and not compare(alternate, heard)


def category(item):
    """Review priorities are clues, not a verdict about the narrator."""
    differences = item["changes"]
    if not differences:
        return "Matched"
    if not item.get("heard", "").strip():
        return "No transcript"
    words = {w for diff in differences for key in ("heard", "expected") for w in diff[key].split()}
    if (words & (UNITS | {"minus", "plus", "times", "equals"}) or
            any(NUMBER.fullmatch(w) for w in words)):
        return "Quantity"
    if words & MEANING or any(w.endswith("n't") for w in words):
        return "Meaning"
    if any(not d["heard"] for d in differences):
        return "Missing"
    if any(not d["expected"] for d in differences):
        return "Extra"
    return "Wording"

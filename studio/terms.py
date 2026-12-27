"""Find recurring terms locally, even when the glossary itself stays silent."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import re

from medical import GUIDE, GUIDED, active, glossary
from narration import ION_NAMES, UNITS, TERMS, Pronunciation, custom_rules, rule_pattern
from policy import includes, wording, SUSPECT, ADDRESS
from storage import StudioError

WORD = re.compile(r"\w+")
SENTENCE_END = re.compile(r"""[.!?]["'”’\])]*(?:\s+|$)""")
PLAIN = re.compile(r"[^\W\d_][^\W\d_ '’-]*(?:[ '’-][^\W\d_]+){0,4}")
STOP = frozenset("and the are but for not has had was can may too end any its one site regions "
                 "that this these those which from into with when than their there they also have "
                 "other more most such them over some each between through before after about".split())
COMPONENTS = rule_pattern(GUIDE, GUIDE)


def suggestions(glossary_names, prefs):
    """Offer the pronunciation of known words inside longer, printed glossary labels.

    Never submit a glossary string to the narrator without a manual confirmation.
    Leave phrases containing a personal choice or active correction alone.
    """
    hints = dict(GUIDE)
    protected = {*prefs.get("replacements", {}), *prefs.get("keep_original", ()), *active(prefs)}
    guard = rule_pattern(protected, protected)
    for name in glossary_names.values():
        if " " not in name or name.casefold() in GUIDED or guard and guard.search(name):
            continue
        cue = COMPONENTS.sub(lambda m: GUIDE.get(GUIDED.get(m[0].casefold()), m[0]), name)
        if cue != name and len(cue) <= 120:
            hints[name] = cue
    return hints


def reported_term(item, difference):
    """Group partial recognition differences under the phrase in the *script*."""
    value = difference["expected"].strip()
    if not PLAIN.fullmatch(value) or not 3 <= len(value) <= 64 or value.casefold() in STOP:
        return ""
    for name in GUIDE:
        if (" " in name and re.search(r"\b" + re.escape(value) + r"\b", name, re.I)
                and re.search(r"\b" + re.escape(name) + r"\b", item["expected"], re.I)):
            return name
    match = re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", item["expected"], re.I)
    return match[0] if match else ""


def focus_term(item):
    for diff in item["changes"]:
        source = reported_term(item, diff)
        if source:
            return source
    return ""


def updated(prefs, term, target, flexible, remove=False):
    """Build a validated copy. Neither audition nor cancellation mutates the book."""
    term, target = term.strip(), target.strip()
    rules = prefs.get("replacements", {}).copy()
    folded = set(prefs.get("folded_terms", [])).intersection(rules)
    if remove:
        rules.pop(term, None)
    else:
        rules[term] = target
    folded.discard(term)
    if flexible and not remove:
        folded.add(term)
    rules = custom_rules(rules.items(), folded)
    return dict(replacements=rules, folded_terms=sorted(folded.intersection(rules)))


@dataclass(frozen=True)
class Entry:
    name: str
    count: int
    flags: int
    kind: str


@dataclass(frozen=True)
class Occurrence:
    chapter: int
    row: dict
    start: int
    end: int
    selected: bool
    prepared: str

    def excerpt(self):
        """Keep a short sentence around this occurrence, even on a long PDF page."""
        text = self.prepared
        start = max(0, self.start - 120)
        end = min(len(text), self.end + 110)
        if start:
            start = text.find(" ", start, self.start) + 1 or self.start
        if end < len(text):
            end = max(self.end, text.rfind(" ", self.end, end))
        left = max((m.end() for m in SENTENCE_END.finditer(text[start:self.start])), default=0)
        start += left
        stop = SENTENCE_END.search(text[self.end:end])
        if stop:
            end = self.end + stop.end()
        return text[start:end].strip()


class BookTerms:
    """Rank words in reading order without a model call for every page."""
    def __init__(self, book, prefs, samples=()):
        self.book, self.prefs = book, prefs
        self.rows = []
        self.flags = Counter()
        names = {}
        for item in samples:
            per_clip = set()
            for diff in item["changes"]:
                source = reported_term(item, diff)
                if source:
                    names.setdefault(source.casefold(), source)
                    per_clip.add(source.casefold())
            self.flags.update(per_clip)

        self.glossary = glossary(book)
        self.hints = suggestions(self.glossary, prefs)
        chapters = set(prefs["chapters"])
        for i, chapter in enumerate(book["chapters"]):
            for row in chapter["rows"]:
                if includes(row, prefs):
                    selected = i in chapters and prefs["first"] <= row["page"] <= prefs["last"]
                    self.rows.append((i, row, selected, wording(row, prefs)))

        names.update(self.glossary)
        names.update(GUIDED)
        candidates = {key: value for key, value in names.items()
                      if key in self.glossary or key in GUIDED or self.flags[key] >= 2}
        by_first = defaultdict(list)
        for key in candidates:
            by_first[WORD.match(key)[0]].append(key)
        counts = Counter()
        for _, _, _, text in self.rows:
            line = text.casefold()
            for word in WORD.finditer(line):
                for key in by_first.get(word[0], ()):
                    end = word.start() + len(key)
                    if line.startswith(key, word.start()) and (end == len(line) or not WORD.match(line, end)):
                        counts[key] += 1

        saved = prefs.get("replacements", {})
        existing = {name.casefold() for name in saved}
        self.entries = [Entry(name, counts[name.casefold()], self.flags[name.casefold()], "Saved")
                        for name in saved]
        for key, name in candidates.items():
            if key in existing or not counts[key]:
                continue
            kind = "Reported" if self.flags[key] >= 2 else "Guide" if key in GUIDED else "Glossary"
            self.entries.append(Entry(name, counts[key], self.flags[key], kind))
        self.entries.sort(key=lambda e: (e.kind != "Saved", -e.flags, e.name.casefold() not in GUIDED,
                                         -e.count, e.name.casefold()))

    def find(self, term, flexible):
        """Count eligible uses, including words introduced by chapter-specific expansions."""
        if not term or len(term) > 64 or not any(c.isalnum() for c in term):
            return []
        if ADDRESS.search(term) or SUSPECT.search(term) or any(c in term for c in "<>\r\n"):
            raise StudioError("Enter a plain word or phrase without links or markup.")
        options = updated(self.prefs, term, term, flexible)
        prefs = {**self.prefs, **options}
        # Only inspect possible lines. In particular, MI can add an occurrence
        # of "myocardial" even when that word isn't part of the printed line.
        lower = term.casefold()
        codes = [key for key, value in TERMS.items() if lower in value + "s"]
        code = re.compile(r"\b(?:" + "|".join(codes) + r")s?\b") if codes else None
        units = any(lower in value + "s" for value in (*UNITS.values(), *ION_NAMES.values()))
        compilers = {}
        hits = []
        for i, row, selected, text in self.rows:
            if (lower not in text.casefold() and not (code and code.search(text))
                    and not (units and re.search(r"[\d+−-]", text))):
                continue
            if i not in compilers:
                compilers[i] = Pronunciation(self.book["chapters"][i], prefs, self.book["structured"])
            pron = compilers[i]
            try:
                prepared = pron.prepare(row, prefs)
            except StudioError:
                continue
            for match in pron.matcher.finditer(prepared):
                key = pron.custom_key(match[0])
                if key == term or (key is None and pron.personal and any(
                        pron.custom_key(m[0]) == term for m in pron.personal.finditer(pron.automatic(match)))):
                    hits.append(Occurrence(i, row, *match.span(), selected, prepared))
        return hits

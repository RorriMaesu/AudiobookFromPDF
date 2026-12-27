"""Read-only views of local audio comparisons, grouped by the book's spelling."""
from collections import defaultdict

from medical import active
from narration import rule_pattern
from speech_diff import category, compare, pronunciation_pairs, tokens
from storage import read
from terms import reported_term


def load_review(folder, path):
    report = read(path)
    plan = read(folder / "plan.json", {})
    samples = review_samples(report["samples"], plan.get("settings", {}))
    return samples, report["total"], plan.get("voice")


def review_samples(samples, prefs):
    """Restore unambiguous phonetic cues for navigation, keeping the export intact.

    Only use the rules that were saved with this audio. A different narrator or
    a correction saved after export must not change what an old report shows.
    """
    rules = {**active(prefs), **prefs.get("replacements", {})}
    sources = defaultdict(set)
    for source, cue in pronunciation_pairs(rules):
        sources[cue].add(source)
    unique = {cue: next(iter(names)) for cue, names in sources.items() if len(names) == 1}
    pattern = rule_pattern(unique)
    if not pattern:
        return samples

    def restore(item):
        raw = item["expected"]
        if category(item) != "Wording" or not pattern.search(raw):
            return item
        heard = " " + " ".join(tokens(item["heard"])) + " "

        def spelling(match):
            cue = match[0]
            # A correctly transcribed cue elsewhere in the same clip needs no change.
            return cue if " " + " ".join(tokens(cue)) + " " in heard else unique[cue]

        written = pattern.sub(spelling, raw)
        if written == raw:
            return item
        view = dict(item, expected=written, spoken=raw, changes=compare(written, item["heard"]),
                    original_changes=item["changes"])
        # Never clear a flag or hide a higher-priority finding in the presentation layer.
        return view if category(view) == "Wording" else item

    return [restore(item) for item in samples]


def _pair(diff):
    return diff["expected"].casefold(), diff["heard"].casefold()


def recurring(samples):
    """Each recording can belong to one term. Keep mixed findings in individual review."""
    groups = defaultdict(list)
    titles = {}
    for i, sample in enumerate(samples):
        if category(sample) != "Wording":
            continue
        names = [reported_term(sample, d) for d in sample["changes"]]
        if not all(names) or len({name.casefold() for name in names}) != 1:
            continue
        if names[0].isupper() and len(names[0]) <= 6:
            continue
        key = names[0].casefold()
        titles.setdefault(key, names[0])
        groups[key].append(i)
    ordered = sorted(groups, key=lambda k: (-len(groups[k]), k))
    return [(titles[k], groups[k]) for k in ordered if len(groups[k]) > 1]


def same_difference(samples, group, index):
    """Only batch one wording substitution. Different readings require a new decision."""
    def signature(item):
        if category(item) != "Wording":
            return None
        changes = {_pair(d) for d in item["changes"]}
        raw = {_pair(d) for d in item.get("original_changes", item["changes"])}
        if len(changes) == len(raw) == 1:
            return next(iter(changes)), next(iter(raw))
        return None

    signature_here = signature(samples[index])
    if not signature_here:
        return []
    return [i for i in group if signature(samples[i]) == signature_here]

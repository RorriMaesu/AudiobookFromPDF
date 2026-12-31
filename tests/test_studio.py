"""Run with python -B -m unittest discover -s tests -v on Windows."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))
os.environ["AUDIOBOOK_DATA"] = str(ROOT / ".work" / ("test-" + uuid.uuid4().hex[:10]))
from storage import DATA, prepare, safe, read, write, project, StudioError, digest
prepare()

import pymupdf
from reader import scan, VERSION, restore_prose
from narration import compile_chapter, custom_rules, Pronunciation
from terms import BookTerms, updated, focus_term
from pacing import timeline, margins
import check_audio
from findings import recurring, review_samples, same_difference
from speech_diff import category, compare, matches_written_term
from speech_scan import chapter_pcm, transcripts
from policy import clean, speech, parts, defaults, selection, includes, ADDRESS, SUSPECT
import audio
import medical
import mixing
import music
import speaker


def silent(*args):
    pass


def sample(path):
    """Original passages only, using physical pages and validated outline destinations."""
    toc = []
    with pymupdf.open() as doc:
        for number, name in enumerate(("Anatomy of a heartbeat", "A trip to the lungs"), 1):
            page = doc.new_page()
            chapter = f"Chapter {number}  {name}"
            entries = [
                (55, chapter, 18),
                (105, "A heartbeat begins with an electrical signal.", 12),
                (135, "A change in pressure opens a valve. The blood moves forward.", 12),
                (165, "Visit this site (https://example.org/heart) to explore a model.", 12),
                (205, "The valves prevent blood from flowing backward.", 12),
                (255, "Key Terms", 14),
                (285, "Valve - a structure that controls flow.", 12),
                (335, "Chapter Review", 14),
                (370, "Pressure differences guide the direction of blood flow.", 12),
                (430, "Review Questions", 14),
                (465, "Which chambers fill before the heart contracts?", 12),
            ]
            for y, text, size in entries:
                page.insert_text((72, y), text, fontsize=size)
                if size > 12:
                    toc.append([1 if size == 18 else 2, text, number, y - size * 1.075])
        doc.set_toc(toc)
        doc.set_metadata({"title": "A Heart in Motion"})
        doc.save(path)


def get_book():
    path = DATA / "Sample book.pdf"
    if not path.exists():
        sample(path)
    key = scan(path, silent)
    return project(key), read(project(key) / f"book-v{VERSION}.json")


class PolicyTests(unittest.TestCase):
    def test_mask_and_preserve(self):
        cases = [
            ("Keep this. Visit https://example.org/go?x=1 for details. Keep that.", "Keep this. Keep that."),
            ("Readings (https://example.org/x) stay at pH 7.4.", "Readings stay at pH 7.4."),
            ("A signal (https://example.org/l/\nheart) arrives.", "A signal arrives."),
            ("Signal (https://exam\nple.org/flow) detected.", "Signal detected."),
            ("The heart (www.example.\norg/page) pumps.", "The heart pumps."),
            ("A signal (https:\n//example.org) arrives.", "A signal arrives."),
            ("The value is 7.35. No change at 5 mg.", "The value is 7.35. No change at 5 mg."),
            ("Write to help@example.org. Continue.", "Write to. Continue."),
            ("A source (doi:10.1234/fake.23) confirms it.", "A source confirms it."),
            ("See this site (example.org). The vein is not empty.", "The vein is not empty."),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(clean(source), expected)

    def test_inference_limits(self):
        text = "One. Two. Three. " + "A signal moves " * 80
        chunks = list(parts(text))
        self.assertEqual(" ".join(chunks), text.strip())
        self.assertTrue(all(0 < len(chunk) <= 320 for chunk in chunks))
        with self.assertRaises(StudioError):
            speech("https://example.org")
        with self.assertRaises(StudioError):
            speech("Broken http:/ link")

    def test_no_system_output(self):
        with self.assertRaises(StudioError):
            safe(Path("C:/books/new.mp3"))
        with self.assertRaises(StudioError):
            safe(DATA / "../elsewhere.wav")

    def test_digital_and_ranges(self):
        root, book = get_book()
        self.assertEqual(len(book["boundaries"]), 6)
        self.assertEqual(len(book["chapters"]), 2)
        prefs = defaults(book)
        prefs.update(first=2)
        selected = list(selection(book, prefs))
        self.assertEqual(len(selected), 1)
        rows = selected[0][2]
        self.assertEqual({r["kind"] for r in rows}, {"lesson", "recap"})
        self.assertTrue(all(r["page"] == 2 for r in rows))
        self.assertFalse(any("example.org" in r["text"] for r in rows))
        term = next(r for r in book["chapters"][1]["rows"] if r["kind"] == "terms")
        prefs["overrides"][term["id"]] = True
        self.assertIn(term, list(selection(book, prefs))[0][2])

    def test_no_outline_and_scans(self):
        for plain in (True, False):
            p = DATA / f"plain{plain}.pdf"
            with pymupdf.open() as d:
                page = d.new_page()
                if plain:
                    page.insert_text((70, 80), "Key Terms\nA chapter of a novel.\nOrdinary text.")
                d.save(p)
            if plain:
                b = read(project(scan(p, silent)) / f"book-v{VERSION}.json")
                self.assertEqual({r["kind"] for r in b["chapters"][0]["rows"]}, {"lesson"})
            else:
                with self.assertRaisesRegex(StudioError, "OCR"):
                    scan(p, silent)

    @unittest.skipUnless(os.environ.get("BOOK_PDF"), "Set BOOK_PDF for the optional private OpenStax test")
    def test_personal_copy(self):
        key = scan(Path(os.environ["BOOK_PDF"]), silent)
        book = read(project(key) / f"book-v{VERSION}.json")
        self.assertEqual(len(book["boundaries"]), 136)
        self.assertEqual(book["metrics"]["panels"], 187)
        self.assertEqual(book["metrics"]["cross_page"], 8)
        self.assertEqual(book["metrics"]["cross_page_links"], 2)
        groups = list(selection(book, defaults(book)))
        self.assertEqual(len(groups), 28)
        self.assertTrue(all(any(r["kind"] == "recap" for r in group) for _, _, group in groups))
        rows = [r for _, _, group in groups for r in group]
        self.assertTrue(all(not ADDRESS.search(r["text"]) and not SUSPECT.search(r["text"]) for r in rows))
        self.assertFalse(any(r["kind"] in {"activity", "quiz", "terms"} for r in rows))
        for page in (50, 843, 844):
            self.assertEqual({r["kind"] for r in rows if r["page"] == page}, {"recap"})
        for page in (203, 486, 487, 791):
            self.assertTrue(any(r["page"] == page and r["kind"] == "lesson" for r in rows))
        all_rows = [r for c in book["chapters"] for r in c["rows"]]
        fragments = [r for r in all_rows if r["raw"].startswith(("hipreplace)", "chemotaxis)"))]
        self.assertEqual([r["page"] for r in fragments], [379, 984])
        self.assertTrue(all(r["text"].startswith("to ") for r in fragments))
        self.assertTrue(any(r["page"] == 949 and "(chemotaxis)" in r["text"] for r in rows))
        self.assertTrue(all(any(r["page"] == page and r["kind"] == "activity" for r in all_rows)
                            for page in (486, 487)))
        lesson = next(group for n, _, group in groups if n == 19)
        self.assertTrue(any(r["text"].startswith("Figure 19.14a") for r in lesson))
        self.assertFalse(any(r["text"].startswith("FIGURE 19.13") for r in lesson))
        pieces = list(compile_chapter(book["chapters"][19], lesson, defaults(book), True))
        original = list(compile_chapter(book["chapters"][19], lesson, defaults(book), True, legacy=True))
        self.assertEqual(" ".join(p.text for p in pieces), " ".join(p.text for p in original))
        self.assertTrue(all(p.text.endswith(",") for p in pieces if p.after == "phrase"))
        self.assertTrue(any(p.pages == (803, 804) for p in pieces))
        self.assertIn("Cardiac output equals heart rate times stroke volume", [p.text for p in pieces])
        self.assertEqual({i for p in pieces for i in p.ids}, {r["id"] for r in lesson})
        self.assertTrue(all(len(p.text) <= 320 for p in pieces))
        names = medical.glossary(book)
        self.assertGreaterEqual(len(names), 3000)
        self.assertTrue({"acetylcholine", "sinoatrial node", "chordae tendineae"} <= set(names))
        options = dict(defaults(book), medical_profile=medical.profile(names, "qwen:Mira"))
        index = BookTerms(book, options)
        offered = {e.name for e in index.entries if e.name in index.hints}
        self.assertTrue(set(medical.GUIDE) <= offered)
        self.assertGreater(len(offered), 400)
        auto = " ".join(p.text for p in compile_chapter(book["chapters"][19], lesson, options, True))
        self.assertEqual(auto.count(medical.GUIDE["chordae tendineae"]), 17)
        self.assertGreaterEqual(auto.count(medical.GUIDE["venae cavae"]), 5)


def passage(text, page=1, key="a"):
    return dict(id=key, kind="lesson", raw=text, text=text, page=page)


class MedicalTests(unittest.TestCase):
    def setUp(self):
        self.line = passage("The sinoatrial node (SA) and the SA node. Chyme and the venae cavae.")
        raw = ("sinoatrial (SA) node  A definition never spoken.\n"
               "acetylcholine (ACh)  A phrase that should stay silent.\n"
               "superior vena cava  Text.\nPurkinje fibers  Text.\n"
               "aorta  Text.\nventricle  Text.\ndiastole  Text.\n"
               "chyme  Text.\nhyaline cartilage  Text.\n"
               "naïve lymphocyte  Text.\nhttps://bad.example  Ignore.\n"
               "unseparated term and definition")
        terms = dict(passage(raw, key="g"), kind="terms")
        self.chapter = dict(title="Heart", rows=[self.line, terms])
        self.book = dict(chapters=[self.chapter], pages=1, structured=True)
        self.names = medical.glossary(self.book)
        self.prefs = dict(defaults(self.book), medical_profile=medical.profile(self.names, "qwen:Mira"))

    def spoken(self, prefs):
        return Pronunciation(self.chapter, prefs, True).line(self.line, prefs)

    def test_extracts_headwords_only(self):
        self.assertEqual(set(self.names), {"sinoatrial node", "acetylcholine", "superior vena cava",
                         "purkinje fibers", "aorta", "ventricle", "diastole", "chyme", "hyaline cartilage",
                         "naïve lymphocyte"})
        self.assertEqual(next(selection(self.book, self.prefs))[2], [self.line])
        self.assertFalse(medical.profile({"aorta", "ventricle", "superior vena cava"}, "qwen:Mira"))
        self.assertFalse(medical.profile(self.names, "unrecognized"))
        self.assertNotIn("bronchi", medical.active(self.prefs))

    def test_voice_profiles_substitute_expansions_and_respect_preferences(self):
        self.line["text"] = "The sinoatrial (SA) node and the SA node. Chyme and the venae cavae."
        text = self.spoken(self.prefs)
        self.assertEqual(text.count("sigh-no-atrial"), 2)
        self.assertIn("(S A)", text)
        self.assertIn("Chyme and the vee-nee kay-vee", text)
        david = medical.profile(self.names, "windows:TTS_MS_EN-US_DAVID_11.0")
        self.assertIn("kyme and the venae cavae", self.spoken(dict(self.prefs, medical_profile=david)))
        self.assertIn("Chyme and the venae cavae", self.spoken(dict(self.prefs, auto_medical=False)))
        paused = {**self.prefs, **medical.automatic_changes(self.prefs, "venae cavae", True)}
        self.assertIn("venae cavae", self.spoken(paused))
        self.assertIn("sigh-no-atrial", self.spoken(paused))
        self.assertEqual(self.spoken({**paused, **medical.automatic_changes(paused, "venae cavae", False)}), text)
        custom = {**self.prefs, **updated(self.prefs, "venae cavae", "my spelling", True)}
        self.assertIn("my spelling", self.spoken(custom))
        self.assertIn("my spelling", self.spoken(dict(custom, auto_medical=False)))
        exact = {**self.prefs, **updated(self.prefs, "Venae", "custom", False)}
        self.assertIn("venae cavae", self.spoken(exact))

    def test_david_anatomy_plurals_and_prefixes_need_glossary_evidence(self):
        voice = "windows:TTS_MS_EN-US_DAVID_11.0"
        names = set(self.names) | {"cerebral cortex", "precentral gyrus", "nerve plexus", "disinhibition"}
        rules = medical.profile(names, voice)
        self.line["text"] = "The precentral gyrus, cortices and plexuses. Disinhibition."
        result = self.spoken(dict(self.prefs, medical_profile=rules))
        self.assertEqual(result, "The pre-central gyrus, cortisees and plexusses. dis-inhibition.")
        self.assertTrue(matches_written_term(result, self.line["text"], rules))
        self.assertFalse(matches_written_term(result, self.line["text"] + " Except one.", rules))
        for other in (medical.profile(self.names, voice), medical.profile(names, "qwen:Mira")):
            self.assertEqual(self.spoken(dict(self.prefs, medical_profile=other)), self.line["text"])

    def test_phrase_hints_and_quoted_examples(self):
        self.line["text"] = 'First “phrase.” Try hyaline cartilage, aka “cartilage.” Start another sentence.'
        index = BookTerms(self.book, self.prefs)
        self.assertEqual(index.hints["hyaline cartilage"], "hyaline " + medical.GUIDE["cartilage"])
        self.assertNotIn("superior vena cava", index.hints)
        self.assertEqual(index.find("hyaline cartilage", True)[0].excerpt(),
                         'Try hyaline cartilage, aka “cartilage.”')
        self.assertIn("hyaline cartilage", self.spoken(self.prefs))
        opts = {**self.prefs, **updated(self.prefs, "cartilage", "my wording", True)}
        self.assertNotIn("hyaline cartilage", BookTerms(self.book, opts).hints)
        self.assertTrue(matches_written_term("The kyme.", "The chyme.", {"chyme": "kyme"}))
        self.assertFalse(matches_written_term("No kyme.", "The chyme.", {"chyme": "kyme"}))

    def test_dictionary_targets_are_valid(self):
        self.assertEqual(len(medical.GUIDE), len(medical.GUIDED))
        self.assertGreaterEqual(len(medical.GUIDE), 225)
        self.assertEqual(custom_rules(medical.GUIDE.items(), medical.GUIDE), medical.GUIDE)
        for rules in medical.PROFILES.values():
            self.assertEqual(custom_rules(rules.items(), rules), rules)
            self.assertTrue(rules.keys() <= medical.GUIDE.keys())

    def test_auto_export_only_changes_the_affected_recordings(self):
        voice = next((k for k in speaker.voices() if k.startswith("windows:") and
                      k in medical.PROFILES), None)
        if not voice:
            self.skipTest("Needs a supported US Windows voice")
        root = project("b" * 64)
        self.book.update(title="Reading test")
        self.chapter["rows"].append(passage("An unchanged sentence.", key="plain"))
        self.book["chapters"].append(dict(title="Next", rows=[passage("Chyme moves.", key="b")]))
        prefs = dict(defaults(self.book), medical_profile=medical.profile(self.names, voice))
        first = audio.render(root, self.book, dict(prefs, auto_medical=False), voice, silent)
        auto = audio.render(root, self.book, prefs, voice, silent)
        self.assertEqual(auto["total"] - auto["reused"], 2)
        self.assertGreaterEqual(auto["reused"], 1)
        plan = read(Path(auto["path"]).parent / "plan.json")
        self.assertEqual(medical.active(plan["settings"])["chyme"], "kyme")
        self.assertEqual([sum(text.count("kyme") for _, text, *_ in queue)
                          for _, _, queue in plan["work"]], [1, 1])
        self.assertNotIn("definition never spoken", str(plan["work"]))
        prefs.update(medical.automatic_changes(prefs, "chyme", True))
        restored = audio.render(root, self.book, prefs, voice, silent)
        self.assertEqual(restored["path"], first["path"])
        self.assertEqual(restored["reused"], restored["total"])

    def test_automatic_editor_and_undo(self):
        from PySide6.QtWidgets import QApplication
        from window import Studio
        from pronunciation_ui import PronunciationDialog
        app = QApplication.instance() or QApplication([])
        studio = Studio()
        studio.book, studio.prefs = self.book, self.prefs
        dialog = PronunciationDialog(studio, initial="venae cavae")
        self.assertEqual(dialog.origin.text(), "AUTOMATIC")
        self.assertIn("venae cavae", dialog.original)
        self.assertIn("vee-nee kay-vee", dialog.proposed)
        self.assertFalse(dialog.apply.isEnabled())
        dialog.review_auto.click()
        self.assertCountEqual(dialog.names, ["venae cavae", "sinoatrial"])
        dialog.search.setText("venae cavae")
        dialog.keep.click()
        self.assertEqual(dialog.changes, {"keep_original": ["venae cavae"]})
        studio.prefs.update(dialog.changes)
        dialog = PronunciationDialog(studio, initial="venae cavae")
        self.assertEqual(dialog.keep.text(), "Restore automatic")
        dialog.keep.click()
        self.assertEqual(dialog.changes["keep_original"], [])
        dialog = PronunciationDialog(studio)
        dialog.auto_toggle.click()
        self.assertEqual(dialog.changes, {"auto_medical": False})
        studio.book = None
        studio.close()


class TermTests(unittest.TestCase):
    def setUp(self):
        self.rows = [passage("Venae cavae and vena cava. The venae cavae return blood.", 1, "a"),
                     passage("Another example of the venae cavae.", 2, "b"),
                     passage("VENAE CAVAE and venous tissue.", 3, "c")]
        glossary = dict(passage("venous tissue  A definition.", 1, "g"), kind="terms")
        self.book = dict(chapters=[dict(title="One", rows=[self.rows[0], glossary]),
                                   dict(title="Two", rows=self.rows[1:])],
                         pages=3, structured=True)
        self.prefs = defaults(self.book)
        self.prefs.update(chapters=[0], first=1, last=1)

    def test_occurrences_across_book_respect_modes_edits_and_case(self):
        idx = BookTerms(self.book, self.prefs)
        hits = idx.find("venae cavae", True)
        self.assertEqual([h.chapter for h in hits], [0, 0, 1, 1])
        self.assertEqual(sum(h.selected for h in hits), 2)
        self.assertEqual(len(idx.find("venae cavae", False)), 2)
        self.assertEqual(len(idx.find("vena cava", True)), 1)
        self.assertEqual(len(idx.find("venous tissue", True)), 1)
        self.assertFalse(idx.find("cav", False))
        self.prefs["edits"]["b"] = "The veins return blood."
        self.prefs["overrides"]["c"] = False
        self.assertEqual(len(BookTerms(self.book, self.prefs).find("venae cavae", True)), 2)

    def test_rule_propagation_longest_term_and_no_cascade(self):
        first = updated(self.prefs, "venae cavae", "vee-nee kay-vee", True)
        self.assertNotIn("replacements", self.prefs)
        prefs = dict(self.prefs, **first)
        prefs["replacements"].update({"venae": "other", "vee": "changed"})
        pron = Pronunciation(self.book["chapters"][0], prefs, True)
        self.assertEqual(pron.line(self.rows[0], prefs),
                         "vee-nee kay-vee and vena cava. The vee-nee kay-vee return blood.")
        self.assertIn("VENAE CAVAE", self.rows[2]["text"])
        self.assertIn("vee-nee kay-vee", pron.line(self.rows[2], prefs))
        removed = updated(prefs, "venae cavae", "", False, remove=True)
        self.assertNotIn("venae cavae", removed["replacements"])
        self.assertEqual(removed["folded_terms"], [])
        for term, target in [("HR", "heart rate"), ("mmHg", "pressure"), ("Venae Cavae", "x"),
                             ("heart", "https://example.org"), ("heart", "<speak>")]:
            with self.assertRaises(StudioError):
                updated(prefs, term, target, True)

    def test_report_groups_different_transcriptions_by_script_phrase(self):
        a = dict(expected="The chordae tendineae.", changes=[
            dict(expected="tendineae", heard="tendinee"), dict(expected="tendineae", heard="tendon")])
        b = dict(expected="Chordae tendineae", changes=[dict(expected="chordae tendineae", heard="other")])
        self.assertEqual(focus_term(a), "chordae tendineae")
        self.assertFalse(focus_term(dict(expected="One", changes=[dict(expected="1", heard="2")])))
        self.rows[0]["text"] = "The chordae tendineae. Chordae tendineae."
        idx = BookTerms(self.book, self.prefs, [a, b])
        self.assertEqual(idx.entries[0].name, "chordae tendineae")
        self.assertEqual(idx.entries[0].flags, 2)
        self.assertFalse(any(e.name == "tendon" for e in idx.entries))

    def test_auto_expansion_counts_and_previews(self):
        self.rows[0]["text"] = "Myocardial infarction (MI) can be abbreviated. An MI matters."
        idx = BookTerms(self.book, self.prefs)
        hits = idx.find("myocardial", True)
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[-1].excerpt(), "An MI matters.")
        prefs = {**self.prefs, **updated(self.prefs, "myocardial", "my-oh-kar-dee-ul", True)}
        spoken = Pronunciation(self.book["chapters"][0], prefs, True).line(self.rows[0], prefs)
        self.assertEqual(spoken.count("my-oh-kar-dee-ul"), 2)
        self.assertIn("(M I)", spoken)

    def test_checker_recognizes_written_term_only_on_full_match(self):
        rules = {"venae cavae": "vee-nee kay-vee"}
        expected = "Two vee-nee kay-vee are present."
        self.assertTrue(matches_written_term(expected, "Two venae cavae are present.", rules))
        self.assertFalse(matches_written_term(expected, "One venae cavae is present.", rules))
        self.assertFalse(matches_written_term(expected, "Two venae cavae are not present.", rules))
        self.assertFalse(matches_written_term(expected, "Two vena cava are present.", rules))
        self.assertFalse(matches_written_term("Five milligrams", "Ten milligrams", {"Ten":"Five"}))

    def test_cross_chapter_rerender_and_remove(self):
        voice = next(key for key in speaker.voices() if key.startswith("windows:"))
        root = project("a" * 64)
        self.book["title"] = "Voice fixture"
        prefs = defaults(self.book)
        first = audio.render(root, self.book, prefs, voice, silent)
        original = Path(first["path"])
        snapshot = digest(original)
        prefs.update(updated(prefs, "vena cava", "vee-nuh kay-vuh", True))
        second = audio.render(root, self.book, prefs, voice, silent)
        self.assertEqual(second["total"] - second["reused"], 1)
        prefs.update(updated(prefs, "venae cavae", "vee-nee kay-vee", True))
        third = audio.render(root, self.book, prefs, voice, silent)
        self.assertEqual(third["total"] - third["reused"], 3)
        self.assertEqual(digest(original), snapshot)
        plan = read(Path(third["path"]).parent / "plan.json")
        self.assertEqual([sum(text.count("vee-nee kay-vee") for _, text, *_ in queue)
                          for _, _, queue in plan["work"]], [2, 2])
        prefs.update(updated(prefs, "venae cavae", "", False, remove=True))
        restored = audio.render(root, self.book, prefs, voice, silent)
        self.assertEqual(restored["path"], second["path"])
        self.assertEqual(restored["total"], restored["reused"])


class FindingTests(unittest.TestCase):
    def clip(self, expected, heard, page=1):
        return dict(expected=expected, heard=heard, changes=compare(expected, heard),
                    pages=[page], chapter=1, file="Heart.mp3", start=page * 2.,
                    duration=2., ids=[str(page)])

    def test_distinct_variants_and_repeated_occurrences(self):
        clips = [self.clip("The chordae tendineae.", "The chordae tendonia."),
                 self.clip("Chordae tendineae, then chordae tendineae.",
                           "Chordae tendonia, then chordae tendonia."),
                 self.clip("See the chordae tendineae.", "See the cordy tendonia."),
                 self.clip("The chordae tendineae are here.", "The chordae tendonia are there.")]
        groups = recurring(clips)
        self.assertEqual(groups, [("chordae tendineae", [0, 1, 2])])
        self.assertEqual(same_difference(clips, groups[0][1], 0), [0, 1])
        self.assertEqual(same_difference(clips, groups[0][1], 2), [2])

    def test_important_and_mixed_findings_are_never_batched(self):
        for expected, heard in [("Two auricles", "Three oracles"), ("No auricle", "An oracle"),
                                ("The auricle", "The"), ("The auricle", "The large auricle"),
                                ("The auricle", ""), ("ATP", "ADP"),
                                ("The auricle and valve", "The oracle and wall")]:
            with self.subTest(heard=heard):
                item = self.clip(expected, heard)
                self.assertFalse(recurring([item, item]))

    def test_exported_spelling_for_navigation_preserves_recordings_and_alerts(self):
        cue = "vee-nee kay-vee"
        prefs = dict(medical_profile={"venae cavae": cue})
        clips = [self.clip("The " + cue, "The vena cavi"),
                 self.clip("Find the " + cue, "Find the vena cavi"),
                 self.clip("Two " + cue, "Three vena cavi"),
                 self.clip("The " + cue + " lead", "The vee nee kay vee leads")]
        view = review_samples(clips, prefs)
        self.assertEqual(recurring(view), [("venae cavae", [0, 1])])
        self.assertEqual(focus_term(view[0]), "venae cavae")
        self.assertEqual(view[0]["spoken"], clips[0]["expected"])
        self.assertNotIn("spoken", clips[0])
        self.assertIs(view[2], clips[2])
        self.assertIs(view[3], clips[3])
        self.assertEqual(category(view[2]), "Quantity")
        self.assertIs(review_samples(clips, dict(prefs, auto_medical=False)), clips)
        self.assertIs(review_samples(clips, dict(replacements={"term":cue, "other":cue})), clips)

    def test_group_review_navigates_filters_and_persists_only_exact_decisions(self):
        from PySide6.QtWidgets import QApplication
        from window import Studio
        from review import AudioReview
        app = QApplication.instance() or QApplication([])
        studio = Studio()
        folder = project("d" * 64)
        clips = [self.clip("The auricle.", "The oracle.", 1),
                 self.clip("The auricle again.", "The oracle again.", 2),
                 self.clip("One auricle.", "One article.", 3),
                 self.clip("The auricle.", "The oracle.", 4),
                 self.clip("Two auricles.", "Three oracles.", 5)]
        write(folder / "index.json", [])
        report = folder / "speech-check.json"
        write(report, dict(total=len(clips), samples=clips))
        snapshot = digest(report)
        review = AudioReview(studio, folder)
        review.by_term.click()
        self.assertEqual(review.current_ids, [0, 1, 2, 3])
        self.assertEqual(review.batch, [0, 1, 3])
        self.assertTrue(review.expected.extraSelections())
        self.assertTrue(review.heard.extraSelections())
        review.search.setText("The oracle")
        self.assertEqual(review.batch, [0, 1, 3])
        review.search.setText("The auricle.")
        self.assertEqual(review.batch, [0, 3])
        review.alike.click()
        self.assertEqual(review.pending(), [1, 2, 4])
        review.search.clear()
        self.assertEqual(review.offset, 1)
        review.next.click()
        self.assertEqual(review.item["heard"], "One article.")
        self.assertTrue(review.alike.isHidden())
        review.prev.click()
        with patch.object(studio, "pronunciations", return_value="Saved.") as editor:
            review.pronounce.click()
        self.assertEqual(editor.call_args.kwargs["term"], "auricle")
        self.assertEqual(editor.call_args.kwargs["ids"], ["2"])
        self.assertEqual(review.offset, 1)
        self.assertEqual(review.pending(), [1, 2, 4])
        review.reject()
        again = AudioReview(studio, folder)
        self.assertEqual(again.pending(), [1, 2, 4])
        again.by_term.click()
        again.prev.click()
        self.assertIn("Reopen", again.alike.text())
        again.alike.click()
        self.assertEqual(again.pending(), list(range(5)))
        self.assertEqual(digest(report), snapshot)
        again.alike.click()
        again.skip.click()
        self.assertEqual(again.current_ids[again.offset], 2)
        self.assertFalse(again.skip.isEnabled())
        again.prev.click()
        again.alike.click()
        with patch("review.write", side_effect=OSError):
            again.alike.click()
        self.assertEqual(again.pending(), list(range(5)))
        again.revision -= 1
        again.mark.click()
        self.assertIn("export has changed", again.changes.text())
        self.assertEqual(again.pending(), list(range(5)))
        again.reject()
        studio.close()


class SpeechTests(unittest.TestCase):
    def test_clause_split_preserves_phrases_and_all_words(self):
        text = "The first part is complete, but the heart continues to pump, and right ventricular pressure changes."
        chunks = list(parts(text, limit=72))
        self.assertEqual(" ".join(chunks), text)
        self.assertTrue(chunks[0].endswith(","))
        self.assertIn("right ventricular", chunks[-1])
        self.assertLessEqual(max(map(len, chunks)), 72)
        self.assertNotEqual(chunks, list(parts(text, 72, prefer_clauses=False)))
        self.assertEqual(list(parts("A short line, followed by a comma.")), ["A short line, followed by a comma."])

    def setUp(self):
        self.prefs = defaults(dict(pages=2, chapters=[{}]))
        self.chapter = {"rows": [passage("The heart rate (HR), stroke volume (SV) and cardiac output (CO).")]}

    def test_evidence_required_and_case_sensitive(self):
        enabled = Pronunciation(self.chapter, self.prefs, True)
        other = Pronunciation({"rows": [passage("HR will be in touch.")]}, self.prefs, True)
        self.assertEqual(enabled.line(passage("CO = HR × SV"), self.prefs),
                         "Cardiac output equals heart rate times stroke volume")
        self.assertEqual(enabled.line(passage("CO2 is not CO."), self.prefs), "CO2 is not cardiac output.")
        self.assertEqual(other.line(passage("HR will be in touch."), self.prefs), "HR will be in touch.")
        self.assertEqual(enabled.line(passage("An HR of 65 bpm."), self.prefs), "A heart rate of 65 beats per minute.")

    def test_units_signs_and_decimals(self):
        pron = Pronunciation(self.chapter, self.prefs, True)
        for source, expected in [
            ("−60 mV to +15 mV", "minus 60 millivolts to plus 15 millivolts"),
            ("3–5 ms, then 1 ms.", "3 to 5 milliseconds, then 1 millisecond."),
            ("5.25 L/ min", "5.25 liters per minute"),
            ("A 70-kg adult.", "A 70 kilogram adult."),
            ("55–100 mL", "55 to 100 milliliters"),
            ("Na+ and Ca2+", "sodium plus and calcium two plus"),
            ("No change at pH 7.35–7.45.", "No change at pH 7.35 to 7.45."),
        ]:
            self.assertEqual(pron.line(passage(source), self.prefs), expected)

    def test_literal_overrides_no_cascade(self):
        self.prefs["replacements"] = {"HR": "pulse", "pulse": "beat", "a.b": "letters"}
        pron = Pronunciation(self.chapter, self.prefs, False)
        text = "HR, hr, XHR, a.b and axb. One pulse."
        self.assertEqual(pron.line(passage(text), self.prefs), "pulse, hr, XHR, letters and axb. One beat.")
        for pairs in [[("A", "https://example.org")], [("A", "<audio>")], [("A", "B"), ("A", "C")]]:
            with self.assertRaises(StudioError):
                custom_rules(pairs)

    def test_bridge_preserves_source_and_page_selection(self):
        rows = [passage("Blood travels through the"), passage("valve.", 2, "b")]
        chapter = {"rows": rows}
        compiled = list(compile_chapter(chapter, rows, self.prefs, True))
        self.assertEqual(compiled[0].text, "Blood travels through the valve.")
        self.assertEqual(compiled[0].ids, ("a", "b"))
        self.assertEqual(list(compile_chapter(chapter, rows[1:], self.prefs, True))[0].text, "valve.")
        self.prefs["flow"] = False
        self.assertEqual(len(list(compile_chapter(chapter, rows, self.prefs, True))), 2)
        self.assertEqual(rows[1]["text"], "valve.")

    def test_caption_migration_preserves_ids(self):
        rows = [passage("Figure 5 illustrates flow."), passage("FIGURE 5 Arrow", 2, "b")]
        for r in rows:
            r["kind"] = "caption"
        restore_prose({"chapters": [{"rows": rows}]})
        self.assertEqual([(r["kind"], r["id"]) for r in rows], [("lesson", "a"), ("caption", "b")])

    def test_caption_ends_on_following_page(self):
        start = dict(passage("FIGURE 3.4 A cross section showing the"),
                     kind="caption", box=[72, 711, 510, 729])
        tail = dict(passage("outer layers.\nThe arrows mark their edges.", 2, "b"),
                    box=[72, 57, 510, 76])
        body = dict(passage("The lesson resumes.", 2, "c"), box=[72, 82, 520, 94])
        book = dict(structured=True, pages=2, chapters=[dict(title="Chapter 3", rows=[start, tail, body])])
        restore_prose(restore_prose(book))
        prefs = defaults(book)
        self.assertEqual(next(selection(book, prefs))[2], [body])
        prefs["overrides"]["b"] = True
        self.assertEqual(next(selection(book, prefs))[2], [tail, body])
        tail["box"][3] = 82  # Body text at the same position
        restore_prose(book)
        self.assertEqual(tail["kind"], "lesson")

    def test_wrapped_objective_keeps_the_item_pause(self):
        rows = [dict(passage("• Name the regions of the"), box=[83, 114, 490, 125]),
                dict(passage("brain", 1, "b"), box=[96, 126, 145, 137]),
                dict(passage("• Describe their connections", 1, "c"), box=[83, 138, 460, 149])]
        def render():
            return list(compile_chapter({"rows": rows}, rows, self.prefs, True))
        parts = render()
        self.assertEqual([p.ids for p in parts], [("a", "b"), ("c",)])
        self.assertEqual(parts[0].text, "Name the regions of the brain")
        self.assertEqual(parts[0].after, "item")
        rows[1]["box"][0] = 83
        self.assertEqual(len(render()), 3)

    def test_page_turn_before_aside_or_column_initial_abbreviation(self):
        a = dict(passage("This word has the meaning"), box=[72, 696, 505, 721])
        b = dict(passage("“little brain.”", 2, "b"), box=[72, 57, 322, 68])
        self.assertEqual(len(list(compile_chapter({"rows": [a, b]}, [a, b], self.prefs, True))), 1)
        a = dict(passage("These cells contribute to"), box=[72, 701, 294, 732])
        b = dict(passage("PNS structures.", 1, "b"), box=[316, 570, 510, 582])
        self.assertEqual(len(list(compile_chapter({"rows": [a, b]}, [a, b], self.prefs, True))), 1)

    def test_complete_parenthetical_does_not_strand_final_word(self):
        value = "The first statement ends here. (The second statement is a separate thought.)"
        chunks = list(parts(value, 68))
        self.assertEqual(chunks, ["The first statement ends here.", "(The second statement is a separate thought.)"])

    def test_single_chapter_marks_ignore_repeated_review_headings(self):
        rows = [passage("Chapter 8"), passage("8.1 The first section", 1, "b"),
                passage("8.2 The second section", 2, "c"),
                dict(passage("Chapter Review", 3, "d"), kind="recap"),
                dict(passage("8.1 The first section", 3, "e"), kind="recap")]
        chapter = dict(title="Chapter 8 Test", rows=rows)
        timings = [dict(start=i*100, id=r["id"]) for i, r in enumerate(rows)]
        self.assertEqual(audio.section_marks(chapter, timings),
                         [(0, "Chapter 8 Test"), (100, rows[1]["text"]),
                          (200, rows[2]["text"]), (300, "Chapter Review")])
        self.assertEqual(audio.section_marks(chapter, timings[3:]), [])

    def test_gap_and_frame_accounting(self):
        pcm = bytes(120) + b"\x7f\x00"*800 + bytes(1400)
        self.assertEqual(margins(pcm, 1000), (60, 700))
        a = dict(ids=("a",), pages=(1,), count=1560, take="abc", head=60, tail=700, after="sentence")
        b = dict(a, tail=60, count=920, after="heading")
        total, idx = timeline([a, b, a], 1000, "Natural")
        self.assertEqual(idx[0]["audio_frames"], 1100)
        self.assertEqual(idx[1]["gap_frames"], 560)
        self.assertEqual(total, sum(entry["frames"] for entry in idx))
        self.assertEqual(idx[2]["start"] + idx[2]["frames"], total)
        self.assertEqual(timeline([a, b], 1000, "Original")[0], 2480)


class GpuTests(unittest.TestCase):
    def test_prompt_reuse_and_changed_reference(self):
        engine = speaker.QwenSpeech.__new__(speaker.QwenSpeech)
        engine.model, engine.prompts = Mock(), {}
        engine.model.create_voice_clone_prompt.side_effect = ["mira", "rowan", "revised"]
        torch, sf = Mock(), Mock()
        torch.inference_mode.side_effect = nullcontext
        with patch.dict(sys.modules, torch=torch, soundfile=sf):
            for name, key, expected in [
                ("Mira", "a", "mira"), ("Rowan", "b", "rowan"),
                ("Mira", "a", "mira"), ("Mira", "c", "revised"),
            ]:
                engine.select("qwen:" + name, key)
                self.assertEqual(engine.prompt, expected)
        self.assertEqual(sf.read.call_count, 3)
        self.assertEqual(len(engine.prompts), 2)

    def test_session_boundary(self):
        job = dict(key="book", action="render", prefs={}, voice="qwen:Mira")
        model = DATA / "fixture-model"
        model.mkdir(exist_ok=True)
        weights = model / "model.safetensors"
        weights.write_bytes(b"test")
        with patch.object(speaker, "read", return_value={"portable":str(DATA)}), \
                patch.object(speaker, "model_path", return_value=model):
            key = speaker.session_key(job)
            self.assertEqual(key, speaker.session_key(dict(job, voice="qwen:Rowan")))
            self.assertNotEqual(key, speaker.session_key(dict(job, key="other-book")))
            self.assertNotEqual(key, speaker.session_key(dict(job, prefs={"gpu_graphs":False})))
            self.assertIsNone(speaker.session_key(dict(job, prefs={"keep_gpu":False})))
            self.assertIsNone(speaker.session_key(dict(job, voice="windows:David")))
            self.assertIsNone(speaker.session_key(dict(action="verify")))
            weights.write_bytes(b"changed")
            self.assertNotEqual(key, speaker.session_key(job))

    def test_session_loads_lazily_and_hands_off_to_export(self):
        import jobs
        root, book = get_book()
        row = next(selection(book, defaults(book)))[2][0]
        first = dict(action="render", key=root.name, voice="qwen:Mira", only=row["id"],
                     prefs=defaults(book))
        export = dict(first, only=None)
        voice = next(key for key in speaker.voices() if key.startswith("windows:"))
        engine = speaker.WindowsSpeech(voice)
        engine.select = Mock()
        engine.backend = "Test"
        messages = []
        def run(*requests):
            jobs.Session().run(json.dumps(request).encode() for request in requests)
        with patch.object(jobs, "send", side_effect=lambda **data: messages.append(data)), \
                patch.object(speaker, "session_key", return_value="same-model"), \
                patch.object(speaker, "identity", side_effect=lambda v: "session-" + v), \
                patch.object(speaker, "load", return_value=engine) as load:
            run(first, dict(first, voice="qwen:Rowan"), first, export)
            load.assert_called_once()
            results = [message for message in messages if "result" in message]
            self.assertEqual([r["ready"] for r in results], [True, True, True, False])
            self.assertEqual([r["result"]["warm_start"] for r in results], [False, True, False, True])
            self.assertEqual(results[2]["result"]["reused"], 1)
            self.assertEqual([c.args[0] for c in engine.select.call_args_list], ["qwen:Rowan", "qwen:Mira"])
            load.reset_mock()
            run(first)
            load.assert_not_called()
            self.assertFalse(messages[-1]["ready"])

    def test_gpu_retry_restores_model_and_seed(self):
        # Exercise worker recovery without importing Torch or allocating GPU memory.
        torch, np, sf = Mock(), Mock(), Mock()
        torch.inference_mode.side_effect = nullcontext
        np.isfinite.return_value.all.return_value = True
        engine = speaker.QwenSpeech.__new__(speaker.QwenSpeech)
        engine.model, engine.prompt = Mock(), object()
        engine.fast_path = plan = Mock()
        engine.model.generate_voice_clone.side_effect = [RuntimeError("replay"), ([[1, 2]], 24000)]
        with patch.dict(sys.modules, torch=torch, numpy=np, soundfile=sf):
            engine.speak("Retry this sentence.", "output.wav", 731)
        plan.restore.assert_called_once()
        self.assertFalse(engine.accelerated)
        self.assertIn("standard", engine.backend)
        self.assertEqual([item.args[0] for item in torch.manual_seed.call_args_list], [731, 731])
        first, retry = engine.model.generate_voice_clone.call_args_list
        self.assertEqual(first, retry)
        sf.write.assert_called_once_with("output.wav", [1, 2], 24000, subtype="PCM_16")

    def test_gpu_preference_and_cached_speed(self):
        root, book = get_book()
        prefs = defaults(book)
        row = next(selection(book, prefs))[2][0]
        name = "qwen:Mira"
        voice = next(key for key in speaker.voices() if key.startswith("windows:"))
        engine = speaker.WindowsSpeech(voice)
        engine.backend = "Qwen test"
        with patch.object(speaker, "identity", return_value="test-narrator"), \
                patch.object(speaker, "load", return_value=engine) as load:
            out = audio.render(root, book, prefs, name, silent, only=row["id"])
            load.assert_called_once_with(name, accelerate=True)
            self.assertIn("× real time", out["performance"])
            self.assertGreater(out["audio_seconds"], 0)
            prefs["gpu_graphs"] = False
            load.reset_mock()
            cached = audio.render(root, book, prefs, name, silent, only=row["id"])
            load.assert_not_called()
            self.assertEqual(out["path"], cached["path"])
            self.assertEqual(cached["performance"], "Saved recordings")
            self.assertEqual(cached["render_seconds"], 0)
            prefs["takes"][row["id"]] = 1
            audio.render(root, book, prefs, name, silent, only=row["id"])
            load.assert_called_once_with(name, accelerate=False)


class AudioTests(unittest.TestCase):
    def test_anatomy_labels_keep_the_exact_number(self):
        self.assertEqual(compare("P N S, C N S and C S F", "PNS, CNS and CSF"), [])
        self.assertTrue(compare("P N S", "CNS"))
        self.assertEqual(compare("Table thirteen point three. Cranial nerve VIII.",
                                 "Table 13.3. Cranial nerve eight."), [])
        self.assertEqual(compare("Grey matter. Brain stem. 90°", "Gray matter. Brainstem. 90 degrees"), [])
        self.assertTrue(compare("Cranial nerve IX", "Cranial nerve XI"))
        self.assertTrue(compare("Table thirteen point one", "Table 13.2"))
        self.assertTrue(compare("I move", "One move"))
        self.assertTrue(compare("90°", "90"))

    def test_measurements_initials_and_meaning(self):
        for expected, heard in [
            ("C O, S V and H R.", "CO, SV and HR."),
            ("A 70 kilogram, 154 pound person.", "A 70-kg, 154-lb person."),
            ("minus 60 millivolts", "−60 mV"),
            ("5.25 liters per minute", "5.25 L/min"),
            ("70 milliliters, 5 centimeters", "70 ml, 5 cm"),
            ("10,000,000 liters", "10 million liters"),
            ("60 to 100 beats per minute", "60–100 bpm"),
            ("afterload and chemoreceptors", "after load and chemo receptors"),
        ]:
            self.assertEqual(check_audio.compare(expected, heard), [], (expected, heard))
        for expected, heard, label in [
            ("60 mV", "−60 mV", "Quantity"), ("5 mL", "5 L", "Quantity"),
            ("1.1 mg", "11 mg", "Quantity"), ("70 kg", "70 lb", "Quantity"),
            ("The left atrium.", "The right atrium.", "Meaning"),
            ("It is not open.", "It is open.", "Meaning"),
            ("A clear signal.", "A signal.", "Missing"),
            ("A signal.", "A clear signal.", "Extra"),
            ("A signal.", "", "No transcript"), ("septa", "septo", "Wording"),
        ]:
            changes = check_audio.compare(expected, heard)
            self.assertEqual(category(dict(heard=heard, changes=changes)), label, (expected, heard))

    def test_transcript_cache_keys_depend_on_audio_and_model(self):
        torch, whisper = Mock(), Mock()
        torch.cuda.is_available.return_value = False
        root = DATA / "checks"
        root.mkdir(exist_ok=True)
        model = root / "whisper.pt"
        model.write_bytes(b"test")
        pcm = b"\x01\x00" * 16000
        with patch.dict(sys.modules, torch=torch, whisper=whisper), \
                patch("speech_scan.recognize", return_value="A signal") as recognize:
            with transcripts(root, model) as hear:
                self.assertEqual(hear(pcm), ("A signal", False))
                self.assertEqual(hear(bytes(32000)), ("", False))
            with transcripts(root, model) as hear:
                self.assertEqual(hear(pcm), ("A signal", True))
                self.assertFalse(hear(pcm[:-2])[1])
            model.write_bytes(b"updated")
            with transcripts(root, model) as hear:
                self.assertFalse(hear(pcm)[1])
        self.assertEqual(recognize.call_count, 3)

    def test_verification_ignores_format_not_content(self):
        self.assertEqual(check_audio.compare("Cardiopulmonary. Five to eight.",
                                             "Cardio-pulmonary, 5 to 8."), [])
        self.assertTrue(check_audio.compare("The opening is not closed.", "The opening is closed."))
        self.assertTrue(check_audio.compare("5.25 liters", "52.5 liters"))
        self.assertTrue(check_audio.compare("−60 mV", "60 mV"))
        self.assertEqual(check_audio.compare("septa", "septo")[0]["expected"], "septa")

    def test_sampling_is_bounded(self):
        items = [dict(expected="This is a complete sentence that is long enough for review.", pages=(i,))
                 for i in range(100)]
        items[18]["expected"] = "Flow equals rate times volume"
        items[37]["pages"] = (37, 38)
        subset = check_audio.choose(items)
        self.assertEqual(len(subset), 8)
        for i in (0, 18, 37, 99):
            self.assertIn(items[i], subset)

    def test_windows_render_resume_edit_decode(self):
        import imageio_ffmpeg
        root, book = get_book()
        prefs = defaults(book)
        voice = next(key for key in speaker.voices() if key.startswith("windows:"))
        def stopped():
            return len(list((root / "takes").glob("*.wav"))) >= 2
        with self.assertRaisesRegex(StudioError, "Stopped"):
            audio.render(root, book, prefs, voice, silent, cancelled=stopped)
        out = audio.render(root, book, prefs, voice, silent)
        self.assertGreaterEqual(out["reused"], 2)
        track = Path(out["path"])
        self.assertEqual(len(list(track.parent.glob("*.mp3"))), 2)
        for file in [track, *track.parent.glob("*.mp3")]:
            res = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin",
                                  "-i", str(file), "-vn", "-f", "null", "-"], capture_output=True, check=True)
            if file == track:
                self.assertIn(b"Chapter #0:1", res.stderr)
        old = {p: digest(p) for p in (root / "takes").glob("*.wav")}
        row = list(selection(book, prefs))[0][2][1]
        prefs["edits"][row["id"]] = "One signal begins the next heartbeat."
        edited = audio.render(root, book, prefs, voice, silent)
        self.assertEqual(edited["total"] - edited["reused"], 1)
        self.assertTrue(all(digest(p) == h for p, h in old.items()))
        self.assertNotEqual(out["path"], edited["path"])
        cached = audio.render(root, book, prefs, voice, silent)
        self.assertEqual(cached["total"], cached["reused"])
        prefs["pace"] = "Roomy"
        paced = audio.render(root, book, prefs, voice, silent)
        self.assertEqual(paced["total"], paced["reused"])
        self.assertNotEqual(cached["path"], paced["path"])
        folder, clips, total = check_audio.targets(root, book, Path(paced["path"]).parent.name)
        self.assertEqual(total, paced["total"])
        self.assertGreater(len(check_audio.clip_pcm(folder, clips[0])), 1600)
        # A completed plan remains checkable even without the original voice.
        with patch.object(speaker, "identity", side_effect=AssertionError):
            _, every, count = check_audio.targets(root, book, folder.name, full=True)
        self.assertGreater(count, len(clips))
        self.assertEqual(len(every), count)
        decoded = [(item["chapter"], len(pcm)) for item, pcm in chapter_pcm(folder, every, lambda: False)]
        self.assertEqual(len(decoded), count)
        self.assertEqual({chapter for chapter, _ in decoded}, {0, 1})
        with self.assertRaisesRegex(StudioError, "gap or overlap"):
            list(chapter_pcm(folder, [dict(every[0], start=1)], lambda: False))
        with patch.object(check_audio, "runtime", return_value=(None, None)), \
                patch.object(check_audio, "transcripts", return_value=nullcontext(lambda pcm: ("words", False))):
            check_audio.verify(root, book, folder.name, silent, lambda: False)
            self.assertEqual(check_audio.report_path(folder).name, "speech-check.json")
            with self.assertRaisesRegex(StudioError, "stopped"):
                check_audio.verify(root, book, folder.name, silent, lambda: True, full=True)
            self.assertEqual(check_audio.report_path(folder).name, "speech-check.json")
            report = check_audio.verify(root, book, folder.name, silent, lambda: False, full=True)
            self.assertEqual(report["reviewed"], count)
            self.assertEqual(check_audio.report_path(folder).name, "speech-check-full.json")
        with self.assertRaises(StudioError):
            check_audio.targets(root, book, "../wrong-folder")


class DesktopTests(unittest.TestCase):
    def test_try_save_restore_pronunciation(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from window import Studio
        from pronunciation_ui import PronunciationDialog
        from speech_options import SpeechOptions
        app = QApplication.instance() or QApplication([])
        _, book = get_book()
        key = "f" * 64
        write(project(key) / f"book-v{VERSION}.json", book)
        window = Studio()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        window.show()
        window.loaded(key)
        window.voice.setCurrentIndex(next(i for i in range(window.voice.count())
                                          if window.voice.itemData(i).startswith("windows:")))
        app.processEvents()

        def audition(dialog):
            dialog.search.setText("valve")
            self.assertEqual(len(dialog.hits), 2)
            dialog.target.setText("https://example.org")
            self.assertFalse(dialog.apply.isEnabled())
            dialog.target.setText("val-v")
            self.assertIn("val-v", dialog.proposed)
            self.assertTrue(dialog.fold.isChecked())
            for btn in (dialog.before, dialog.after):
                btn.click()
                start = time.monotonic()
                while window.busy and time.monotonic() - start < 20:
                    app.processEvents()
                    time.sleep(.01)
                self.assertFalse(window.busy)
                self.assertFalse(dialog.running)
                self.assertTrue(window.player.isActive())
                dialog.stop.click()
                self.assertFalse(window.player.isActive())
            self.assertNotIn("valve", window.prefs.get("replacements", {}))
            dialog.apply.click()
            return dialog.result()

        with patch("winsound.PlaySound"), patch.object(PronunciationDialog, "exec", audition):
            window.pronunciations()
        saved = read(window.settings)
        self.assertEqual(saved["replacements"], {"valve":"val-v"})
        self.assertEqual(saved["folded_terms"], ["valve"])
        self.assertFalse((window.output / "index.json").exists())
        speech_dialog = SpeechOptions(window, book["chapters"][0], None, saved, True)
        self.assertEqual(speech_dialog.table.item(0, 2).checkState(), Qt.Checked)
        speech_dialog.reject()
        dialog = PronunciationDialog(window, initial="valve")
        self.assertEqual(dialog.target.text(), "val-v")
        dialog.target.setText("different")
        dialog.reject()
        self.assertEqual(read(window.settings)["replacements"], {"valve":"val-v"})
        def remove(dialog):
            dialog.remove.click()
            return dialog.result()
        with patch.object(PronunciationDialog, "exec", remove):
            window.pronunciations(term="valve")
        self.assertEqual(read(window.settings)["replacements"], {})
        window.close()

    def test_desktop_workflow(self):
        from PySide6.QtCore import QMimeData, Qt, QPoint, QPointF, QUrl
        from PySide6.QtGui import QDropEvent, QDragEnterEvent
        from PySide6.QtWidgets import QApplication
        from window import Studio
        app = QApplication.instance() or QApplication([])
        app.setStyle("Fusion")
        window = Studio()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        window.show()
        app.processEvents()
        def wait():
            start = time.monotonic()
            while window.busy and time.monotonic()-start < 40:
                app.processEvents()
                time.sleep(.01)
            self.assertFalse(window.busy)
            self.assertFalse(window.failure, window.failure)
            self.assertIsNotNone(window.result)
            app.processEvents()
        get_book()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(DATA / "Sample book.pdf"))])
        options = (Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        enter = QDragEnterEvent(QPoint(12, 12), *options)
        window.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        window.dropEvent(QDropEvent(QPointF(12, 12), *options))
        wait()
        self.assertEqual(window.list.count(), 2)
        from speech_options import SpeechOptions
        with patch("speech_options.voices", return_value={"qwen:Mira": "Mira"}):
            dialog = SpeechOptions(window, window.book["chapters"][0], window.current, window.prefs, True)
        self.assertTrue(dialog.flags["gpu_graphs"].isChecked())
        dialog.flags["gpu_graphs"].setChecked(False)
        self.assertTrue(dialog.flags["keep_gpu"].isChecked())
        dialog.flags["keep_gpu"].setChecked(False)
        dialog.table.item(0, 0).setText("valve")
        dialog.table.item(0, 1).setText("https://example.org")
        self.assertFalse(dialog.apply.isEnabled())
        dialog.table.item(0, 1).setText("VALVE")
        dialog.pace.setCurrentText("Roomy")
        dialog.accept()
        window.prefs.update(dialog.changes)
        window.preset("Recaps")
        self.assertEqual(window.model.rowCount(), 2)
        window.preset("Drive")
        window.list.setCurrentRow(1)
        window.pick(False)
        self.assertEqual(window.prefs["chapters"], [1])
        window.first.setValue(2)
        window.view.setCurrentIndex(1)
        window.search.setText("Valve -")
        self.assertEqual(window.model.rowCount(), 1)
        chosen = window.current
        window.toggle.click()
        self.assertTrue(includes(chosen, window.prefs))
        window.search.clear()
        window.view.setCurrentIndex(0)
        window.edit.setPlainText("A new start to the passage.")
        self.assertTrue(window.apply_text.isEnabled())
        window.apply_text.click()
        self.assertFalse(window.apply_text.isEnabled())
        with patch("winsound.PlaySound") as play:
            window.preview.click()
            wait()
            self.assertTrue(play.called)
            window.silence()
            window.retake.click()
            wait()
            self.assertTrue(window.previous.isEnabled())
            window.previous.click()
            wait()
            window.silence()
        window.create.click()
        wait()
        self.assertTrue(Path(window.result["path"]).is_file())
        folder, clips, total = check_audio.targets(window.root, window.book, window.output.name)
        for item in clips:
            item.update(heard=item["expected"], changes=[])
        focus = next(item for item in clips if "passage" in item["expected"])
        focus["changes"] = [dict(expected="passage", heard="message")]
        write(folder / "speech-check.json", dict(total=total, samples=clips))
        from review import AudioReview, CheckScope
        from PySide6.QtWidgets import QDialog, QPushButton
        scope = CheckScope(window)
        next(b for b in scope.findChildren(QPushButton) if b.text() == "Check every recording").click()
        self.assertTrue(scope.full)
        self.assertEqual(scope.result(), QDialog.Accepted)
        review = AudioReview(window, folder)
        self.assertEqual(review.item["changes"][0]["expected"], "passage")
        self.assertEqual(review.list.count(), 1)
        review.search.setText("no such text")
        self.assertFalse(review.go.isEnabled())
        review.search.clear()
        review.mark.click()
        self.assertEqual(review.list.count(), 0)
        review.reject()
        review = AudioReview(window, folder)
        review.filter.setCurrentText("Reviewed")
        self.assertEqual(review.list.count(), 1)
        self.assertEqual(review.mark.text(), "Reopen")
        review.mark.click()
        review.reject()
        from pronunciation_ui import PronunciationDialog
        def open_fix(dialog):
            self.assertTrue(dialog.pronounce.isEnabled())
            dialog.pronounce.click()
            return dialog.result()

        def inspect_fix(dialog):
            self.assertEqual(dialog.term, "passage")
            self.assertIn(dialog.hits[dialog.position].row["id"], focus["ids"])
            self.assertFalse(dialog.target.text())
            dialog.reject()
            return dialog.result()

        previous_rules = window.prefs["replacements"].copy()
        with patch.object(AudioReview, "exec", open_fix), patch.object(PronunciationDialog, "exec", inspect_fix):
            window.check_export()
        self.assertEqual(window.prefs["replacements"], previous_rules)
        with patch.object(AudioReview, "exec", return_value=QDialog.Accepted):
            window.check_export()
        self.assertEqual(window.edit.textCursor().selectedText(), "passage")
        window.close()
        self.assertEqual(read(window.settings)["chapters"], [1])
        self.assertTrue(read(window.settings)["edits"])
        again = Studio()
        again.loaded(again.recent["key"])
        self.assertEqual(again.list.currentRow(), 1)
        self.assertEqual(again.prefs["edits"], window.prefs["edits"])
        self.assertEqual(again.prefs["pace"], "Roomy")
        self.assertFalse(again.prefs["gpu_graphs"])
        self.assertFalse(again.prefs["keep_gpu"])
        self.assertEqual(again.prefs["replacements"], {"valve": "VALVE"})
        self.assertEqual(again.output, window.output)
        again.close()


class WorkerTests(unittest.TestCase):
    """Exercise real Qt child processes without depending on a GPU in the test suite."""
    def setUp(self):
        import worker
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.runner = worker.Worker(None, idle_ms=500)
        self.events = []
        self.runner.completed.connect(lambda result, error: self.events.append((result, error)))
        self.fixture = DATA / "worker-fixture"
        script = self.fixture / "studio" / "jobs.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("""
import json, sys
for n, line in enumerate(sys.stdin.buffer, 1):
    job = json.loads(line)
    if job["action"] == "disconnect" and n > 1:
        sys.exit(1)
    print("STUDIO " + json.dumps(dict(result=dict(index=n, text=job["text"]), ready=True)), flush=True)
""", encoding="utf8")
        root = patch.object(worker, "ROOT", self.fixture)
        root.start()
        self.addCleanup(root.stop)
        self.addCleanup(self.runner.shutdown)

    def wait(self, done):
        start = time.monotonic()
        while not done() and time.monotonic() - start < 6:
            self.app.processEvents()
            time.sleep(.005)
        self.assertTrue(done(), self.events)

    def send(self, action="render", key="same"):
        number = len(self.events)
        self.runner.start(sys.executable, dict(action=action, text="café × 2"), key)
        self.wait(lambda: len(self.events) > number)
        result, error = self.events[-1]
        self.assertFalse(error)
        self.assertEqual(result["text"], "café × 2")
        return result["index"]

    def test_worker_reuse_and_idle_release(self):
        self.assertEqual(self.send(), 1)
        self.assertEqual(self.send(), 2)
        self.assertTrue(self.runner.idle.isActive())
        self.wait(lambda: self.runner.process is None)
        self.assertEqual(self.send(), 1)
        self.runner.release()
        self.wait(lambda: self.runner.process is None)
        self.assertFalse(self.runner.idle.isActive())

    def test_worker_restart_change_and_close(self):
        self.assertEqual(self.send(), 1)
        self.assertEqual(self.send("disconnect"), 1)
        self.assertEqual(self.send(key="different"), 1)
        self.runner.release()
        self.assertEqual(self.send(), 1)
        self.runner.shutdown()
        self.assertIsNone(self.runner.process)
        self.assertEqual(len(self.events), 4)

    def test_worker_cancel_during_release(self):
        self.assertEqual(self.send(), 1)
        self.runner.release()
        self.runner.start(sys.executable, dict(action="render", text="cancel"), "new")
        self.runner.cancel()
        self.wait(lambda: len(self.events) == 2)
        self.assertIsNone(self.events[-1][0])
        self.assertIsNone(self.runner.process)
        self.assertEqual(self.send(), 1)


class MusicAndBalanceTests(unittest.TestCase):
    def test_mood_detection_and_vocal_sanitization(self):
        _, book = get_book()
        mood, reason = music.analyze_mood(book)
        self.assertEqual(mood, "focus")
        self.assertTrue(reason)
        mystery = dict(title="The Midnight Detective", structured=False, pages=1,
                       chapters=[dict(title="Ch 1", rows=[passage("A shadow crept down the dark corridor toward the suspect and the clue.")])])
        self.assertEqual(music.analyze_mood(mystery)[0], "suspense")
        scifi = dict(title="Voyage Beyond the Nebula", structured=False, pages=1,
                     chapters=[dict(title="Ch 1", rows=[passage("The starship crossed the galaxy toward the ancient planet orbit.")])])
        self.assertEqual(music.analyze_mood(scifi)[0], "cinematic")
        cleaned = music.sanitize_instrumental_prompt("warm piano with choir, lead vocals, and singing")
        self.assertNotIn("vocal", cleaned.lower().replace("no vocals", ""))
        self.assertNotIn("choir", cleaned.lower())
        self.assertIn("instrumental", cleaned.lower())

    def test_ambient_seamless_loop_continuity_and_cache(self):
        import numpy as np
        import wave
        _, book = get_book()
        prefs = dict(defaults(book), music=dict(music.defaults(), enabled=True, engine="ambient",
                                                mood="auto", duration=20, seed=2026))
        first = music.ensure_bed(book, prefs, silent)
        self.assertFalse(first["cached"])
        self.assertEqual(first["mood"], "focus")
        path = Path(first["path"])
        self.assertTrue(path.is_file())
        with wave.open(str(path), "rb") as w:
            self.assertEqual(w.getnchannels(), 2)
            self.assertEqual(w.getframerate(), music.MUSIC_RATE)
            raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
        stereo = raw.reshape(-1, 2)
        self.assertTrue(np.isfinite(stereo).all())
        # Equal-power loop wrap continuity: seam jump must be tiny (zero audible click).
        wrap_jump = float(np.max(np.abs(stereo[0] - stereo[-1])))
        self.assertLess(wrap_jump, 0.05)
        second = music.ensure_bed(book, prefs, silent)
        self.assertTrue(second["cached"])
        self.assertEqual(second["path"], first["path"])
        prefs["music"]["seed"] = 2027
        third = music.ensure_bed(book, prefs, silent)
        self.assertFalse(third["cached"])
        self.assertNotEqual(third["path"], first["path"])

    def test_custom_audio_file_import(self):
        _, book = get_book()
        prefs = dict(defaults(book), music=dict(music.defaults(), enabled=True, engine="ambient",
                                                mood="calm", duration=20, seed=333))
        src_bed = music.ensure_bed(book, prefs, silent)["path"]
        file_prefs = dict(defaults(book), music=dict(music.defaults(), enabled=True, engine="file",
                                                     custom_file=src_bed))
        imported = music.ensure_bed(book, file_prefs, silent)
        self.assertEqual(imported["engine"], "file")
        self.assertIsNotNone(music.inspect_music_wav(Path(imported["path"])))

    def test_auto_balancing_quality_and_never_drowns_narration(self):
        import numpy as np
        import wave
        _, book = get_book()
        voice = next(k for k in speaker.voices() if k.startswith("windows:"))
        work_dir = DATA / "balance-test"
        work_dir.mkdir(parents=True, exist_ok=True)
        clip_a = work_dir / "a.wav"
        clip_b = work_dir / "b.wav"
        eng = speaker.load(voice)
        eng.speak("A heartbeat begins with an electrical signal traveling across the atrium.", clip_a, 1)
        eng.speak("Pressure differences guide the direction of blood flow through every valve.", clip_b, 2)
        with wave.open(str(clip_a), "rb") as wa, wave.open(str(clip_b), "rb") as wb:
            rate = wa.getframerate()
            pcm = wa.readframes(wa.getnframes()) + bytes(int(rate * 2.5) * 2) + wb.readframes(wb.getnframes())
        voice_wav = work_dir / "voice_paused.wav"
        with wave.open(str(voice_wav), "wb") as out:
            out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            out.writeframes(pcm)

        prefs = dict(defaults(book), music=dict(music.defaults(), enabled=True, engine="ambient",
                                                mood="focus", duration=22, seed=777))
        bed = music.ensure_bed(book, prefs, silent)["path"]

        metrics = {}
        for name in ("Subtle", "Balanced", "Cinematic"):
            cfg = dict(prefs["music"], balance=name, target_lufs=-19.0, intro_outro=True)
            mixed = work_dir / f"mix_{name}.wav"
            prefix = work_dir / f"stems_{name}"
            mixing.mix_preview(voice_wav, bed, mixed, cfg, stems_prefix=prefix)
            m = mixing.analyze_balance(str(prefix) + "_voice.wav", str(prefix) + "_music.wav", mixed)
            metrics[name] = m
            self.assertAlmostEqual(m["lufs"], -19.0, delta=1.5, msg=(name, m))
            self.assertLessEqual(m["true_peak_dbtp"], -1.5, msg=(name, m))
            self.assertEqual(m["clipped_samples"], 0, msg=(name, m))
            self.assertGreaterEqual(m["duck_depth_db"], 4.0, msg=(name, m))
        self.assertGreaterEqual(metrics["Subtle"]["active_smr_db"], 22.0)
        self.assertGreaterEqual(metrics["Balanced"]["active_smr_db"], 18.0)
        self.assertGreaterEqual(metrics["Cinematic"]["active_smr_db"], 15.0)
        self.assertGreater(metrics["Subtle"]["active_smr_db"], metrics["Balanced"]["active_smr_db"])
        self.assertGreater(metrics["Balanced"]["active_smr_db"], metrics["Cinematic"]["active_smr_db"])

    def test_full_audiobook_export_with_music_cover_flac_transcript_and_verify(self):
        import imageio_ffmpeg
        from PySide6.QtGui import QImage, QColor
        root, book = get_book()
        voice = next(k for k in speaker.voices() if k.startswith("windows:"))
        cover = DATA / "cover-test.png"
        img = QImage(200, 200, QImage.Format_RGB32)
        img.fill(QColor("#4934bd"))
        self.assertTrue(img.save(str(cover), "PNG"))
        copy_dest = DATA / "user-copy-dest"
        copy_dest.mkdir(parents=True, exist_ok=True)

        prefs = defaults(book)
        prefs["music"] = dict(music.defaults(), enabled=True, engine="ambient", mood="auto",
                              duration=20, seed=901, vary_chapters=True, balance="Balanced",
                              intro_outro=True)
        prefs["export"] = dict(title="Heart Study Edition", author="Andrew Test",
                               narrator="David", year="2026", cover=str(cover),
                               mp3_bitrate="128k", aac_bitrate="128k", flac=True,
                               transcript=True, copy_to=str(copy_dest))
        out = audio.render(root, book, prefs, voice, silent)
        m4b = Path(out["path"])
        folder = m4b.parent
        self.assertTrue(m4b.is_file())
        self.assertEqual(len(list(folder.glob("*.mp3"))), 2)
        self.assertEqual(len(list(folder.glob("*.flac"))), 2)
        self.assertEqual(len(list(folder.glob("*.vtt"))), 2)
        self.assertEqual(len(list(folder.glob("*.srt"))), 2)
        self.assertTrue((copy_dest / "Heart Study Edition" / m4b.name).is_file())
        # Verify complete decode, chapter markers, and embedded cover artwork in M4B!
        res = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin",
                              "-i", str(m4b), "-f", "null", "-"], capture_output=True, check=True)
        self.assertIn(b"Chapter #0:1", res.stderr)
        self.assertIn(b"attached pic", res.stderr)
        # Verify Whisper timeline checker decodes seamlessly past musical intro/outro!
        chk_folder, every, count = check_audio.targets(root, book, folder.name, full=True)
        decoded = list(chapter_pcm(chk_folder, every, lambda: False))
        self.assertEqual(len(decoded), count)
        # Changing balance profile reuses 100% of speech recordings AND cached music beds!
        prefs["music"]["balance"] = "Subtle"
        rebalanced = audio.render(root, book, prefs, voice, silent)
        self.assertEqual(rebalanced["reused"], rebalanced["total"])
        self.assertTrue(rebalanced["music"]["cached"])

    def test_gpu_exclusivity_releases_qwen_for_acestep(self):
        job_music = dict(action="music_bed", key="a" * 64, prefs=dict(music=dict(enabled=True, engine="acestep")))
        self.assertIsNone(speaker.session_key(job_music))
        job_export = dict(action="render", key="a" * 64, voice="qwen:Mira", only=None,
                          prefs=dict(keep_gpu=True, music=dict(enabled=True, engine="acestep")))
        self.assertIsNone(speaker.session_key(job_export))

    def test_music_export_setup_dialogs_and_library(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from window import Studio
        from music_ui import MusicDialog
        from export_ui import ExportOptionsDialog
        from setup_ui import SetupDialog
        app = QApplication.instance() or QApplication([])
        _, book = get_book()
        key = "e" * 64
        write(project(key) / f"book-v{VERSION}.json", book)
        window = Studio()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        window.show()
        window.loaded(key)
        window.voice.setCurrentIndex(next(i for i in range(window.voice.count())
                                          if window.voice.itemData(i).startswith("windows:")))
        app.processEvents()

        # Test MusicDialog: enable ambient music, preview music + mixed narrator, apply!
        def run_music_dialog(dialog):
            dialog.enabled.setChecked(True)
            dialog.engine.setCurrentIndex(dialog.engine.findData("ambient"))
            dialog.duration.setCurrentIndex(0)  # 30s
            dialog.balance.setCurrentIndex(dialog.balance.findData("Balanced"))
            dialog.preview_music.click()
            start = time.monotonic()
            while window.busy and time.monotonic() - start < 25:
                app.processEvents()
                time.sleep(.01)
            self.assertFalse(window.busy)
            self.assertFalse(dialog.running)
            dialog.stop_audio()
            dialog.preview_mix.click()
            start = time.monotonic()
            while window.busy and time.monotonic() - start < 25:
                app.processEvents()
                time.sleep(.01)
            self.assertFalse(window.busy)
            self.assertFalse(dialog.running)
            dialog.stop_audio()
            dialog.apply_btn.click()
            return dialog.result()

        with patch("winsound.PlaySound"), patch.object(MusicDialog, "exec", run_music_dialog):
            window.music_settings()
        self.assertTrue(read(window.settings)["music"]["enabled"])
        self.assertIn("Music", window.music_button.text())
        self.assertTrue(window.preview_with_music.isVisible())

        # Test ExportOptionsDialog
        exp = ExportOptionsDialog(window)
        exp.author.setText("Jane Author")
        exp.flac.setChecked(True)
        exp.transcript.setChecked(True)
        exp.save_settings()
        window.prefs.update(exp.changes)
        window.save()
        self.assertEqual(read(window.settings)["export"]["author"], "Jane Author")
        self.assertTrue(read(window.settings)["export"]["flac"])

        # Test SetupDialog probes without altering config
        setup = SetupDialog(window)
        self.assertIn("Always ready", setup.rows["ambient"].text())
        setup.reject()

        # Test Library navigation
        window.show_library()
        self.assertEqual(window.stack.currentIndex(), 0)
        window.close()


class StorageOnboardingAndModelManagerTests(unittest.TestCase):
    def test_drives_recommendation_and_bootstrap_persistence(self):
        import storage
        drives = storage.list_drives()
        self.assertTrue(len(drives) >= 1)
        for d in drives:
            self.assertIn("letter", d)
            self.assertGreaterEqual(d["free_gb"], 0.0)
        rec = storage.recommend_storage_dir()
        self.assertEqual(rec.name, "AudiobookFromPDF")

        # Test save_bootstrap / load_bootstrap in an isolated LocalAppData folder
        iso = storage.directory(DATA / "test-bootstrap")
        fake_local = iso / "LocalAppData"
        fake_data = iso / "ChosenData"
        fake_models = iso / "ChosenModels"
        fake_ai = iso / "FakeAI"
        fake_ai.mkdir(parents=True, exist_ok=True)
        with patch.dict(os.environ, {"LOCALAPPDATA": str(fake_local)}):
            saved_path = storage.save_bootstrap(fake_data, fake_models, portable_ai=fake_ai)
            self.assertTrue(saved_path.is_file())
            loaded = storage.load_bootstrap()
            self.assertEqual(Path(loaded["data_dir"]), fake_data.resolve())
            self.assertEqual(Path(loaded["models_dir"]), fake_models.resolve())
            self.assertEqual(Path(loaded["portable_ai"]), fake_ai.resolve())

    def test_move_folder_verified_copies_skips_temp_and_rejects_nested(self):
        import storage
        base = storage.directory(DATA / "test-move")
        src = base / "src"
        dst = base / "dst"
        (src / "books" / "b1").mkdir(parents=True, exist_ok=True)
        (src / "temp").mkdir(parents=True, exist_ok=True)
        (src / "cache").mkdir(parents=True, exist_ok=True)
        (src / "books" / "b1" / "meta.json").write_text('{"ok":true}', encoding="utf8")
        (src / "temp" / "scratch.wav").write_bytes(b"temp-bytes")
        (src / "cache" / "hub.bin").write_bytes(b"cache-bytes")
        (src / "studio.lock").write_bytes(b"lock")

        # Reject nested destination inside source
        with self.assertRaises(StudioError):
            storage.move_folder_verified(src, src / "nested")

        # Cancellation leaves source untouched
        with self.assertRaises(StudioError):
            storage.move_folder_verified(src, base / "cancelled_dst", cancelled=lambda: True)
        self.assertTrue((src / "books" / "b1" / "meta.json").is_file())

        # Successful verified move skips temp/cache/studio.lock
        seen = []
        res = storage.move_folder_verified(src, dst, progress=lambda d, t, m: seen.append((d, t, m)))
        self.assertEqual(res["files"], 1)
        self.assertTrue((dst / "books" / "b1" / "meta.json").is_file())
        self.assertFalse((dst / "temp" / "scratch.wav").exists())
        self.assertFalse((dst / "cache" / "hub.bin").exists())
        self.assertFalse((dst / "studio.lock").exists())
        self.assertTrue(len(seen) >= 1)

    def test_model_manager_resumable_http_download_sha256_and_remove(self):
        import hashlib
        import io
        import urllib.error
        import model_manager
        import storage

        payload = b"AudiobookFromPDF-Model-Payload-" * 20000  # ~620 KB
        expected_sha = hashlib.sha256(payload).hexdigest()
        range_hits = []

        class FakeResponse(io.BytesIO):
            def __init__(self, data, status, headers):
                super().__init__(data)
                self.status = status
                self.headers = headers

        def fake_urlopen(req, timeout=45):
            rng = req.get_header("Range")
            if rng and rng.startswith("bytes="):
                bounds = rng.split("=", 1)[1].split("-", 1)
                start = int(bounds[0])
                end = int(bounds[1]) if bounds[1] else len(payload) - 1
                if start >= len(payload):
                    raise urllib.error.HTTPError(req.full_url, 416, "Range Not Satisfiable", {}, None)
                end = min(end, len(payload) - 1)
                chunk = payload[start:end + 1]
                range_hits.append((start, end))
                return FakeResponse(
                    chunk, 206,
                    {
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {start}-{end}/{len(payload)}",
                    },
                )
            return FakeResponse(payload, 200, {"Content-Length": str(len(payload))})

        url = "https://models.local.test/model.bin"
        models_root = storage.directory(DATA / "test-models-dl")

        # YouTube forbids '<' and '>' in descriptions (e.g. 'Urine volume <2L/day')
        clean_desc = youtube_ai.sanitize_description(
            "• Urine volume <2L/day and GFR >= 90 -> filtered cleanly <tag>."
        )
        self.assertNotIn("<", clean_desc)
        self.assertNotIn(">", clean_desc)
        self.assertIn("less than 2L/day", clean_desc)
        self.assertIn("≥ 90", clean_desc)
        self.assertIn("→", clean_desc)

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            # 1. Fresh download + SHA-256 verification
            target1 = models_root / "fresh" / "model.bin"
            written = model_manager.download_file_resumable(url, target1, expected_sha256=expected_sha)
            self.assertEqual(written, len(payload))
            self.assertEqual(target1.read_bytes(), payload)
            self.assertFalse(target1.with_suffix(".bin.part").exists())

            # 2. Resume from existing partial .part file via HTTP Range (206)
            target2 = models_root / "resumed" / "model.bin"
            target2.parent.mkdir(parents=True, exist_ok=True)
            partial_len = 123456
            target2.with_suffix(".bin.part").write_bytes(payload[:partial_len])
            written2 = model_manager.download_file_resumable(url, target2, expected_sha256=expected_sha)
            self.assertEqual(written2, len(payload))
            self.assertEqual(target2.read_bytes(), payload)
            self.assertIn(partial_len, [s for s, _ in range_hits])

            # 2b. Parallel multi-stream Range download + SHA-256 verification
            target_par = models_root / "parallel" / "model.bin"
            written_par = model_manager.download_file_resumable(
                url, target_par, expected_sha256=expected_sha,
                min_parallel_bytes=64 * 1024, workers=4,
            )
            self.assertEqual(written_par, len(payload))
            self.assertEqual(target_par.read_bytes(), payload)
            self.assertFalse(target_par.with_suffix(".bin.part.meta").exists())

            # 3. SHA-256 mismatch rejects and deletes corrupt .part
            target3 = models_root / "badsha" / "model.bin"
            with self.assertRaises(StudioError):
                model_manager.download_file_resumable(url, target3, expected_sha256="0" * 64)
            self.assertFalse(target3.exists())
            self.assertFalse(target3.with_suffix(".bin.part").exists())

            # 4. Pack lifecycle: available -> installed -> remove_pack
            test_pack = model_manager.ModelPack(
                id="unit_test_pack",
                name="Unit Test Pack",
                category="Testing",
                hardware="CPU",
                license="MIT",
                summary="Local test pack",
                subdir="unitpack",
                files=(model_manager.ModelFile("model.bin", url, 1, sha256=expected_sha),),
            )
            with patch.dict(model_manager.PACKS, {"unit_test_pack": test_pack}):
                st0 = model_manager.pack_status("unit_test_pack", models_root)
                self.assertEqual(st0["state"], "available")
                st1 = model_manager.download_pack("unit_test_pack", models_root)
                self.assertEqual(st1["state"], "installed")
                self.assertEqual(st1["source"], "managed")
                removed = model_manager.remove_pack("unit_test_pack", models_root)
                self.assertEqual(removed, 1)
                st2 = model_manager.pack_status("unit_test_pack", models_root)
                self.assertEqual(st2["state"], "available")

    def test_managed_models_discovery_for_music_whisper_and_qwen(self):
        import check_audio
        import music
        import speaker
        import storage

        base = storage.directory(DATA / "test-discovery")
        fake_portable = base / "FakeComfy"
        (fake_portable / "python_embeded").mkdir(parents=True, exist_ok=True)
        (fake_portable / "python_embeded" / "python.exe").write_bytes(b"")
        (fake_portable / "ComfyUI" / "comfy" / "ldm" / "ace").mkdir(parents=True, exist_ok=True)
        (fake_portable / "ComfyUI" / "comfy" / "ldm" / "ace" / "ace_step15.py").write_text("# stub", encoding="utf8")

        custom_models = base / "CustomModels"
        (custom_models / "whisper").mkdir(parents=True, exist_ok=True)
        (custom_models / "whisper" / "small.en.pt").write_bytes(b"whisper")
        (custom_models / "acestep" / "diffusion_models").mkdir(parents=True, exist_ok=True)
        (custom_models / "acestep" / "text_encoders").mkdir(parents=True, exist_ok=True)
        (custom_models / "acestep" / "vae").mkdir(parents=True, exist_ok=True)
        (custom_models / "acestep" / "diffusion_models" / "acestep_v1.5_turbo.safetensors").write_bytes(b"unet")
        (custom_models / "acestep" / "text_encoders" / "qwen_0.6b_ace15.safetensors").write_bytes(b"clip1")
        (custom_models / "acestep" / "vae" / "ace_1.5_vae.safetensors").write_bytes(b"vae")
        (custom_models / "qwen-tts" / "Qwen3-TTS-12Hz-1.7B-Base").mkdir(parents=True, exist_ok=True)
        (custom_models / "qwen-tts" / "Qwen3-TTS-12Hz-1.7B-Base" / "model.safetensors").write_bytes(b"qwen")

        orig_models = storage.MODELS_DIR
        try:
            storage.MODELS_DIR = custom_models
            write(DATA / "music.json", {"portable": str(fake_portable)})
            ace = music.discover_acestep()
            self.assertIsNotNone(ace)
            self.assertEqual(ace["variant"], "Turbo")
            self.assertEqual(ace["unet"].parent.parent, custom_models / "acestep")

            wh = check_audio.runtime()
            self.assertIsNotNone(wh)
            self.assertEqual(wh[1], custom_models / "whisper" / "small.en.pt")

            qpath = speaker.model_path(fake_portable)
            self.assertEqual(qpath, custom_models / "qwen-tts" / "Qwen3-TTS-12Hz-1.7B-Base")
        finally:
            storage.MODELS_DIR = orig_models
            (DATA / "music.json").unlink(missing_ok=True)

    def test_diagnostics_redaction_no_file_lock_and_awake_guard(self):
        import diagnostics
        from power import AwakeGuard

        self.assertEqual(diagnostics.redact(r"C:\Users\Alice\Books\demo.pdf"), r"C:\Users\<user>\Books\demo.pdf")
        diagnostics.info(r"Opened C:\Users\Bob\secret.pdf")
        diagnostics.log_worker_stderr(r"Traceback in C:\Users\Bob\worker.py")
        summary = diagnostics.diagnostic_summary()
        self.assertIn("<user>", summary)
        self.assertNotIn("Alice", summary)
        self.assertNotIn("Bob", summary)
        # Verify zero open Windows file lock on studio.log
        log_file = diagnostics.log_path()
        self.assertTrue(log_file.is_file())
        log_file.unlink()
        self.assertFalse(log_file.exists())

        with AwakeGuard() as guard:
            self.assertTrue(guard._active)
        self.assertFalse(guard._active)

    def test_onboarding_and_tabbed_setup_dialogs(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from onboarding_ui import OnboardingDialog
        from setup_ui import SetupDialog
        from window import Studio

        app = QApplication.instance() or QApplication([])
        ob = OnboardingDialog()
        self.assertGreaterEqual(ob.drive_list.count(), 1)
        self.assertTrue(ob.same_folder.isChecked())
        self.assertTrue(ob.models_widget.isHidden())
        ob.same_folder.setChecked(False)
        self.assertFalse(ob.models_widget.isHidden())
        ob.reject()

        window = Studio()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        dlg = SetupDialog(window)
        self.assertEqual(dlg.tabs.count(), 3)
        self.assertGreaterEqual(dlg.pack_list.count(), 4)
        self.assertIn("Download", dlg.dl_btn.text())
        dlg.reject()
        window.close()


class YouTubeVideoTests(unittest.TestCase):
    def test_video_pipeline_figures_slides_captions_thumbnail_and_mp4(self):
        import fitz
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        import audio
        import music
        import storage
        import video
        from video_ui import VideoDialog
        from window import Studio

        app = QApplication.instance() or QApplication([])
        base = storage.directory(DATA / "test-youtube")

        # 1. Build a real synthetic OpenStax-style PDF with CC BY-NC-SA 4.0 + an embedded diagram + Figure 1.1 caption
        pdf_path = base / "openstax_demo.pdf"
        fig_img_path = base / "diagram.png"
        qimg = QImage(360, 220, QImage.Format_RGB32)
        qimg.fill(Qt.cyan)
        qimg.save(str(fig_img_path), "PNG")

        doc = fitz.open()
        p1 = doc.new_page()
        p1.insert_text((72, 72), "OpenStax Anatomy Demo\nAccess for free at openstax.org\n"
                       "Licensed under Creative Commons Attribution Non-Commercial ShareAlike 4.0 International License (CC BY-NC-SA 4.0).\n"
                       "https://openstax.org/details/books/anatomy-and-physiology-2e")
        p2 = doc.new_page()
        p2.insert_text((72, 60), "Chapter 1 Demo Nervous System")
        p2.insert_image(fitz.Rect(100, 90, 460, 310), filename=str(fig_img_path))
        p2.insert_text((72, 326), "FIGURE 1.1 Neural Pathway Overview. Shows how signals travel cleanly. (credit: OpenStax)")
        p2.insert_text((72, 370), "1.1 Overview of Signals")
        p2.insert_text((72, 400), "The nervous system coordinates sensory input and motor output as shown in Figure 1.1.")
        doc.set_toc([[1, "Chapter 1 Demo Nervous System", 2]])
        doc.save(str(pdf_path))
        doc.close()

        # 2. Verify auto license detection
        lic = video.detect_license(pdf_path)
        self.assertTrue(lic["is_noncommercial"])
        self.assertIn("CC BY-NC-SA 4.0", lic["license_name"])
        self.assertIn("openstax.org", lic["short_footer"])

        # 3. Verify PDF figure extraction
        figs = video.extract_chapter_figures(pdf_path, 1, 2, base / "figs")
        self.assertIn("1.1", figs)
        self.assertTrue(Path(figs["1.1"]["image"]).is_file())
        self.assertIn("credit: OpenStax", figs["1.1"]["credit"])

        # 4. Scan PDF, render a quick Windows + Ambient audiobook export, then build a real 1080p YouTube MP4!
        from reader import scan, read_book
        key = scan(pdf_path, lambda *_: None)
        root = project(key)
        self.assertTrue((root / "source.json").is_file())
        book = read_book(root)
        prefs = defaults(book)
        prefs["chapters"] = [len(book["chapters"]) - 1]
        prefs["music"] = music.defaults(prefs)
        prefs["music"].update(enabled=True, engine="ambient", duration=20, balance="Balanced")
        prefs["video"] = video.defaults(prefs)
        prefs["video"].update(
            enabled=True, theme="dark", art_engine="canvas", resolution="720p",
            sync_figures=True, live_captions=True, show_waveform=True,
            companion_label="Osteon Study Companion", companion_url="https://example.org/osteon",
        )
        win_voice = next(v for v in speaker.voices() if v.startswith("windows:"))
        res_audio = audio.render(root, book, prefs, win_voice, lambda *_: None)
        edition = Path(res_audio["path"]).parent.name

        res_vid = video.generate_youtube_video(root, book, prefs, edition, lambda *_: None)
        mp4 = Path(res_vid["path"])
        thumb = Path(res_vid["videos"][0]["thumbnail"])
        yt_txt = Path(res_vid["videos"][0]["youtube_txt"])
        self.assertTrue(mp4.is_file() and mp4.stat().st_size > 20_000)
        self.assertTrue(thumb.is_file() and thumb.stat().st_size > 5_000)
        self.assertTrue(yt_txt.is_file())
        self.assertIn(res_vid["qa_overall"], ("PASS", "WARN"))
        self.assertGreaterEqual(res_vid["qa_total"], 5)
        qa_txt = Path(res_vid["videos"][0]["qa_report"])
        self.assertTrue(qa_txt.is_file())
        self.assertIn("AUTOMATED PRODUCTION QA REPORT", qa_txt.read_text("utf8"))
        desc = yt_txt.read_text("utf8")
        self.assertIn("Osteon Study Companion", desc)
        self.assertIn("openstax.org", desc)
        self.assertIn("0:00", desc)
        self.assertGreaterEqual(res_vid["total_figures"], 1)

        # Verify FFmpeg sees both h264 video and aac audio streams in the produced MP4
        from imageio_ffmpeg import get_ffmpeg_exe
        probe = subprocess.run([get_ffmpeg_exe(), "-hide_banner", "-i", str(mp4)],
                               capture_output=True, text=True).stderr
        self.assertIn("Video: h264", probe)
        self.assertIn("Audio: aac", probe)

        # 5. Verify sticky defaults & VideoDialog UI
        window = Studio()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        window.loaded(key)
        self.assertEqual(window.latest_edition(), edition)
        dlg = VideoDialog(window)
        self.assertTrue(dlg.preview_btn.isEnabled())
        self.assertTrue(dlg.build_btn.isEnabled())
        dlg.companion_label.setText("Osteon — Anatomy in dimension")
        dlg.companion_url.setText("https://rorrimaesu.github.io/osteon-study/#courses")
        dlg.enabled.setChecked(True)
        dlg.save_and_close()
        self.assertEqual(video.global_defaults()["companion_label"], "Osteon — Anatomy in dimension")
        self.assertEqual(window.video_button.text(), "YouTube  ·  Auto")
        self.assertEqual(window.create.text(), "Create audiobook + video")
        window.close()

    def test_multi_image_model_discovery_and_shared_encoder_cleanup(self):
        import model_manager
        import storage
        import video

        base = storage.directory(DATA / "test-image-models")
        fake_comfy = base / "FakeComfy"
        (fake_comfy / "python_embeded").mkdir(parents=True, exist_ok=True)
        (fake_comfy / "python_embeded" / "python.exe").write_bytes(b"")
        (fake_comfy / "ComfyUI" / "comfy").mkdir(parents=True, exist_ok=True)
        (fake_comfy / "ComfyUI" / "comfy" / "sd.py").write_text("# stub", encoding="utf8")

        mroot = base / "MyModels"
        im = mroot / "image_models"
        (im / "diffusion_models").mkdir(parents=True, exist_ok=True)
        (im / "text_encoders").mkdir(parents=True, exist_ok=True)
        (im / "vae").mkdir(parents=True, exist_ok=True)
        (im / "diffusion_models" / "z_image_turbo_int8_convrot.safetensors").write_bytes(b"z")
        (im / "diffusion_models" / "flux-2-klein-4b.safetensors").write_bytes(b"f")
        (im / "text_encoders" / "qwen_3_4b_fp8_mixed.safetensors").write_bytes(b"q3")
        (im / "vae" / "ae.safetensors").write_bytes(b"ae")
        (im / "vae" / "flux2-vae.safetensors").write_bytes(b"f2v")

        orig_models = storage.MODELS_DIR
        try:
            storage.MODELS_DIR = mroot
            write(DATA / "music.json", {"portable": str(fake_comfy)})
            found = video.discover_image_models()
            self.assertIn("z_image_turbo", found)
            self.assertIn("flux2_klein_4b", found)
            # Auto picks Z-Image-Turbo first as best quality/speed default
            self.assertEqual(video.best_image_model("auto")["arch"], "z_image_turbo")
            self.assertEqual(video.best_image_model("flux2_klein_4b")["arch"], "flux2_klein_4b")
            # Removing FLUX.2 Klein must preserve shared qwen_3_4b_fp8_mixed.safetensors used by Z-Image-Turbo!
            model_manager.remove_pack("flux2_klein_4b", mroot)
            self.assertFalse((im / "diffusion_models" / "flux-2-klein-4b.safetensors").exists())
            self.assertTrue((im / "text_encoders" / "qwen_3_4b_fp8_mixed.safetensors").is_file())
            self.assertIn("z_image_turbo", video.discover_image_models())
        finally:
            storage.MODELS_DIR = orig_models
            (DATA / "music.json").unlink(missing_ok=True)

    def test_director_json_parsing_discovery_image_health_and_qa_report(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        import director
        import storage

        # 1. Robust JSON extraction with think tags & markdown fences
        raw = '<think>planning scene</think>\n```json\n{"art_prompt": "glowing neurons", "focus_title": "Neural Tube", "study_bullets": ["• Ectoderm folds inward.", "Neural crest forms PNS."]}\n```'
        parsed = director._extract_json_block(raw)
        self.assertEqual(parsed["focus_title"], "Neural Tube")
        bullets = director._sanitize_bullets(parsed["study_bullets"])
        self.assertEqual(bullets, ["Ectoderm folds inward.", "Neural crest forms PNS."])
        san = director._sanitize_prompt(parsed["art_prompt"], "dark")
        self.assertIn("no text", san.lower())

        # 2. Image health check catches flat/blank images and passes rich images
        base = storage.directory(DATA / "test-director")
        blank = base / "blank.png"
        q_blank = QImage(320, 180, QImage.Format_RGB32)
        q_blank.fill(Qt.black)
        q_blank.save(str(blank), "PNG")
        self.assertFalse(director.check_image_health(blank)["ok"])

        rich = base / "rich.png"
        from PySide6.QtGui import QColor
        q_rich = QImage(320, 180, QImage.Format_RGB32)
        for x in range(320):
            for y in range(180):
                q_rich.setPixelColor(x, y, QColor((x * 3) % 256, (y * 5) % 256, (x + y) % 256))
        q_rich.save(str(rich), "PNG")
        self.assertTrue(director.check_image_health(rich)["ok"])

        # 3. Director LLM discovery under storage.MODELS_DIR/llm/Qwen3-VL-4B-Instruct
        fake_comfy = base / "FakeComfy"
        (fake_comfy / "python_embeded").mkdir(parents=True, exist_ok=True)
        (fake_comfy / "python_embeded" / "python.exe").write_bytes(b"")
        mroot = base / "Models"
        qvl = mroot / "llm" / "Qwen3-VL-4B-Instruct"
        qvl.mkdir(parents=True, exist_ok=True)
        (qvl / "config.json").write_text("{}", encoding="utf8")
        (qvl / "model-00001-of-00002.safetensors").write_bytes(b"weights")
        orig_models = storage.MODELS_DIR
        try:
            storage.MODELS_DIR = mroot
            write(DATA / "music.json", {"portable": str(fake_comfy)})
            found = director.discover_director_llm()
            self.assertIsNotNone(found)
            self.assertEqual(found["id"], "qwen3_vl_4b")
        finally:
            storage.MODELS_DIR = orig_models
            (DATA / "music.json").unlink(missing_ok=True)

    def test_youtube_oauth_dpapi_loopback_pkce_and_redaction(self):
        import io
        import json
        import threading
        import urllib.parse
        import urllib.request
        from unittest.mock import patch
        import diagnostics
        import youtube_auth

        # 1. Token redaction in diagnostics
        leaked = "Authorization: Bearer ya29.secret_tok_123 refresh=1//0gABC_xyz GOCSPX-hidden99"
        redacted = diagnostics.redact(leaked)
        self.assertNotIn("ya29.secret_tok_123", redacted)
        self.assertNotIn("1//0gABC_xyz", redacted)
        self.assertNotIn("GOCSPX-hidden99", redacted)

        # 2. Windows DPAPI encryption round-trip hides plaintext at rest
        plain = b'{"refresh_token":"1//super-secret-refresh"}'
        cipher = youtube_auth.dpapi_encrypt(plain)
        self.assertNotIn(b"super-secret-refresh", cipher)
        self.assertEqual(youtube_auth.dpapi_decrypt(cipher), plain)

        # 3. Client JSON validation rejects Web client and accepts Desktop app client
        with self.assertRaises(StudioError):
            youtube_auth.import_client_secret({"web": {"client_id": "abc.apps.googleusercontent.com"}})
        imported = youtube_auth.import_client_secret({
            "installed": {
                "client_id": "123456-demo.apps.googleusercontent.com",
                "client_secret": "GOCSPX-demo-secret",
                "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        })
        self.assertEqual(imported["client_id"], "123456-demo.apps.googleusercontent.com")
        self.assertEqual(youtube_auth.load_oauth_client()["client_secret"], "GOCSPX-demo-secret")

        # 4. Full local loopback PKCE callback + token exchange + channel fetch + refresh + sign_out
        class FakeResp(io.BytesIO):
            def __init__(self, obj, status=200):
                super().__init__(json.dumps(obj).encode("utf8"))
                self.status = status
                self.headers = {}

        def fake_urlopen(req, timeout=30):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "oauth2.googleapis.com/token" in url:
                body = (req.data or b"").decode("utf8")
                if "grant_type=refresh_token" in body:
                    return FakeResp({"access_token": "ya29.refreshed", "expires_in": 3600})
                return FakeResp({"access_token": "ya29.initial", "refresh_token": "1//refresh_demo", "expires_in": 3600})
            if "youtube/v3/channels" in url:
                return FakeResp({"items": [{"id": "UC_TEST_123", "snippet": {"title": "Anatomy Audio Lab", "customUrl": "@anatomylab"}, "statistics": {"videoCount": "4"}, "status": {"longUploadsStatus": "allowed"}}]})
            if "oauth2.googleapis.com/revoke" in url:
                return FakeResp({})
            raise AssertionError(f"Unexpected URL: {url}")

        def simulate_browser(auth_url):
            parsed = urllib.parse.urlparse(auth_url)
            qs = urllib.parse.parse_qs(parsed.query)
            self.assertEqual(qs["code_challenge_method"][0], "S256")
            cb = f"{qs['redirect_uri'][0]}?code=demo_auth_code&state={qs['state'][0]}"
            def hit():
                with urllib.request.urlopen(cb, timeout=5) as r:
                    self.assertEqual(r.status, 200)
            threading.Thread(target=hit, daemon=True).start()

        orig_urlopen = urllib.request.urlopen
        def selective_urlopen(req, timeout=30):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "127.0.0.1" in url:
                return orig_urlopen(req, timeout=timeout)
            return fake_urlopen(req, timeout=timeout)

        with patch("urllib.request.urlopen", side_effect=selective_urlopen):
            ch = youtube_auth.sign_in(open_browser=simulate_browser, timeout=10)
            self.assertEqual(ch["channel_id"], "UC_TEST_123")
            self.assertEqual(youtube_auth.connected_channel()["title"], "Anatomy Audio Lab")

            # Force token expiry and verify auto-refresh
            vault = youtube_auth.load_token_vault()
            vault["expires_at"] = 0
            youtube_auth.save_token_vault(vault)
            self.assertEqual(youtube_auth.get_valid_access_token(), "ya29.refreshed")

            youtube_auth.sign_out()
            self.assertIsNone(youtube_auth.connected_channel())

        # 5. Manual paste import + Downloads auto-detection + 5-step OAuthGuideDialog wizard
        import storage
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from youtube_ui import OAuthGuideDialog
        app = QApplication.instance() or QApplication([])
        youtube_auth.clear_custom_client()
        dl_dir = storage.directory(DATA / "test-dl-detect")
        fake_json = dl_dir / "client_secret_999.apps.googleusercontent.com.json"
        fake_json.write_text(json.dumps({
            "installed": {
                "client_id": "999999-auto.apps.googleusercontent.com",
                "client_secret": "GOCSPX-auto-detect-demo",
            }
        }), encoding="utf8")
        detected = youtube_auth.find_latest_downloaded_client_json(search_dirs=[dl_dir])
        self.assertEqual(detected, fake_json)
        pasted = youtube_auth.import_client_id_and_secret("888888-paste.apps.googleusercontent.com", "GOCSPX-paste-demo")
        self.assertEqual(pasted["client_id"], "888888-paste.apps.googleusercontent.com")
        wiz = OAuthGuideDialog()
        wiz.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.assertEqual(wiz.pages.count(), 5)
        wiz.go_step(3)
        self.assertEqual(wiz.pages.currentIndex(), 3)
        wiz.close()
        youtube_auth.clear_custom_client()

    def test_youtube_ai_copywriter_thumbnail_lab_and_resumable_publisher(self):
        import io
        import json
        import urllib.error
        from unittest.mock import patch
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QApplication
        import storage
        import thumbnail_lab
        import youtube_ai
        import youtube_auth
        import youtube_publish
        from video_ui import VideoDialog
        from window import Studio

        app = QApplication.instance() or QApplication([])
        base = storage.directory(DATA / "test-yt-pub")
        root = storage.directory(base / "book")
        exp = storage.directory(root / "exports" / "ed001")
        mp4 = exp / "001 - Chapter 13 Nervous System.mp4"
        mp4.write_bytes(b"MP4DATA" * 40000)  # ~280 KB
        srt = exp / "001 - Chapter 13 Nervous System.srt"
        srt.write_text("1\n00:00:00,000 --> 00:00:03,000\nWelcome to Chapter 13.\n", encoding="utf8")
        yt_txt = exp / "001 - Chapter 13 Nervous System - YouTube.txt"
        yt_txt.write_text("Chapters:\n0:00 Chapter 13 Nervous System\n1:00 13.1 Embryology\n", encoding="utf8")
        qa_json = exp / "001 - Chapter 13 Nervous System - QA-Report.json"
        qa_json.write_text(json.dumps({"overall": "PASS", "passed_count": 9, "total_checks": 9, "checks": []}), encoding="utf8")
        (exp / "index.json").write_text("{}", encoding="utf8")

        # Create sample artwork & diagram
        art_p = exp / "video_art" / "art_00.png"
        art_p.parent.mkdir(parents=True, exist_ok=True)
        qart = QImage(640, 360, QImage.Format_RGB32)
        for x in range(640):
            for y in range(360):
                qart.setPixelColor(x, y, QColor((x // 3) % 256, (y // 2) % 256, 180))
        qart.save(str(art_p), "PNG")

        fig_p = exp / "video_figures" / "fig_13_1.png"
        fig_p.parent.mkdir(parents=True, exist_ok=True)
        qart.save(str(fig_p), "PNG")

        book = {"title": "Anatomy and Physiology 2e", "chapters": []}
        prefs = {
            "video": {
                "enabled": True, "theme": "dark", "llm_director": False, "auto_qa": True,
                "companion_label": "Osteon — Anatomy in dimension",
                "companion_url": "https://rorrimaesu.github.io/osteon-study/#courses",
            }
        }

        # 1. AI Copywriter + 4-Candidate Thumbnail Lab (deterministic fallback mode)
        pkg = youtube_ai.build_publish_package(root, book, prefs, "ed001")
        self.assertLessEqual(len(pkg["title"]), 100)
        self.assertLessEqual(len(pkg["description"]), 5000)
        self.assertIn("Osteon — Anatomy in dimension", pkg["description"])
        self.assertIn("0:00 Chapter 13 Nervous System", pkg["description"])
        self.assertEqual(len(pkg["thumbnails"]["candidates"]), 4)
        for c in pkg["thumbnails"]["candidates"]:
            p = Path(c["image"])
            self.assertTrue(p.is_file() and p.stat().st_size <= 2_000_000)

        # 2. QA Safety Gate blocks FAIL exports
        fail_pkg = dict(pkg, qa_overall="FAIL")
        with self.assertRaises(StudioError):
            youtube_publish.publish_edition(root, book, prefs, "ed001", package=fail_pkg)

        # 3. Full mocked chunked resumable upload (308 + 200) + thumbnail + playlist + captions + duplicate ledger
        calls = []
        class FakeYTResp(io.BytesIO):
            def __init__(self, obj=None, status=200, headers=None):
                super().__init__(json.dumps(obj or {}).encode("utf8"))
                self.status = status
                self.headers = headers or {}

        def fake_yt_urlopen(req, timeout=60):
            url = req.full_url
            method = req.get_method()
            calls.append((method, url))
            if "uploadType=resumable" in url and method == "POST":
                return FakeYTResp({}, 200, {"Location": "https://upload.youtube.test/sess1"})
            if "upload.youtube.test/sess1" in url and method == "PUT":
                cr = req.get_header("Content-range") or req.get_header("Content-Range") or ""
                end_part = int(cr.split("-")[1].split("/")[0])
                tot_part = int(cr.split("/")[1])
                if end_part + 1 < tot_part:
                    raise urllib.error.HTTPError(url, 308, "Resume Incomplete", {"Range": f"bytes=0-{end_part}"}, None)
                return FakeYTResp({"id": "YT_VID_999", "status": {"privacyStatus": "private"}}, 200)
            if "thumbnails/set" in url:
                return FakeYTResp({"items": [{}]}, 200)
            if "youtube/v3/playlists" in url and method == "GET":
                return FakeYTResp({"items": []}, 200)
            if "youtube/v3/playlists" in url and method == "POST":
                return FakeYTResp({"id": "PL_BOOK_1"}, 200)
            if "youtube/v3/playlistItems" in url and method == "GET":
                return FakeYTResp({"items": []}, 200)
            if "youtube/v3/playlistItems" in url and method == "POST":
                return FakeYTResp({"id": "PLI_1"}, 200)
            if "upload/youtube/v3/captions" in url:
                return FakeYTResp({"id": "CAP_1"}, 200)
            if "youtube/v3/videos" in url and method == "PUT":
                return FakeYTResp({"id": "YT_VID_999"}, 200)
            raise AssertionError(f"Unexpected YouTube call: {method} {url}")

        with patch("youtube_auth.get_valid_access_token", return_value="ya29.fake"), \
             patch("youtube_publish.CHUNK_BYTES", 100_000), \
             patch("urllib.request.urlopen", side_effect=fake_yt_urlopen):
            pub = youtube_publish.publish_edition(
                root, book, prefs, "ed001", package=pkg,
                publish_cfg={"privacy": "private", "playlist_mode": "auto", "upload_captions": True},
            )
            self.assertEqual(pub["video_id"], "YT_VID_999")
            self.assertTrue(pub["thumbnail_ok"])
            self.assertTrue(pub["captions_ok"])
            self.assertEqual(pub["playlist"]["id"], "PL_BOOK_1")
            self.assertTrue(pub["playlist"]["created"])
            self.assertFalse(pub["skipped_duplicate"])
            self.assertEqual(youtube_publish.load_series_playlist(root)["id"], "PL_BOOK_1")

            # Verify duplicate-safe ledger skips re-upload automatically
            pub2 = youtube_publish.publish_edition(root, book, prefs, "ed001", package=pkg)
            self.assertTrue(pub2["skipped_duplicate"])
            self.assertEqual(pub2["video_id"], "YT_VID_999")

            # Verify 2nd chapter in the same book automatically reuses exact saved series playlist (ZERO new playlist created!)
            mp4_ch14 = exp / "002 - Chapter 14 Somatic Nervous System.mp4"
            mp4_ch14.write_bytes(b"MP4DATA" * 40000)
            pkg_ch14 = dict(pkg, mp4=str(mp4_ch14), title="Chapter 14 Somatic Nervous System", chapter_title="Chapter 14 Somatic Nervous System")
            pl_posts_before = sum(1 for m, u in calls if m == "POST" and "youtube/v3/playlists" in u)
            pub_ch14 = youtube_publish.publish_edition(
                root, book, prefs, "ed001", package=pkg_ch14,
                publish_cfg={"privacy": "private", "playlist_mode": "auto", "upload_captions": True},
            )
            pl_posts_after = sum(1 for m, u in calls if m == "POST" and "youtube/v3/playlists" in u)
            self.assertEqual(pl_posts_after, pl_posts_before)  # Must NOT create a second playlist!
            self.assertEqual(pub_ch14["playlist"]["id"], "PL_BOOK_1")
            self.assertFalse(pub_ch14["playlist"]["created"])

            # Verify cross-edition chapter dedup + multi-chapter batch loop!
            # Create a brand new edition "ed002" containing renumbered Chapter 13 (013 - ...) + new Chapter 1 (001 - ...)
            exp2 = storage.directory(root / "exports" / "ed002")
            mp4_ch1 = exp2 / "001 - Chapter 1 Introduction to the Human Body.mp4"
            mp4_ch1.write_bytes(b"MP4DATA" * 40000)
            (exp2 / "001 - Chapter 1 Introduction to the Human Body - QA-Report.json").write_text(
                json.dumps({"overall": "PASS", "passed_count": 9, "total_checks": 9, "checks": []}), encoding="utf8"
            )
            mp4_ch13_renum = exp2 / "013 - Chapter 13 Nervous System.mp4"
            mp4_ch13_renum.write_bytes(b"MP4DATA" * 40000)
            (exp2 / "013 - Chapter 13 Nervous System - QA-Report.json").write_text(
                json.dumps({"overall": "PASS", "passed_count": 9, "total_checks": 9, "checks": []}), encoding="utf8"
            )
            batch = youtube_publish.publish_edition(
                root, book, prefs, "ed002", package=None,
                publish_cfg={"privacy": "private", "playlist_mode": "auto", "upload_captions": False},
            )
            self.assertEqual(batch["total_chapters"], 2)
            self.assertEqual(batch["published_count"], 1)   # Only Chapter 1 uploaded!
            self.assertEqual(batch["skipped_count"], 1)     # Renumbered Chapter 13 automatically skipped!
            self.assertEqual(youtube_publish.extract_chapter_number("001 - Chapter 1 Introduction"), 1)
            self.assertEqual(
                youtube_publish.normalize_chapter_key("013 - Chapter 13 Nervous System"),
                youtube_publish.normalize_chapter_key("001 - Chapter 13 Nervous System"),
            )

            # Verify metadata update works without re-uploading MP4
            upd = youtube_publish.update_video_metadata("ya29.fake", "YT_VID_999", pkg, privacy="unlisted")
            self.assertEqual(upd["video_id"], "YT_VID_999")

    def test_animated_tutorial_skip_disable_scenes_and_spotlight(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        import tutorial_ui
        from setup_ui import SetupDialog
        from window import Studio

        app = QApplication.instance() or QApplication([])
        tutorial_ui.state_path().unlink(missing_ok=True)
        self.assertFalse(tutorial_ui.is_disabled())

        # 1. Exercise all 8 animated scenes across multiple animation phases
        win = Studio()
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        dlg = tutorial_ui.TutorialDialog(win)
        dlg.setAttribute(Qt.WA_DontShowOnScreen, True)
        dlg.show()
        self.assertEqual(len(dlg.step_btns), 8)
        for idx in range(8):
            dlg.go_step(idx)
            for phase in (0.3, 1.9, 3.6):
                dlg.stage.t = phase
                dlg.stage.grab()
        self.assertTrue(dlg.stage.toggle_pause())
        self.assertFalse(dlg.stage.toggle_pause())

        # 2. Permanent disable checkbox + Skip persists cleanly
        dlg.disable_chk.setChecked(True)
        self.assertTrue(tutorial_ui.is_disabled())
        dlg._skip_now()
        st = tutorial_ui.load_state()
        self.assertTrue(st["skipped"])
        self.assertTrue(st["disabled"])

        # 3. SetupDialog Tab 3 reflects & toggles tutorial startup preference
        sdlg = SetupDialog(win)
        self.assertFalse(sdlg.tutorial_startup_chk.isChecked())
        sdlg.tutorial_startup_chk.setChecked(True)
        self.assertFalse(tutorial_ui.is_disabled())
        sdlg.reject()

        # 4. Live SpotlightOverlay highlights real controls and clamps coach card inside window
        win.show()
        app.processEvents()
        overlay = tutorial_ui.SpotlightOverlay(win)
        overlay.show()
        app.processEvents()
        self.assertGreaterEqual(len(overlay.steps), 2)
        for idx in range(len(overlay.steps)):
            overlay.go(idx, animate=False)
            app.processEvents()
            self.assertGreaterEqual(overlay.card.x(), 0)
            self.assertGreaterEqual(overlay.card.y(), 0)
            self.assertLessEqual(overlay.card.x() + overlay.card.width(), win.width())
        overlay.finish_tour()
        win.close()

    def test_table_detection_stitching_exclusion_and_summary(self):
        import fitz
        import tables
        import director
        from reader import scan, read_book

        # Build a genuine 2-page PDF containing a bordered table spanning both pages (Table 1.1)
        pdf_path = Path(DATA) / "temp" / "multi_page_table.pdf"
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        doc = fitz.open()
        for p_idx, rows_data in enumerate([
            [("Nerve", "Number", "Primary Role"),
             ("Olfactory", "I", "Smell sensory"),
             ("Optic", "II", "Vision sensory"),
             ("Oculomotor", "III", "Eye movement")],
            [("Nerve", "Number", "Primary Role"),
             ("Accessory", "XI", "Neck motor"),
             ("Hypoglossal", "XII", "Tongue motor")],
        ], 1):
            page = doc.new_page(width=612, height=792)
            if p_idx == 1:
                page.insert_text((72, 62), "Chapter 1 Nervous Tables", fontsize=16)
                page.insert_text((72, 92), "This opening paragraph introduces cranial nerves clearly.", fontsize=11)
                top_y = 140
                page.insert_text((220, 126), "Cranial Nerve Overview", fontsize=11)
            else:
                top_y = 82
            col_xs = [72, 220, 320, 520]
            row_h = 26
            # Draw bordered grid lines
            for r_i in range(len(rows_data) + 1):
                y = top_y + r_i * row_h
                page.draw_line((col_xs[0], y), (col_xs[-1], y), color=(0, 0, 0), width=0.8)
            for cx in col_xs:
                page.draw_line((cx, top_y), (cx, top_y + len(rows_data) * row_h), color=(0, 0, 0), width=0.8)
            for r_i, r_vals in enumerate(rows_data):
                for c_i, val in enumerate(r_vals):
                    page.insert_text((col_xs[c_i] + 6, top_y + r_i * row_h + 17), val, fontsize=10)
            bot_y = top_y + len(rows_data) * row_h
            page.insert_text((72, bot_y + 14), "TABLE 1.1", fontsize=9)
            if p_idx == 2:
                page.insert_text((72, bot_y + 44), "After the table, spinal nerves continue the lesson.", fontsize=11)
        doc.save(str(pdf_path))
        doc.close()

        key = scan(pdf_path, silent)
        root = project(key)
        book = read_book(root)
        ch = book["chapters"][0]
        self.assertEqual(len(ch.get("tables", [])), 1)
        t0 = ch["tables"][0]
        self.assertEqual(t0["table_id"], "1.1")
        self.assertEqual(t0["pages"], [1, 2])
        self.assertEqual(len(t0["parts"]), 2)

        prefs = defaults(book)
        spoken_rows = [r for r in ch["rows"] if includes(r, prefs)]
        self.assertFalse(any(r["kind"] == "table" for r in spoken_rows))
        self.assertTrue(any(r["kind"] == "table_summary" and r.get("table_id") == "1.1" for r in spoken_rows))
        # Raw cells must not leak into Drive narration
        spoken_blob = " ".join(r["text"] for r in spoken_rows)
        self.assertIn("opening paragraph introduces cranial nerves", spoken_blob)
        self.assertIn("spinal nerves continue the lesson", spoken_blob)
        self.assertNotIn("Hypoglossal XII Tongue motor", spoken_blob)

        # Render 220 DPI table cards and verify both stitched PNGs exist & are crisp
        out_crops = Path(DATA) / "temp" / "table_crops_test"
        extracted = tables.extract_chapter_tables(pdf_path, 1, 2, out_crops)
        self.assertEqual(len(extracted), 1)
        self.assertEqual(len(extracted[0]["parts"]), 2)
        for part in extracted[0]["parts"]:
            self.assertTrue(Path(part["image"]).is_file())
            self.assertGreater(part["width"], 400)
            self.assertGreater(part["height"], 120)

        # Deterministic summary fallback persists cleanly without requiring GPU
        res = director.summarize_chapter_tables(str(pdf_path), book["title"], ch["title"], ch, root=root, use_llm=False)
        self.assertIn("table:1.1:1", res)
        self.assertTrue((root / "table_summaries.json").is_file())

    def test_3tier_page_synced_visual_director_and_refs(self):
        import video
        import thumbnail_lab

        # 1. Visual reference parser handles sub-figures, multi-figure lists, ranges, and tables
        self.assertEqual(video.parse_visual_refs("See Figure 1.10a and Figure 1.10b."), ["fig:1.10"])
        self.assertEqual(video.parse_visual_refs("Covers eleven systems (Figure 1.4 and Figure 1.5)."), ["fig:1.4", "fig:1.5"])
        self.assertEqual(video.parse_visual_refs("Imaging scans (Figures 1.18–1.19) and Table 13.3."),
                         ["fig:1.18", "fig:1.19", "table:13.3"])
        self.assertEqual(video.parse_visual_refs("CT scan (see Figure 1.19a) and MRI (see Figure 1.19b)."), ["fig:1.19"])

        # 2. Build realistic chapter with: unreferenced Fig 1.1 on p.1, multi-fig 1.4+1.5 on p.2,
        #    smoothed-speech sub-fig 1.10a on p.3, 2-part Table 13.3 walkthrough on p.4, and long prose gap!
        rows = [
            dict(id="1:0", page=1, kind="lesson", raw="Blood pressure is essential for life.", text="Blood pressure is essential for life."),
            dict(id="2:1", page=2, kind="lesson", raw="Eleven organ systems (Figure 1.4 and Figure 1.5).", text="Eleven organ systems (Figure 1.4 and Figure 1.5)."),
            dict(id="3:2", page=3, kind="lesson", raw="Negative feedback regulates temperature (Figure 1.10a).", text="Negative feedback regulates temperature (Figure 1.10a)."),
            dict(id="table:13.3:4", page=4, kind="table_summary", table_id="13.3", raw="Table 13.3 maps cranial nerves.", text="Table 13.3 maps cranial nerves."),
            dict(id="5:3", page=5, kind="lesson", raw="A long conceptual discussion continues.", text="A long conceptual discussion continues."),
        ]
        chapter = dict(title="Chapter 1 Test", rows=rows)
        rate = 1000
        # Notice cue 3 has smoothed speech text WITHOUT "(Figure 1.10a)" — video.py must STILL trigger fig:1.10 via row raw!
        queue = [
            ("c0", "Blood pressure is essential for life.", (1,), ("1:0",), "paragraph"),
            ("c1", "Eleven organ systems.", (2,), ("2:1",), "paragraph"),
            ("c2", "Negative feedback regulates temperature.", (3,), ("3:2",), "paragraph"),
            ("c3", "Table 13.3 maps cranial nerves.", (4,), ("table:13.3:4",), "table"),
            ("c4", "A long conceptual discussion continues.", (5,), ("5:3",), "paragraph"),
        ]
        record = dict(rate=rate, timeline=[
            dict(start=10_000, frames=35_000),
            dict(start=50_000, frames=40_000),
            dict(start=140_000, frames=40_000),
            dict(start=210_000, frames=50_000),
            dict(start=270_000, frames=420_000),
        ])
        visuals = {
            "fig:1.1": dict(id="1.1", kind="figure", label="Figure 1.1", title="Blood Pressure", caption="Blood pressure reading", page=1, image="dummy1.png"),
            "fig:1.4": dict(id="1.4", kind="figure", label="Figure 1.4", title="Organ Systems", caption="Organ systems", page=2, image="dummy4.png"),
            "fig:1.5": dict(id="1.5", kind="figure", label="Figure 1.5", title="Organ Systems cont.", caption="Organ systems", page=2, image="dummy5.png"),
            "fig:1.10": dict(id="1.10", kind="figure", label="Figure 1.10", title="Negative Feedback", caption="Negative feedback", page=3, image="dummy10.png"),
            "table:13.3#1": dict(id="13.3", group_key="table:13.3", kind="table", part_index=1, part_count=2, label="Table 13.3 · Part 1 of 2", title="Cranial Nerves", page=4, image="dummyt1.png"),
            "table:13.3#2": dict(id="13.3", group_key="table:13.3", kind="table", part_index=2, part_count=2, label="Table 13.3 · Part 2 of 2", title="Cranial Nerves", page=4, image="dummyt2.png"),
        }
        slides = video.build_slide_plan(chapter, record, queue, visuals, [], 700.0, [None] * 4, "Test Book", page_sync=True)
        shown = {s.get("visual_id") for s in slides if s.get("visual_id")}
        # 100% coverage: ALL 6 visual cards (including unreferenced Fig 1.1, second multi-fig 1.5, smoothed 1.10, and BOTH parts of Table 13.3!)
        self.assertEqual(shown, set(visuals.keys()))
        # Anti-freeze rule: no static section slide frozen longer than 160s during the 420s prose stretch!
        max_sec = max(s["duration"] for s in slides if s["kind"] == "section")
        self.assertLessEqual(max_sec, 160.0)

        # Thumbnail lab honors explicit figures_count (fixes "1 REAL DIAGRAMS" badge bug)
        out_dir = Path(DATA) / "temp" / "thumb_count_test"
        res = thumbnail_lab.generate_and_rank_thumbnails(
            out_dir=out_dir, stem="001 - Chapter 1", book_title="Anatomy 2e",
            chapter_title="Chapter 1 Introduction", theme="dark",
            artworks=[], figures={}, figures_count=19, use_vlm=False,
        )
        self.assertEqual(len(res["candidates"]), 4)
        self.assertTrue(Path(res["winner_image"]).is_file())

    def test_premium_listening_flow_and_13point_qa_guards(self):
        import director
        from pacing import PAUSES
        from policy import normalize

        # 1. PDF line-break de-hyphenation preserves compounds & repairs split words
        self.assertEqual(normalize("further sub-\ndivided into parts"), "further subdivided into parts")
        self.assertEqual(normalize("uses high-\nfrequency sound waves"), "uses high-frequency sound waves")

        # 2. Smooth parenthetical refs, bold glossary colons, callout title-casing, wrapped bullets & section breath
        rows = [
            dict(id="1:0", page=1, kind="lesson", box=[72, 100, 500, 120],
                 raw="Regions have terms to increase precision (see Figure 1.12).",
                 text="Regions have terms to increase precision (see Figure 1.12)."),
            dict(id="1:1", page=1, kind="lesson", box=[72, 125, 500, 145],
                 raw="As illustrated in Figure 1.12, the palms face forward.",
                 text="As illustrated in Figure 1.12, the palms face forward."),
            dict(id="1:2", page=1, kind="lesson", box=[84, 150, 500, 162],
                 raw="• Anterior (or ventral) Describes the front of the body.",
                 text="• Anterior (or ventral) Describes the front of the body."),
            dict(id="1:3", page=1, kind="lesson", box=[84, 690, 500, 702],
                 raw="• The frontal plane divides the body into anterior and posterior",
                 text="• The frontal plane divides the body into anterior and posterior"),
            dict(id="2:4", page=2, kind="lesson", box=[96, 62, 340, 74],
                 raw="(rear) portions cleanly.",
                 text="(rear) portions cleanly."),
            dict(id="2:5", page=2, kind="lesson", box=[72, 120, 220, 134],
                 raw="EVERYDAY CONNECTION",
                 text="EVERYDAY CONNECTION"),
            dict(id="2:6", page=2, kind="lesson", box=[72, 150, 400, 164],
                 raw="1.2 Structural Organization of the Human Body",
                 text="1.2 Structural Organization of the Human Body"),
        ]
        chapter = dict(title="Chapter 1", rows=rows)
        book = dict(pages=2, structured=True, chapters=[chapter])
        prefs = defaults(book)
        pieces = list(compile_chapter(chapter, rows, prefs, True))
        texts = [p.text for p in pieces]
        # Parenthetical "(see Figure 1.12)" smoothed out cleanly; integrated "As illustrated in Figure 1.12" kept!
        self.assertEqual(texts[0], "Regions have terms to increase precision.")
        self.assertEqual(texts[1], "As illustrated in Figure 1.12, the palms face forward.")
        # Bold glossary term got crisp colon pause!
        self.assertEqual(texts[2], "Anterior (or ventral): describes the front of the body.")
        # Cross-page bullet starting with "(rear)" merged smoothly into ONE piece!
        self.assertIn("anterior and posterior (rear) portions cleanly.", texts[3])
        # Callout normalized to warm title case, and preceding major section gets musical "section" breath!
        self.assertEqual(texts[4], "Everyday Connection")
        self.assertEqual(pieces[4].after, "section")
        self.assertGreaterEqual(PAUSES["Natural"]["section"], 1100)
        # Disabling smooth_refs restores parenthetical "(see Figure 1.12)"
        prefs_raw = dict(prefs, smooth_refs=False)
        pieces_raw = list(compile_chapter(chapter, rows, prefs_raw, True))
        self.assertIn("(see Figure 1.12)", pieces_raw[0].text)

        # 3. Expanded QA catches raw table leaks, frozen slides, and missed visuals
        dummy_mp4 = Path(DATA) / "temp" / "qa_dummy.mp4"
        dummy_mp4.write_bytes(b"\0" * 12000)
        dummy_png = Path(DATA) / "temp" / "qa_thumb.png"
        from PySide6.QtGui import QImage, QPainter, QColor
        from PySide6.QtWidgets import QApplication
        _ = QApplication.instance() or QApplication([])
        qi = QImage(320, 180, QImage.Format_RGB32)
        qi.fill(QColor("#102040"))
        qp = QPainter(qi)
        qp.fillRect(40, 40, 200, 90, QColor("#7cefe0"))
        qp.end()
        qi.save(str(dummy_png))
        qa = director.run_final_qa_audit(
            dummy_mp4, dummy_png, Path(DATA) / "temp" / "missing_yt.txt",
            slides=[dict(kind="section", duration=250.0, start=0.0)],
            figures={"fig:1.1": dict(kind="figure", image=str(dummy_png))},
            art_qa=[], marks=[], rate=48000, expected_duration=250.0,
            cfg=dict(sync_figures=True),
            queue=[("c0", "raw cell", (1,), ("t:0",), "paragraph")],
            chapter=dict(rows=[dict(id="t:0", kind="table")]),
        )
        by_name = {c["name"]: c["status"] for c in qa["checks"]}
        self.assertEqual(by_name["Textbook Visual Coverage"], "WARN")
        self.assertEqual(by_name["Visual Pacing Guard"], "WARN")
        self.assertEqual(by_name["Table Narration Guard"], "WARN")

    def test_queue_engine_stage_detection_auto_skip_and_midstage_resume(self):
        import queue_engine
        import youtube_publish

        root = project("a" * 64)
        book = dict(
            title="Anatomy Test", pages=40, structured=True,
            chapters=[
                dict(title="Front matter", rows=[dict(id="0:0", page=1, kind="extra", raw="Intro", text="Intro", words=1)]),
                dict(title="Chapter 1 Introduction", rows=[dict(id="1:1", page=5, kind="lesson", raw="Cell overview.", text="Cell overview.", words=2)]),
                dict(title="Chapter 2 Chemistry", rows=[dict(id="2:2", page=15, kind="lesson", raw="Atoms bond.", text="Atoms bond.", words=2)]),
                dict(title="Chapter 3 Cells", rows=[dict(id="3:3", page=25, kind="lesson", raw="Membranes regulate.", text="Membranes regulate.", words=2)]),
                dict(title="Chapter 4 Tissues", rows=[dict(id="4:4", page=35, kind="lesson", raw="Epithelial sheets.", text="Epithelial sheets.", words=2)]),
            ],
        )
        # Ch 1: published on YouTube
        write(youtube_publish.ledger_path(root), {
            "ed_ch1/001 - Chapter 1 Introduction": dict(
                edition="ed_ch1", chapter_title="Chapter 1 Introduction", chapter_number=1,
                chapter_key=youtube_publish.normalize_chapter_key("Chapter 1 Introduction"),
                video_id="VID_CH1", watch_url="https://youtu.be/VID_CH1", privacy="public",
            )
        })
        # Ch 2: single-chapter local export with MP3 + passing MP4
        ed2 = root / "exports" / "ed_ch2"
        ed2.mkdir(parents=True, exist_ok=True)
        (ed2 / "001 - Chapter 2 Chemistry.mp3").write_bytes(b"MP3" * 3000)
        (ed2 / "001 - Chapter 2 Chemistry.mp4").write_bytes(b"MP4" * 8000)
        write(ed2 / "001 - Chapter 2 Chemistry - QA-Report.json", dict(overall="PASS", passed_count=12, total_checks=12))
        write(ed2 / "index.json", [dict(chapter=2, title="Chapter 2 Chemistry", file="001 - Chapter 2 Chemistry.mp3")])

        # Ch 3: single-chapter local export with MP3 only (no MP4 yet)
        ed3 = root / "exports" / "ed_ch3"
        ed3.mkdir(parents=True, exist_ok=True)
        (ed3 / "001 - Chapter 3 Cells.mp3").write_bytes(b"MP3" * 3000)
        write(ed3 / "index.json", [dict(chapter=3, title="Chapter 3 Cells", file="001 - Chapter 3 Cells.mp3")])

        statuses = queue_engine.scan_chapter_status(root, book)
        self.assertEqual(statuses[1]["badge"], "✓ YT")
        self.assertEqual(statuses[2]["badge"], "✓ Video")
        self.assertEqual(statuses[3]["badge"], "✓ Audio")
        self.assertEqual(statuses[4]["badge"], "")

        # 1. Goal = youtube: skip Ch 1, resume Ch 2 at publish, resume Ch 3 at video, full-render Ch 4
        prefs_yt = dict(defaults(book), video=dict(enabled=True), youtube_publish=dict(auto_publish=True))
        plan_yt = queue_engine.build_chapter_queue(root, book, prefs_yt, yt_connected=True, skip_completed=True)
        self.assertEqual(plan_yt["goal"], "youtube")
        self.assertEqual([s["chapter_index"] for s in plan_yt["skipped"]], [1])
        self.assertEqual(
            [(it["chapter_index"], it["start_action"], it["resume_edition"]) for it in plan_yt["items"]],
            [(2, "youtube_publish", "ed_ch2"), (3, "youtube_video", "ed_ch3"), (4, "render", "")],
        )

        # 2. Goal = video: skip Ch 1 & Ch 2, resume Ch 3 at video, full-render Ch 4
        prefs_vid = dict(defaults(book), video=dict(enabled=True), youtube_publish=dict(auto_publish=False))
        plan_vid = queue_engine.build_chapter_queue(root, book, prefs_vid, yt_connected=False, skip_completed=True)
        self.assertEqual([s["chapter_index"] for s in plan_vid["skipped"]], [1, 2])
        self.assertEqual([(it["chapter_index"], it["start_action"]) for it in plan_vid["items"]],
                         [(3, "youtube_video"), (4, "render")])

        # 3. Goal = audio: skip Ch 1, Ch 2, Ch 3; only render Ch 4
        prefs_aud = dict(defaults(book), video=dict(enabled=False))
        plan_aud = queue_engine.build_chapter_queue(root, book, prefs_aud, yt_connected=False, skip_completed=True)
        self.assertEqual([s["chapter_index"] for s in plan_aud["skipped"]], [1, 2, 3])
        self.assertEqual([it["chapter_index"] for it in plan_aud["items"]], [4])

        # 4. skip_completed=False re-queues all 4 real chapters at 'render'
        plan_all = queue_engine.build_chapter_queue(root, book, prefs_yt, yt_connected=True, skip_completed=False)
        self.assertEqual([it["chapter_index"] for it in plan_all["items"]], [1, 2, 3, 4])
        self.assertTrue(all(it["start_action"] == "render" for it in plan_all["items"]))

        # 5. Quota error classifier
        self.assertTrue(queue_engine.is_youtube_quota_error("HTTP 403: quotaExceeded on videos.insert"))
        self.assertTrue(queue_engine.is_youtube_quota_error("The user has exceeded the number of videos they may upload."))
        self.assertFalse(queue_engine.is_youtube_quota_error("File not found on disk."))

    def test_studio_one_by_one_queue_dialog_and_quota_resilience(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        import queue_engine
        import youtube_auth
        from window import Studio, QueueDialog

        app = QApplication.instance() or QApplication([])
        book_key = "b" * 64
        root = project(book_key)
        book = dict(
            version=VERSION, title="Demo Queue Book", pages=20, structured=True, missing=[],
            metrics={}, boundaries=[],
            chapters=[
                dict(title="Chapter 1 Alpha", rows=[dict(id="1:0", page=1, kind="lesson", raw="Alpha content.", text="Alpha content.", words=2)]),
                dict(title="Chapter 2 Beta", rows=[dict(id="2:1", page=10, kind="lesson", raw="Beta content.", text="Beta content.", words=2)]),
            ],
        )
        write(root / f"book-v{VERSION}.json", book)
        win = Studio()
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        win.loaded(book_key)
        win.prefs["video"] = dict(enabled=True)
        win.prefs["youtube_publish"] = dict(auto_publish=True)

        # Verify QueueDialog builds live plan cleanly
        with patch.object(youtube_auth, "connected_channel", return_value={"title": "Demo Channel"}):
            dlg = QueueDialog(win)
            self.assertEqual(dlg.plan["goal"], "youtube")
            self.assertEqual(dlg.plan["to_run_count"], 2)
            dlg.reject()

            # Simulate full one-by-one queue where Ch 1 hits YouTube daily quota -> Ch 2 still renders MP4 locally!
            dispatched = []

            def fake_start(job):
                win.busy = job
                dispatched.append((job["action"], job.get("prefs", {}).get("chapters")))

            with patch.object(win, "start", side_effect=fake_start):
                plan = queue_engine.build_chapter_queue(root, book, win.prefs, yt_connected=True)
                win.start_chapter_queue(plan, keep_rendering_on_quota=True)
                # Step 1: Ch 1 render -> video -> publish (quota error!)
                self.assertEqual(dispatched[-1], ("render", [0]))
                win.completed(dict(path=str(root / "exports" / "ed001" / "book.m4b")), None)
                self.assertEqual(dispatched[-1], ("youtube_video", [0]))
                win.completed(dict(folder=str(root / "exports" / "ed001"), qa_overall="PASS"), None)
                self.assertEqual(dispatched[-1], ("youtube_publish", [0]))
                win.completed(None, "YouTube API error: uploadLimitExceeded daily limit reached")
                self.assertTrue(win._queue_quota_paused)
                # Step 2: Queue kept going to Ch 2 render -> video (and skipped Ch 2 YouTube publish cleanly!)
                self.assertEqual(dispatched[-1], ("render", [1]))
                win.completed(dict(path=str(root / "exports" / "ed002" / "book.m4b")), None)
                self.assertEqual(dispatched[-1], ("youtube_video", [1]))
                win.completed(dict(folder=str(root / "exports" / "ed002"), qa_overall="PASS"), None)
                self.assertIsNone(win._queue_current)
                self.assertIn("YouTube daily upload limit reached", win.status.text())
        win.close()

    def test_fast_encode_filtergraph_and_nvenc_probe(self):
        import video

        cfg_wave = video.defaults({"video": {"show_waveform": True, "live_captions": True, "fps": 24}})
        fake_ass = Path(DATA) / "temp" / "enc_test.ass"
        fake_ass.parent.mkdir(parents=True, exist_ok=True)
        fake_ass.write_text("[Script Info]\n", encoding="utf8")

        cmd_w, out_fps_w = video._build_encode_command(
            "ffmpeg", Path("slides.ffconcat"), Path("a.mp3"), fake_ass, Path("out.mp4"),
            cfg_wave, 1920, 1080, 60.0, use_nvenc=False,
        )
        self.assertEqual(out_fps_w, 12)
        self.assertIn("-tune", cmd_w)
        self.assertIn("stillimage", cmd_w)
        fc_w = cmd_w[cmd_w.index("-filter_complex") + 1]
        self.assertIn("fps=4,format=yuv420p,ass=", fc_w)
        self.assertIn("[2:a]showwaves=", fc_w)

        cfg_nowave = video.defaults({"video": {"show_waveform": False, "live_captions": True}})
        cmd_nw, out_fps_nw = video._build_encode_command(
            "ffmpeg", Path("slides.ffconcat"), Path("a.mp3"), fake_ass, Path("out.mp4"),
            cfg_nowave, 1920, 1080, 60.0, use_nvenc=True,
        )
        self.assertEqual(out_fps_nw, 4)
        self.assertIn("h264_nvenc", cmd_nw)
        # Missing binary never crashes detect_hw_encoder
        self.assertIsNone(video.detect_hw_encoder("nonexistent_ffmpeg_binary_xyz"))

    def test_compact_window_zero_clipped_buttons(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QPushButton
        from window import Studio

        app = QApplication.instance() or QApplication([])
        book_key = "c" * 64
        root = project(book_key)
        book = dict(
            version=VERSION, title="Compact Window Verification Book", pages=10, structured=True, missing=[],
            metrics={}, boundaries=[],
            chapters=[
                dict(title="Chapter 1 Very Long Title That Should Never Hide Status Badges",
                     rows=[dict(id="1:0", page=1, kind="lesson", raw="Body text.", text="Body text.", words=2)]),
            ],
        )
        write(root / f"book-v{VERSION}.json", book)
        win = Studio()
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        win.loaded(book_key)
        win.prefs["video"] = dict(enabled=True)
        win.prefs["youtube_publish"] = dict(auto_publish=True)
        win.update_video_ui()
        win.update_music_ui()
        win.resize(940, 660)
        win.show()
        app.processEvents()
        self.assertGreaterEqual(win.logo_label.width(), win.logo_label.sizeHint().width() - 2)
        for btn in win.findChildren(QPushButton):
            if btn.isVisible():
                sh = btn.sizeHint()
                self.assertGreaterEqual(btn.width(), sh.width() - 2, f"Clipped button width: {btn.text()!r}")
                self.assertGreaterEqual(btn.height(), sh.height() - 2, f"Clipped button height: {btn.text()!r}")
        win.close()

    def test_youtube_seo_titles_tags_and_retrofit(self):
        import io
        import json
        from unittest.mock import patch
        import storage
        import youtube_ai
        import youtube_publish

        # 1. Exact OpenStax Anatomy & Physiology SEO format across short, normal, and longest (Ch 20) chapters
        t3 = youtube_ai.build_seo_titles(
            "Anatomy and Physiology 2e",
            "Chapter 3 The Cellular Level of Organization",
            publisher="OpenStax",
            figures_count=36,
        )
        self.assertEqual(
            t3[0],
            "OpenStax Anatomy & Physiology Chapter 3 Audiobook | The Cellular Level of Organization",
        )
        self.assertLessEqual(len(t3[0]), 100)
        self.assertEqual(len(t3), 3)

        t20 = youtube_ai.build_seo_titles(
            "Anatomy and Physiology 2e",
            "Chapter 20 The Cardiovascular System: Blood Vessels and Circulation",
            publisher="OpenStax",
            figures_count=20,
        )
        self.assertLessEqual(len(t20[0]), 100)
        self.assertNotIn("…", t20[0])
        self.assertIn("OpenStax Anatomy & Physiology", t20[0])
        self.assertIn("20", t20[0])
        self.assertIn("Audiobook", t20[0])
        self.assertIn("Blood Vessels", t20[0])

        # 2. Generalizes cleanly to arbitrary books and non-numbered chapters
        t_gen = youtube_ai.build_seo_titles(
            "Principles of Economics, 3rd Edition",
            "Chapter 4: Supply and Demand",
        )
        self.assertEqual(t_gen[0], "Principles of Economics Chapter 4 Audiobook | Supply and Demand")

        t_unnum = youtube_ai.build_seo_titles("Meditations", "Preface")
        self.assertEqual(t_unnum[0], "Meditations Audiobook | Preface")

        # Track-prefixed legacy stems ('001 - Chapter 13 ...') strip the prefix cleanly
        t13 = youtube_ai.build_seo_titles(
            "Anatomy and Physiology 2e",
            "001 - Chapter 13 Anatomy of the Nervous System",
            publisher="OpenStax",
        )
        self.assertEqual(
            t13[0],
            "OpenStax Anatomy & Physiology Chapter 13 Audiobook | Anatomy of the Nervous System",
        )

        # 3. Clickbait AI titles are rejected while genuine SEO AI variants are accepted
        self.assertFalse(youtube_ai._is_seo_compliant_title(
            "Master Cell Membranes & Organelles in 1hr41m",
            "Anatomy and Physiology 2e",
            "Chapter 3 The Cellular Level of Organization",
            publisher="OpenStax",
        ))
        self.assertTrue(youtube_ai._is_seo_compliant_title(
            "OpenStax Anatomy & Physiology Ch. 3 Full Audiobook — Cell Membranes & Organelles",
            "Anatomy and Physiology 2e",
            "Chapter 3 The Cellular Level of Organization",
            publisher="OpenStax",
        ))

        # 4. Priority search tags appear FIRST and stay inside YouTube's 500-char ceiling
        tags = youtube_ai._sanitize_tags(
            ["phospholipid bilayer", "mitochondria", "organelles"],
            "Anatomy and Physiology 2e",
            "Chapter 3 The Cellular Level of Organization",
            publisher="OpenStax",
        )
        self.assertIn("OpenStax Anatomy Chapter 3 audiobook", tags[:4])
        self.assertIn("OpenStax Anatomy and Physiology Chapter 3 audiobook", tags[:6])
        self.assertLessEqual(sum(len(t) + (3 if " " in t else 1) for t in tags), 470)

        # 5. Refresh existing Publish-Package preserves thumbnails/footer & update_video_metadata skips thumb when requested
        base = storage.directory(DATA / "test-seo-retrofit")
        root = storage.directory(base / "book")
        exp = storage.directory(root / "exports" / "ed_seo")
        mp4 = exp / "001 - Chapter 3 The Cellular Level of Organization.mp4"
        mp4.write_bytes(b"MP4" * 100)
        thumb = exp / "001 - Chapter 3 The Cellular Level of Organization - Thumbnail.jpg"
        thumb.write_bytes(b"JPG" * 10)
        pkg_file = exp / "001 - Chapter 3 The Cellular Level of Organization - Publish-Package.json"
        pkg_file.write_text(json.dumps({
            "version": 1,
            "edition": "ed_seo",
            "book_title": "Anatomy and Physiology 2e",
            "chapter_title": "Chapter 3 The Cellular Level of Organization",
            "title": "Master Cell Membranes & Organelles in 1hr41m",
            "description": "Dive into cell membranes.\n\nChapters:\n0:00 Intro\n\nAccess for free at openstax.org",
            "tags": ["cell membrane", "organelles"],
            "category_id": "27",
            "language": "en",
            "selected_thumbnail": str(thumb),
        }), encoding="utf8")

        with patch("video.detect_license", return_value={"publisher": "OpenStax", "license_name": "CC BY-NC-SA 4.0"}):
            refreshed = youtube_ai.refresh_publish_package_seo(
                root, {"title": "Anatomy and Physiology 2e"}, {}, "ed_seo", mp4_path=mp4,
            )
        self.assertEqual(
            refreshed["title"],
            "OpenStax Anatomy & Physiology Chapter 3 Audiobook | The Cellular Level of Organization",
        )
        self.assertIn("Access for free at openstax.org", refreshed["description"])
        self.assertIn("OpenStax Anatomy & Physiology 2e", refreshed["description"])
        self.assertIn("OpenStax Anatomy Chapter 3 audiobook", refreshed["tags"])

        seen_urls = []
        class FakeResp(io.BytesIO):
            status = 200
            headers = {}
            def __init__(self, obj):
                super().__init__(json.dumps(obj).encode("utf8"))

        def fake_urlopen(req, timeout=60):
            seen_urls.append((req.get_method(), req.full_url))
            return FakeResp({"id": "VID_3"})

        # YouTube forbids '<' and '>' in descriptions (e.g. 'Urine volume <2L/day')
        clean_desc = youtube_ai.sanitize_description(
            "• Urine volume <2L/day and GFR >= 90 -> filtered cleanly <tag>."
        )
        self.assertNotIn("<", clean_desc)
        self.assertNotIn(">", clean_desc)
        self.assertIn("less than 2L/day", clean_desc)
        self.assertIn("≥ 90", clean_desc)
        self.assertIn("→", clean_desc)

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = youtube_publish.update_video_metadata(
                "ya29.fake", "VID_3", refreshed, update_thumbnail=False,
            )
        self.assertIsNone(res["thumbnail"])
        self.assertEqual(len(seen_urls), 1)
        self.assertIn("youtube/v3/videos", seen_urls[0][1])

    def test_narration_qa_gargle_guard_auto_retry_whisper_heal_and_gate(self):
        import json
        import wave
        import numpy as np
        import audio
        import director
        from narration import compile_chapter
        import narration_qa
        import storage

        base = storage.directory(DATA / "test-narration-qa")
        sr = 24000

        def write_wav(path, samples):
            pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            with wave.open(str(path), "wb") as w:
                w.setparams((1, 2, sr, 0, "NONE", "not compressed"))
                w.writeframes(pcm)

        def speech_like(sec, seed=1):
            rng = np.random.default_rng(seed)
            n = int(sr * sec)
            t = np.arange(n, dtype=np.float32) / sr
            # Modulated multi-harmonic envelope resembling syllabic speech (varies every 250ms, never static drone)
            carrier = np.zeros(n, dtype=np.float32)
            step = int(sr * 0.20)
            for i in range(0, n, step):
                f0 = float(rng.uniform(140.0, 320.0))
                sl = slice(i, min(n, i + step))
                tt = t[sl]
                sig = (0.18 * np.sin(2 * np.pi * f0 * tt)
                       + 0.12 * np.sin(2 * np.pi * f0 * 2.1 * tt)
                       + 0.06 * rng.standard_normal(len(tt)).astype(np.float32))
                env = 0.0 if (i // step) % 9 == 8 else float(rng.uniform(0.5, 1.0))
                carrier[sl] = sig * env
            return carrier

        # 1. Square/cubic unit normalization prevents 'm2' TTS triggers
        ch_u = dict(title="Chapter 5", rows=[
            dict(id="5:1", page=183, kind="lesson",
                 raw="Skin covers 1.5 to 2 m2, while a sample measures 1 cm3 or 5 cm2.",
                 text="Skin covers 1.5 to 2 m2, while a sample measures 1 cm3 or 5 cm2.", words=14),
        ])
        compiled = compile_chapter(ch_u, ch_u["rows"], dict(units=True, terms=False, edits={}), True)
        spoken_text = " ".join(p.text for p in compiled)
        self.assertIn("1.5 to 2 square meters", spoken_text)
        self.assertIn("1 cubic centimeter", spoken_text)
        self.assertIn("5 square centimeters", spoken_text)

        passage = (
            "The integumentary system refers to the skin and its accessory structures, "
            "and it is responsible for much more than outward appearance. "
            "In the adult human body, the skin covers an area of 1.5 to 2 square meters."
        )

        # 2. Layer 1 Acoustic Guard catches gargle runaways, truncations, dead stalls, drones, and clipping
        good_wav = base / "good.wav"
        write_wav(good_wav, speech_like(14.0, seed=7))
        qa_good = narration_qa.inspect_take_audio(good_wav, passage, voice="qwen:Mira")
        self.assertTrue(qa_good["ok"], qa_good)

        runaway_wav = base / "runaway.wav"
        write_wav(runaway_wav, speech_like(42.0, seed=9))
        qa_run = narration_qa.inspect_take_audio(runaway_wav, passage, voice="qwen:Mira")
        self.assertFalse(qa_run["ok"])
        self.assertTrue(any(i["code"] == "runaway_duration" for i in qa_run["issues"]))

        trunc_wav = base / "trunc.wav"
        write_wav(trunc_wav, speech_like(2.0, seed=10))
        qa_trunc = narration_qa.inspect_take_audio(trunc_wav, passage, voice="qwen:Mira")
        self.assertFalse(qa_trunc["ok"])
        self.assertTrue(any(i["code"] == "truncated_duration" for i in qa_trunc["issues"]))

        stall_wav = base / "stall.wav"
        write_wav(stall_wav, np.concatenate([speech_like(4.0, 11), np.zeros(int(sr * 3.0), dtype=np.float32), speech_like(6.0, 12)]))
        qa_stall = narration_qa.inspect_take_audio(stall_wav, passage, voice="qwen:Mira")
        self.assertFalse(qa_stall["ok"])
        self.assertTrue(any(i["code"] == "internal_silence" for i in qa_stall["issues"]))

        drone_wav = base / "drone.wav"
        tt = np.arange(int(sr * 12.0), dtype=np.float32) / sr
        write_wav(drone_wav, 0.25 * np.sin(2 * np.pi * 220.0 * tt))
        qa_drone = narration_qa.inspect_take_audio(drone_wav, passage, voice="qwen:Mira")
        self.assertFalse(qa_drone["ok"])
        self.assertTrue(any(i["code"] == "acoustic_collapse" for i in qa_drone["issues"]))

        clip_wav = base / "clip.wav"
        write_wav(clip_wav, np.clip(speech_like(12.0, 13) * 20.0, -1.0, 1.0))
        qa_clip = narration_qa.inspect_take_audio(clip_wav, passage, voice="qwen:Mira")
        self.assertFalse(qa_clip["ok"])
        self.assertTrue(any(i["code"] == "severe_clipping" for i in qa_clip["issues"]))

        # 3. Auto-retry self-heals via sentence split when attempts 0 and 1 glitch
        calls = []
        class FlakyEngine:
            def speak(self, text, target, seed):
                calls.append(text)
                if len(calls) == 1:
                    write_wav(target, speech_like(45.0, seed=1))  # runaway gargle
                elif len(calls) == 2:
                    write_wav(target, speech_like(1.8, seed=2))   # truncated
                else:
                    exp = narration_qa.expected_duration(text, voice="qwen:Mira")
                    write_wav(target, speech_like(exp, seed=len(calls) + 20))

        healed_wav = base / "healed.wav"
        stats, qa_res, _, retries, mode = audio._synthesize_verified_take(
            FlakyEngine(), passage, healed_wav, 12345, "qwen:Mira", 183, lambda: None,
        )
        self.assertEqual(mode, "split")
        self.assertEqual(retries, 2)
        self.assertTrue(qa_res["ok"], qa_res)
        self.assertTrue(healed_wav.is_file())
        self.assertEqual(len(calls), 4)  # 2 failed full attempts + 2 clean split halves

        # 4. Layer 2 Whisper evaluator catches post-speech gargling tail AND avoids false positives on 1-word headings
        gargle_arr = np.concatenate([speech_like(18.0, 31), speech_like(30.0, 32) * 0.45])
        w_gargle = narration_qa.evaluate_whisper_result(
            passage, 48.0, 0.0, 48.0, gargle_arr, sr,
            dict(text=passage, segments=[dict(start=0.0, end=18.0, avg_logprob=-0.20, compression_ratio=1.4)]),
            voice="qwen:Mira",
        )
        self.assertFalse(w_gargle["ok"])
        self.assertTrue(any(i["code"] == "gargle_tail" for i in w_gargle["issues"]))

        w_heading = narration_qa.evaluate_whisper_result(
            "Hair", 0.8, 0.0, 0.7, speech_like(0.8, 33), sr,
            dict(text="Hair.", segments=[dict(start=0.0, end=0.7, avg_logprob=-0.82, compression_ratio=0.7)]),
            voice="qwen:Mira",
        )
        self.assertTrue(w_heading["ok"])

        w_drop = narration_qa.evaluate_whisper_result(
            passage, 8.0, 0.0, 8.0, speech_like(8.0, 34), sr,
            dict(text="The integumentary system refers to the skin.",
                 segments=[dict(start=0.0, end=7.8, avg_logprob=-0.25, compression_ratio=1.2)]),
            voice="qwen:Mira",
        )
        self.assertFalse(w_drop["ok"])
        self.assertTrue(any(i["code"] == "dropped_words" for i in w_drop["issues"]))

        # Whisper 30s zero-padding phantom hallucinations past wav_dur are ignored (e.g. Ch 21 seg #198)
        w_pad_hal = narration_qa.evaluate_whisper_result(
            "Bind to the cell membrane of the pathogen that activates it, labeling it for phagocytosis (opsonization)",
            7.19, 0.0, 7.0, speech_like(7.19, 35), sr,
            dict(
                text="Bind to the cell membrane of the pathogen that activates it, labeling it for phagocytosis, and the way that we can do that is immunization and immunization.",
                segments=[
                    dict(start=0.0, end=6.0, avg_logprob=-0.24, compression_ratio=1.12,
                         text=" Bind to the cell membrane of the pathogen that activates it, labeling it for phagocytosis,"),
                    dict(start=6.0, end=11.0, avg_logprob=-1.52, compression_ratio=1.40,
                         text=" and the way that we can do that is to make sure"),
                    dict(start=11.0, end=15.0, avg_logprob=-1.52, compression_ratio=1.40,
                         text=" immunization and immunization."),
                ],
            ),
            voice="qwen:Mira",
        )
        self.assertTrue(w_pad_hal["ok"], w_pad_hal)

        # 5. Layer 3 Production QA hard FAIL gate blocks glitched narration from YouTube upload
        exp_dir = storage.directory(base / "exp_gate")
        narration_qa.write_narration_qa_report(exp_dir, dict(
            mode="whisper_gpu", overall="FAIL", total_takes=100, whisper_audited=100,
            acoustic_retried=0, whisper_healed=0, failed_count=1,
            remaining_issues=[dict(index=11, pages=[183], duration=71.9,
                                   issues=[dict(code="gargle_tail", detail="53.6s gargling tail")])],
        ))
        fake_yt = exp_dir / "ch - YouTube.txt"
        fake_yt.write_text("Chapters:\n0:00 Intro\n", encoding="utf8")
        qa_fail = director.run_final_qa_audit(
            exp_dir / "missing.mp4", exp_dir / "missing.png", fake_yt,
            [], {}, [], [], 48000, 60.0, {"auto_qa": True}, folder=exp_dir,
        )
        nar_chk = next(c for c in qa_fail["checks"] if c["name"] == "Spoken Narration QA")
        self.assertEqual(nar_chk["status"], "FAIL")
        self.assertEqual(qa_fail["overall"], "FAIL")

        narration_qa.write_narration_qa_report(exp_dir, dict(
            mode="whisper_gpu", overall="PASS", total_takes=100, whisper_audited=100,
            acoustic_retried=1, whisper_healed=1, failed_count=0, remaining_issues=[],
        ))
        qa_pass = director.run_final_qa_audit(
            exp_dir / "missing.mp4", exp_dir / "missing.png", fake_yt,
            [], {}, [], [], 48000, 60.0, {"auto_qa": True}, folder=exp_dir,
        )
        nar_chk_ok = next(c for c in qa_pass["checks"] if c["name"] == "Spoken Narration QA")
        self.assertEqual(nar_chk_ok["status"], "PASS")
        self.assertIn("2 auto-healed", nar_chk_ok["detail"])


def tearDownModule():
    # Only delete this run's generated fixture directory.
    if DATA.parent == ROOT / ".work" and DATA.name.startswith("test-"):
        shutil.rmtree(DATA)


if __name__ == "__main__":
    unittest.main()

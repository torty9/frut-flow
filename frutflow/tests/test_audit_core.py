"""Audit fixes in the core text / learning layer: vocab eviction, damaged
learning files, single-pass corrections, correction-edit collisions, tidy-text
casing and glue, hyphenated fillers, language normalisation, correction-example
recency and the Whisper-only repeated-word collapse.

Every file test runs against a temporary directory — never ~/.flowdictate.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402  imported after adding the repository root


class _TempLearningDir(unittest.TestCase):
    """Point every learning file at a fresh temp dir for one test."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        d = Path(self._tmp.name)
        self.dir = d
        p = mock.patch.multiple(
            flow, CONFIG_DIR=d, VOCAB_PATH=d / "vocab.json",
            CORRECTIONS_PATH=d / "corrections.json",
            CORRECTION_EXAMPLES_PATH=d / "correction_examples.json")
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(flow, "_CORRUPT_JSON_NOTED", set())
        q.start()
        self.addCleanup(q.stop)

    def write(self, name, obj):
        (self.dir / name).write_text(
            obj if isinstance(obj, str) else json.dumps(obj))

    def read(self, name):
        return json.loads((self.dir / name).read_text())


# 1 -------------------------------------------------------------------------
class VocabEvictionTests(_TempLearningDir):
    def _full_vocab(self, count=3, seen=None):
        vocab = {}
        for i in range(flow.VOCAB_CAP):
            w = f"word{chr(97 + i % 26)}{chr(97 + i // 26)}x"
            entry = {"count": count, "form": w}
            if seen is not None:
                entry["seen"] = seen
            vocab[w] = entry
        return vocab

    def test_new_word_survives_a_full_legacy_map(self):
        # The real-world case: 400 entries, every count >= 3, no "seen" field.
        self.write("vocab.json", self._full_vocab())
        flow.learn_vocab("Henrik")
        vocab = self.read("vocab.json")
        self.assertIn("henrik", vocab)
        self.assertEqual(len(vocab), flow.VOCAB_CAP)

    def test_new_word_builds_up_across_dictations(self):
        self.write("vocab.json", self._full_vocab())
        for _ in range(3):
            flow.learn_vocab("Henrik")
        self.assertEqual(self.read("vocab.json")["henrik"]["count"], 3)

    def test_legacy_entries_are_stamped_and_keep_their_counts(self):
        self.write("vocab.json", {"vercel": {"count": 7, "form": "Vercel"}})
        flow.learn_vocab("Henrik")
        vocab = self.read("vocab.json")
        self.assertEqual(vocab["vercel"]["count"], 7)
        self.assertEqual(vocab["vercel"]["form"], "Vercel")
        self.assertIn("seen", vocab["vercel"])

    def test_one_off_flood_cannot_wipe_established_recent_words(self):
        now = time.time()
        vocab = self._full_vocab(count=10, seen=now - 86400)
        # 300 one-off words, all seen just now: only the grace slots are
        # shielded; the rest lose to well-used words.
        for i in range(300):
            w = f"oneoff{i:03d}"
            vocab[w] = {"count": 1, "form": w, "seen": now}
        capped = flow._cap_vocab(vocab, now)
        established = sum(1 for k in capped if k.startswith("word"))
        self.assertEqual(len(capped), flow.VOCAB_CAP)
        self.assertGreaterEqual(established,
                                flow.VOCAB_CAP - flow._VOCAB_GRACE_SLOTS)

    def test_words_unused_for_months_yield_to_current_ones(self):
        now = time.time()
        old = now - 365 * 86400
        vocab = self._full_vocab(count=3, seen=old)
        vocab["henrik"] = {"count": 2, "form": "Henrik",
                           "seen": now - 30 * 86400}     # outside grace
        capped = flow._cap_vocab(vocab, now)
        self.assertIn("henrik", capped)

    def test_sanitize_keeps_seen_and_old_files_still_load(self):
        out = flow._sanitize_vocab({"a": {"count": 2, "form": "Henrik",
                                          "seen": 1_700_000_000},
                                    "b": {"count": 1, "form": "Vercel"}})
        self.assertEqual(out["henrik"]["seen"], 1_700_000_000)
        self.assertNotIn("seen", out["vercel"])


# 2 -------------------------------------------------------------------------
class DamagedLearningFileTests(_TempLearningDir):
    def test_corrupt_corrections_are_not_overwritten(self):
        self.write("corrections.json", '{"versal": "Vercel", ')   # truncated
        with redirect_stdout(io.StringIO()):
            with self.assertRaises(flow.PersonalizationFileError):
                flow.add_correction("Henrick", "Henrik", silent=True)
        self.assertEqual((self.dir / "corrections.json").read_text(),
                         '{"versal": "Vercel", ')
        self.assertTrue((self.dir / "corrections.json.corrupt.bak").exists())

    def test_corrupt_vocab_is_not_overwritten(self):
        self.write("vocab.json", "{not json")
        with redirect_stdout(io.StringIO()) as out:
            flow.learn_vocab("Henrik Henrik")
            flow.learn_vocab("Henrik")
        self.assertEqual((self.dir / "vocab.json").read_text(), "{not json")
        self.assertEqual(out.getvalue().count("damaged"), 1)   # logged once

    def test_wrong_json_type_counts_as_damaged(self):
        self.write("corrections.json", '["versal", "Vercel"]')
        with redirect_stdout(io.StringIO()):
            with self.assertRaises(flow.PersonalizationFileError):
                flow.update_correction("versal", "versal", "Vercel")

    def test_corrupt_examples_still_saves_the_correction(self):
        self.write("correction_examples.json", "{oops")
        with redirect_stdout(io.StringIO()):
            flow.add_correction("Henrick", "Henrik", silent=True)
        self.assertEqual(self.read("corrections.json"), {"Henrick": "Henrik"})
        self.assertEqual((self.dir / "correction_examples.json").read_text(),
                         "{oops")

    def test_missing_and_empty_files_are_a_fresh_start(self):
        flow.add_correction("Henrick", "Henrik", silent=True)
        self.assertEqual(self.read("corrections.json"), {"Henrick": "Henrik"})
        self.write("vocab.json", "")
        flow.learn_vocab("Henrik")
        self.assertIn("henrik", self.read("vocab.json"))


# 3 -------------------------------------------------------------------------
class SinglePassCorrectionTests(unittest.TestCase):
    def apply(self, rules, text):
        with mock.patch.object(flow, "load_corrections", return_value=rules):
            return flow.apply_corrections(text)

    def test_rules_do_not_chain(self):
        self.assertEqual(self.apply({"alpha": "beta", "beta": "gamma"},
                                    "alpha and beta"), "beta and gamma")

    def test_swapped_pair_does_not_collapse(self):
        self.assertEqual(self.apply({"Versal": "Vercel", "Vercel": "Versal"},
                                    "Versal and Vercel"), "Vercel and Versal")

    def test_longest_rule_wins(self):
        rules = {"new york": "New York", "new york city": "NYC"}
        self.assertEqual(self.apply(rules, "in new york city today"),
                         "in NYC today")
        self.assertEqual(self.apply(rules, "in new york today"),
                         "in New York today")

    def test_url_email_and_identifiers_are_protected(self):
        rules = {"versal": "Vercel"}
        self.assertEqual(self.apply(rules, "see https://versal.example/versal"),
                         "see https://versal.example/versal")
        self.assertEqual(self.apply(rules, "mail versal@example.com now"),
                         "mail versal@example.com now")
        self.assertEqual(self.apply(rules, "set user_versal and `versal`"),
                         "set user_versal and `versal`")
        self.assertEqual(self.apply(rules, "open versal.com, then versal"),
                         "open versal.com, then Vercel")

    def test_rule_covering_a_whole_literal_still_applies(self):
        self.assertEqual(self.apply({"node.js": "Node.js"}, "use node.js."),
                         "use Node.js.")

    def test_newest_case_variant_wins(self):
        self.assertEqual(self.apply({"versal": "Versal Inc", "Versal": "Vercel"},
                                    "versal"), "Vercel")


class ReverseTeachingTests(_TempLearningDir):
    def test_teaching_the_reverse_retires_the_old_rule(self):
        flow.add_correction("Vercel", "Versal", silent=True)
        flow.add_correction("Versal", "Vercel", silent=True)
        self.assertEqual(self.read("corrections.json"), {"Versal": "Vercel"})
        self.assertNotIn("Vercel", self.read("correction_examples.json"))


class FuzzyLiteralProtectionTests(unittest.TestCase):
    WORDS = frozenset("deploy to now see at".split())

    def setUp(self):
        if not flow.FUZZY_AVAILABLE:
            self.skipTest("rapidfuzz/jellyfish not installed")
        p = mock.patch.object(flow, "_english_words", return_value=self.WORDS)
        p.start()
        self.addCleanup(p.stop)

    def fix(self, text):
        return flow.fuzzy_correct_text(text, ["Vercel"], 0.74)

    def test_prose_name_is_still_repaired(self):
        self.assertEqual(self.fix("deploy to Versal now"), "deploy to Vercel now")

    def test_names_inside_literals_are_left_alone(self):
        for text in ("see https://Versal.example/Versal now",
                     "mail Versal@example.com now",
                     "see `Versal` now",
                     "see Versal.io now"):
            self.assertEqual(self.fix(text), text)


# 4 -------------------------------------------------------------------------
class UpdateCorrectionCollisionTests(_TempLearningDir):
    def setUp(self):
        super().setUp()
        flow.add_correction("Henrick", "Henrik", silent=True)
        flow.add_correction("Versal", "Vercel", silent=True)

    def test_collision_is_refused_and_nothing_changes(self):
        with self.assertRaises(flow.CorrectionConflictError) as cm:
            flow.update_correction("Versal", "henrick", "Henrik B.")
        self.assertEqual(cm.exception.other_heard, "Henrick")
        self.assertEqual(cm.exception.other_correct, "Henrik")
        self.assertEqual(self.read("corrections.json"),
                         {"Henrick": "Henrik", "Versal": "Vercel"})

    def test_replace_removes_the_other_row(self):
        self.assertTrue(flow.update_correction("Versal", "Henrick", "Henrik B.",
                                               replace=True))
        self.assertEqual(self.read("corrections.json"),
                         {"Henrick": "Henrik B."})
        self.assertEqual(set(self.read("correction_examples.json")),
                         {"Henrick"})

    def test_editing_a_row_in_place_is_not_a_collision(self):
        self.assertTrue(flow.update_correction("Versal", "Versal", "Vercel Inc"))
        self.assertTrue(flow.update_correction("Versal", "versal", "Vercel"))
        self.assertEqual(self.read("corrections.json"),
                         {"Henrick": "Henrik", "versal": "Vercel"})


# 5 & 6 -----------------------------------------------------------------------
class TidyTextTests(unittest.TestCase):
    def en(self, text):
        return flow.basic_cleanup(text, language="en")

    def test_mixed_case_first_word_keeps_its_casing(self):
        self.assertEqual(self.en("iPhone is great"), "iPhone is great")
        self.assertEqual(self.en("macOS updated"), "macOS updated")
        self.assertEqual(self.en("eBay sold it"), "eBay sold it")
        self.assertEqual(self.en("github.com is down"), "github.com is down")
        self.assertEqual(self.en("henrik@example.com wrote"),
                         "henrik@example.com wrote")

    def test_ordinary_first_word_is_still_capitalized(self):
        self.assertEqual(self.en("hello there"), "Hello there")
        self.assertEqual(self.en("e.g. this"), "E.g. this")

    def test_after_spoken_period_mixed_case_kept(self):
        self.assertEqual(self.en("is it done question mark iPhone next"),
                         "Is it done? iPhone next")

    def test_hash_and_dollar_are_not_glued_to_words(self):
        self.assertEqual(self.en("I write C# code"), "I write C# code")
        self.assertEqual(self.en("an F# build"), "An F# build")
        self.assertEqual(self.en("# of items"), "# Of items")   # no glue

    def test_hash_and_dollar_still_glue_to_numbers(self):
        self.assertEqual(self.en("it costs $ 20"), "It costs $20")
        self.assertEqual(self.en("ticket # 4"), "Ticket #4")

    def test_spoken_hashtag_still_glues(self):
        self.assertEqual(self.en("hashtag launch day"), "#Launch day")

    def test_dot_names_keep_their_space(self):
        self.assertEqual(self.en("Version .NET 8"), "Version .NET 8")
        self.assertEqual(self.en("edit the .env file"), "Edit the .env file")

    def test_space_before_closers_still_removed(self):
        self.assertEqual(self.en("hello , world ."), "Hello, world.")


# 7 -------------------------------------------------------------------------
class HyphenatedFillerTests(unittest.TestCase):
    def en(self, text):
        return flow.basic_cleanup(text, language="en")

    def test_uh_huh_never_leaves_a_fragment(self):
        out = self.en("Uh-huh, that works.")
        self.assertNotIn("-", out)
        self.assertNotIn("Huh", out)
        self.assertEqual(out, "That works.")

    def test_mm_hmm_is_removed_whole(self):
        self.assertEqual(self.en("Mm-hmm, sounds good."), "Sounds good.")

    def test_uh_uh_no_is_kept_intact(self):
        self.assertEqual(self.en("Uh-uh, not today."), "Uh-uh, not today.")

    def test_plain_fillers_still_removed(self):
        self.assertEqual(self.en("um, so uh we ship"), "So we ship")


# 8 -------------------------------------------------------------------------
class LanguageNormalizationTests(unittest.TestCase):
    def norm(self, v):
        with redirect_stdout(io.StringIO()):
            return flow._normalize_language(v)

    def test_locale_and_names_normalize(self):
        for raw, want in (("en-US", "en"), ("en_us", "en"), ("EN", "en"),
                          ("english", "en"), ("Spanish", "es"),
                          ("pt-BR", "pt"), ("Deutsch", "de"), ("auto", "auto"),
                          ("zh-Hans", "zh"), ("yue", "yue")):
            self.assertEqual(self.norm(raw), want, raw)

    def test_unknown_falls_back_to_english(self):
        self.assertEqual(self.norm("klingon"), "en")
        self.assertEqual(self.norm("xx-YY"), "en")

    def test_english_locale_keeps_the_english_models(self):
        cfg = dict(flow.DEFAULT_CONFIG, language="en-US",
                   parakeet_model="mlx-community/parakeet-tdt-0.6b-v2",
                   model="distil-large-v3")
        with redirect_stdout(io.StringIO()):
            self.assertTrue(flow._resolve_parakeet_model(cfg).endswith("-v2"))
            self.assertEqual(flow._resolve_whisper_model(cfg), "distil-large-v3")

    def test_config_load_normalizes(self):
        cfg = dict(flow.DEFAULT_CONFIG, language="English")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(flow._normalize_config(cfg)["language"], "en")


# 9 -------------------------------------------------------------------------
class CorrectionExampleRecencyTests(unittest.TestCase):
    def test_newer_teaching_ranks_higher(self):
        now = time.time()
        examples = {
            "old": {"correct": "Old", "context": "", "app": "", "count": 2,
                    "updated": now - 200 * 86400},
            "new": {"correct": "New", "context": "", "app": "", "count": 1,
                    "updated": now - 60},
        }
        with mock.patch.object(flow, "load_correction_examples",
                               return_value=examples):
            ranked = flow._relevant_correction_examples(None)
        self.assertEqual([r["heard"] for r in ranked], ["new", "old"])


# 10 ------------------------------------------------------------------------
class RepeatCollapseBackendTests(unittest.TestCase):
    TEXT = "that is very very very very good"

    def test_parakeet_keeps_emphatic_repeats(self):
        self.assertEqual(flow.strip_asr_hallucinations(self.TEXT, "parakeet"),
                         self.TEXT)

    def test_whisper_loop_still_collapses(self):
        self.assertEqual(flow.strip_asr_hallucinations(self.TEXT, "local"),
                         "that is very good")

    def test_default_follows_the_started_engine(self):
        with mock.patch.object(flow, "_ACTIVE_ASR_BACKEND", "parakeet"):
            self.assertEqual(flow.strip_asr_hallucinations(self.TEXT), self.TEXT)
        with mock.patch.object(flow, "_ACTIVE_ASR_BACKEND", "local"):
            self.assertEqual(flow.strip_asr_hallucinations(self.TEXT),
                             "that is very good")


if __name__ == "__main__":
    unittest.main()

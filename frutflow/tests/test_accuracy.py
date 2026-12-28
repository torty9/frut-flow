"""What cleanup must not do to words that were right (accuracy audit, 2026-12-27)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import flow  # noqa: E402


def merge(src, out):
    return flow._light_merge(src, out)


class Vocabulary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, file in (("VOCAB_PATH", "vocab.json"), ("CORRECTIONS_PATH", "corrections.json"),
                           ("CORRECTION_EXAMPLES_PATH", "examples.json")):
            p = mock.patch.object(flow, name, Path(tmp.name) / file)
            p.start()
            self.addCleanup(p.stop)


class OrdinaryWordsAreNotNamesTests(Vocabulary):                       # NAMES-1
    NAMES = ["Gmail", "Download", "Podcast", "Google", "Marcus", "Supabase", "Vercel"]

    def fix(self, text):
        return flow.fuzzy_correct_text(text, self.NAMES)

    def test_ordinary_words_stay(self):
        for text in ("Can you email me the file I downloaded?", "Email me when it is done.",
                     "Both podcasts went well.", "I googled it.", "She uses two downloads.",
                     "Open the Mail app."):
            with self.subTest(text=text):
                self.assertEqual(self.fix(text), text)

    def test_misheard_names_are_still_repaired(self):
        for heard, name in (("Marcuss", "Marcus"), ("Supabass", "Supabase"),
                            ("superbase", "Supabase"), ("Versal", "Vercel")):
            with self.subTest(heard=heard):
                self.assertEqual(self.fix(f"we asked {heard} about it"),
                                 f"we asked {name} about it")

    def test_it_does_not_matter_which_list_is_loaded_first(self):
        with mock.patch.object(flow, "_ENGLISH_WORDS", None), \
                mock.patch.object(flow, "_ENGLISH_PROPER_NOUNS", None):
            flow._english_proper_nouns()
            self.assertTrue(flow._is_ordinary_english("email"))
            self.assertTrue(flow._is_ordinary_english("downloaded"))

    def test_a_capital_at_a_sentence_start_makes_no_name(self):
        for text in ("Looks good to me.", "It looks fine.", "Looks great.", "I met Brooks today.",
                     "Then Brooks left."):
            flow.learn_vocab(text)
        terms = flow.distinctive_terms()
        self.assertNotIn("Looks", terms)
        self.assertIn("Brooks", terms)

    def test_an_old_vocabulary_heals(self):
        flow.VOCAB_PATH.write_text(json.dumps({"looks": {"count": 50, "form": "Looks", "seen": 1}}))
        self.assertIn("Looks", flow.distinctive_terms())
        flow.learn_vocab("The page looks better now.")
        self.assertNotIn("Looks", flow.distinctive_terms())


class NamesWithACapitalInsideTests(unittest.TestCase):                 # NAMES-2
    NAMES = ["PowerPoint", "LinkedIn", "Kubernetes", "Images", "iPad"]

    def test_they_are_repaired(self):
        for heard, name in (("PowerPoynt", "PowerPoint"), ("LinkedInn", "LinkedIn"),
                            ("CuberNeets", "Kubernetes")):
            with self.subTest(heard=heard):
                self.assertEqual(flow.fuzzy_correct_text(f"open {heard} now", self.NAMES),
                                 f"open {name} now")

    def test_right_names_code_and_paths_stay(self):
        for text in ("send an iMessage now", "my old iPod still works", "open YouTube now",
                     "call `PowerPoynt` here", "look in src/PowerPoynt first"):
            with self.subTest(text=text):
                self.assertEqual(flow.fuzzy_correct_text(text, self.NAMES), text)


class FullKeepsWhatYouSaidTests(unittest.TestCase):                    # FULL-1
    def test_lost_or_swapped_content_is_refused(self):
        for src, out in (
                ("We are happy to see you on Monday. Lunch is on us.",
                 "We are happy to see you on Monday. Dinner is on us."),
                ("The program stopped after the second file was opened by the other user at noon.",
                 "The program stopped at noon."),
                ("Hold down the key for a second and let go.", "Hold it down for a second and let go."),
                ("The median went from 900 to 640 after the change.",
                 "The median went from 900 to 640 ms after the change.")):
            with self.subTest(src=src):
                self.assertFalse(flow._repair_output_ok(src, out))

    def test_repairs_and_smoothing_still_pass(self):
        for src, out, known in (
                ("store it in the super base table", "store it in the Supabase table", ["Supabase"]),
                ("we past the deadline by two days", "we passed the deadline by two days", ()),
                ("So I was thinking that we could maybe go to the store later.",
                 "So I was thinking that we could go to the store later.", ()),
                ("Meet me at five tomorrow", "Meet me at 5 tomorrow", ()),
                ("The report that he wrote is on the desk", "The report he wrote is on the desk", ())):
            with self.subTest(src=src):
                self.assertTrue(flow._repair_output_ok(src, out, known))


class LeftoversOfARefusedRewriteTests(unittest.TestCase):              # MERGE-1
    def test_a_sentence_keeps_its_capital(self):
        src = "It should try at most 4 times. Wait 2 seconds between attempts and never retry a payment."
        out = ("It should try at most 4 times with a 2-second wait between attempts, "
               "never retrying a payment.")
        self.assertEqual(merge(src, out), src)

    def test_an_article_follows_your_next_word(self):
        src = "It demands an ongoing effort from everybody in the team."
        self.assertEqual(merge(src, "It demands a continuous effort from everybody in the team."), src)

    def test_a_slip_is_still_repaired(self):
        self.assertEqual(merge("He want to come and the results was good.",
                               "He wants to come and the results were good."),
                         "He wants to come and the results were good.")
        self.assertEqual(merge("He is make a list.", "He is making a list."), "He is making a list.")


if __name__ == "__main__":
    unittest.main()

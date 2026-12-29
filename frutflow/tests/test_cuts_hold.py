"""A long dictation is cut behind finished sentences, and what comes next has to begin with the words
that were heard there before. It holds, too, when the next pass writes them in another way ("week
one", "Week 1"), but not when a word is missing or another."""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402


def heard(*words) -> flow.Transcript:
    """[(word, second)] as a transcript."""
    out = flow.Transcript(" ".join(w for w, _at in words))
    out.words = tuple(words)
    return out


class CutsHoldTests(unittest.TestCase):
    def kept(self, *behind):
        return flow._Kept(16000, "Before.", (), behind, flow._Kept())

    def fits(self, cases, wanted: bool):
        for behind, text in cases:
            self.assertIs(self.kept(*behind).fits(text), wanted, (behind, text))

    def test_the_same_words_written_otherwise(self):
        self.fits(((("week", "one"), "Week 1, day 1. Complete the paperwork."),
                   (("week", "2"), "Week two, day six."),
                   (("two", "speed"), "2. Speed of iteration beats quality."),
                   (("at", "4"), "At four PM we stopped."),
                   (("25", "people"), "Twenty five people came."),
                   (("twenty", "five"), "25 people came."),
                   (("i", "also"), "Uh I also grabbed detergent."),
                   (("no", "no", "we"), "No, um, no, we don't."),
                   (("uh", "i", "am"), "I am late.")), True)

    def test_a_word_that_is_missing_or_another(self):
        self.fits(((("and", "i"), "I just left."), (("no", "no", "we"), "No, we don't."),
                   (("week", "one"), "Week 2, day 6."), (("dm", "me"), "Dmme downposted here."),
                   (("twenty", "five"), "Twenty people came."), (("twenty", "people"), "25 people came."),
                   (("fifth", "we"), "First, we made two hires."),
                   (("one", "one", "two"), "One, two."), (("i", "also"), "Um."), (("i", "also"), "")), False)

    def test_a_breath_taken_for_a_letter(self):
        # "R roast them for twenty minutes" in one pass, "Roast them ..." in the next.
        self.fits(((("r", "roast"), "Roast them for 20 minutes."), (("c", "could"), "Could we talk?"),
                   (("r", "roast"), "R roast them for 20 minutes.")), True)
        self.fits(((("r", "roast"), "Toast them."), (("b", "is"), "Is cheaper."), (("i", "invited"), "Invited her."),
                   (("a", "and"), "And B are done."),
                   (("roast", "them"), "R roast them."), (("we", "went"), "Went home."),
                   (("b", "b", "because"), "Because of that.")), False)

    def test_a_hole_settles_nothing(self):
        text = heard(("Week", 0.0), ("1,", 0.4))
        text.hole = True
        self.assertFalse(self.kept("week", "one").fits(text))
        self.assertTrue(flow._Kept().fits(text))             # nothing was cut yet

    def test_an_um_is_no_word_to_go_by(self):
        words = [("We", 0.0), ("went", 1.0), ("all", 2.0), ("the", 3.0), ("way", 4.0), ("home.", 5.0),
                 ("Um", 6.5), ("and", 7.0), ("then", 7.4), ("we", 7.8), ("slept", 8.2), ("well.", 8.6)]
        pauses = types.SimpleNamespace(gap=lambda _a, _b: 6 * 16000)
        self.assertEqual(flow._Kept().further(heard(*words), 10 * 16000, pauses).behind, ("and", "then"))
        words[7:] = [("um", 7.0), ("um.", 8.0)]              # nothing behind it yet
        self.assertEqual(flow._Kept().further(heard(*words), 10 * 16000, pauses).behind, ())


if __name__ == "__main__":
    unittest.main()

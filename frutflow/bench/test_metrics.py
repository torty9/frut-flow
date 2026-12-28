import unittest

import metrics as m


class Normaliser(unittest.TestCase):
    def same(self, a, b):
        self.assertEqual(m.words(a), m.words(b), (a, b))

    def test_equivalences(self):
        for a, b in [
            ("3 pm", "three PM"), ("3 p.m.", "three pm."), ("3:00 PM", "three p.m."),
            ("It's 3:45.", "it’s three forty five"), ("at 3:05", "at three oh five"),
            ("$42.50", "forty-two dollars and fifty cents"),
            ("$1,280", "one thousand two hundred and eighty dollars"),
            ("$25,000", "twenty five thousand dollars"), ("8,000", "eight thousand"),
            ("$5 million", "five million dollars"),
            ("March 14th", "March fourteenth"), ("April 2", "April second"),
            ("October 21st", "october twenty-first"), ("214 tickets",
             "two hundred and fourteen tickets"), ("a hundred", "100"),
            ("3.45 p.m.", "3:45 PM"), ("900ms", "900 milliseconds"),
            ("50%", "fifty percent"), ("2.5", "two point five"), ("OK.", "okay"),
            ("$2.5 million", "two point five million dollars"),
        ]:
            self.same(a, b)

    def test_differences_stay_different(self):
        for a, b in [("their car", "there car"), ("don't", "do not"),
                     ("früt Flow", "fruit flow"), ("two, not ten", "to not ten"),
                     ("seven fifteen", "seventy"), ("it's", "its"),
                     ("four five", "nine"), ("$42", "42")]:
            self.assertNotEqual(m.words(a), m.words(b), (a, b))

    def test_separate_numbers_are_not_summed(self):
        self.assertEqual(m.words("seven fifteen"), ["7", "15"])
        self.assertEqual(m.words("twenty twenty six"), ["20", "26"])
        self.assertEqual(m.words("one two three"), ["1", "2", "3"])
        self.assertEqual(m.words("bread and two eggs"), ["bread", "and", "2", "eggs"])


class Scores(unittest.TestCase):
    def test_score(self):
        s = m.score("the cat sat down", "a cat sat sat")
        self.assertEqual((s["errors"], s["n"], s["correct"]),
                         (2, 4, [False, True, True, False]))
        self.assertEqual(m.score("hi there", "um hi there")["insertions"], 1)
        self.assertEqual(m.score("", "x")["errors"], 1)

    def test_punct_caps(self):
        r = m.punct_caps("Ask Claude. Is it done?", "ask Claude, is it done.")
        self.assertEqual((r["cap"], r["end"]), (2, 2))

    def test_names_exact(self):
        self.assertEqual(m.name_hits(["GitHub", "früt Flow"], "Github and früt Flow."), 1)

    def test_percentile(self):
        self.assertEqual(m.percentile([1, 2, 3, 4, 5], .5), 3)
        self.assertAlmostEqual(m.percentile([0, 10], .95), 9.5)


if __name__ == "__main__":
    unittest.main()

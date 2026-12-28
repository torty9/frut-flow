"""What the text rules of 2026-12-27 must not break again: everyday dictations, as the speech
model writes them (skeptic's list; each worked before those rules and stopped with them)."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "fuzzy_correct": False, "learn_vocab": False}


def typed(text, language="en"):
    with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
        return str(flow.clean(text, {**BASIC, "language": language}, {}, undo=True))


class EverydayWords(unittest.TestCase):
    def becomes(self, *cases, language="en"):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said, language), want)

    def test_times(self):                                                  # TIME-1b
        self.becomes(*((s, s.replace(".", ":", 1)) for s in (
            "The Zoom call is at 4.30.", "Can we bump the meeting to 3.30?", "The interest meeting is at 6.30.",
            "I've been working on this since 6.30.", "We are releasing the update at 5.30.",
            "The exam is at 8.50.", "Submit it by 11.59.")),
            *((s, s) for s in ("The loan is at 6.25 right now.", "We updated Node from 18.10 to 20.15.",
                               "It works since 5.14.", "Scale it by 1.15.")))

    def test_lists(self):                                                  # COMMA-1b, LIST-1b
        self.becomes(
            ("Things to do: fix the header, update the footer, and make sure the links work.",
             "Things to do:\n- Fix the header\n- Update the footer\n- Make sure the links work"),
            ("Shopping list: milk, eggs, and a can of beans.", "Shopping list:\n- Milk\n- Eggs\n- A can of beans"),
            ("Here are the open months: March, April, and May.", "Here are the open months:\n- March\n- April\n- May"),
            ("Steps to reproduce. 1 Turn it on 2 Wait a minute 3 Try again.",
             "Steps to reproduce:\n1. Turn it on\n2. Wait a minute\n3. Try again"))

    def test_said_twice(self):                                             # REPEAT-1b
        self.becomes(("Make the make the logo bigger.", "Make the logo bigger."),
                     ("Go to the go to the settings page.", "Go to the settings page."),
                     ("We went door to door to sell it.", "We went door to door to sell it."))

    def test_spoken_signs(self):                                           # SPOKEN-1b
        self.becomes(("Is the logo too big question mark?", "Is the logo too big?"),
                     ("This is huge exclamation point.", "This is huge!"),
                     ("Life is good hashtag blessed.", "Life is good #blessed."),
                     ("Call it path underscore to underscore file.", "Call it path_to_file."),
                     ("She said that quote the deal is off end quote.", "She said that \"the deal is off\"."),
                     ("There is a big question mark over the deal.", "There is a big question mark over the deal."))

    def test_taken_back_twice(self):                                       # UNDO-1b
        self.becomes(("Delete that. Delete that.", ""), ("Never mind. Delete that.", ""), ("Never mind, delete that.", ""),
                     ("No. Delete that.", "No. Delete that."))

    def test_english_notes_with_automatic(self):                           # LANG-1b
        self.becomes(("Um, send an e-mail tomorrow.", "Send an e-mail tomorrow."),
                     ("Um, 10 a.m. EST, tomorrow.", "10 a.m. EST, tomorrow."), language="auto")

    def test_three_slips_in_one_sentence(self):                            # MERGE-1b
        said = "He want to come but he don't have a car and his brother are busy."
        want = "He wants to come but he doesn't have a car and his brother is busy."
        self.assertEqual(flow._light_merge(said, want), want)

    @unittest.skipUnless(flow.FUZZY_AVAILABLE, "needs jellyfish and rapidfuzz")
    def test_other_names(self):                                            # NAMES-1b, NAMES-2b
        for s, terms in (("we met Marks today", ["Mark", "March"]), ("we use PostgreSQL here", ["Postgres"]),
                         ("we use OpenSSL here", ["OpenSea"])):
            with self.subTest(said=s):
                self.assertEqual(flow.fuzzy_correct_text(s, terms), s)


if __name__ == "__main__":
    unittest.main()

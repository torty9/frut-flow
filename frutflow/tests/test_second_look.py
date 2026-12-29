"""The model as a judge: whole sentences decide between words that sound the same."""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class _Judge:
    """Stands in for _LocalRepairer.weigh: likes the phrases it is given."""

    def __init__(self, **likes):
        self.likes, self.asked = {k.replace("_", " "): v for k, v in likes.items()}, []

    def _worth(self, text):
        return sum(v for k, v in self.likes.items()
                   if re.search(rf"\b{re.escape(k)}\b", text, re.IGNORECASE))

    def __call__(self, sentences):
        self.asked.append(sentences)
        return [[self._worth(t[:a] + other + t[b:]) - self._worth(t) for a, b, other in places]
                for t, places in sentences]


class SecondLookTests(unittest.TestCase):
    def _look(self, text, said=None, **likes):
        self.judge = _Judge(**likes)
        return flow._second_look(said or text, text, self.judge)

    def test_the_word_the_sentence_needs_is_written(self):
        self.assertEqual(self._look("Quick update on the new higher orientation.",
                                    hire_orientation=5), "Quick update on the new hire orientation.")
        self.assertEqual(self._look("Can someone review my dock today? It ads a table.",
                                    my_doc=5, it_adds=7),
                         "Can someone review my doc today? It adds a table.")

    def test_a_small_gain_is_not_enough(self):
        text = "The contractor rolls start in May."
        self.assertEqual(self._look(text, roles_start=3), text)
        self.assertEqual(self._look(text, roles_start=4), "The contractor roles start in May.")

    def test_a_rarer_word_was_heard_for_sure(self):
        text = "Where is the brake on this one?"
        self.assertEqual(self._look(text, break_on=6), text)
        self.assertEqual(self._look("Please give me a brake now.", break_now=9), "Please give me a break now.")

    def test_marks_and_capitals_stay(self):
        self.assertEqual(self._look('Latter first, then the "rolls", please.', ladder_first=9, roles=9),
                         'Ladder first, then the "roles", please.')

    def test_names_and_other_words_are_not_even_asked_about(self):
        for text in ("Ask Pierre about the meeting tomorrow.", "The PAIR room is full now.",
                     "We met Will Pole at the station.", "Nothing here sounds like anything."):
            self.assertEqual(self._look(text), text)
            self.assertEqual(self.judge.asked, [], text)

    def test_a_fragment_says_too_little(self):
        self.assertEqual(self._look("Peace.", piece=99), "Peace.")
        self.assertEqual(self._look("Real peace.", piece=99), "Real peace.")

    def test_another_ending_needs_overwhelming_reasons(self):
        # "A looser one" became "a loose one", "How to make taco" "tacos": you did say that.
        said = "Let's share it, it's a looser one."
        self.assertEqual(self._look("Let's share it, it's a loose one.", said, a_loose_one=8), said)
        said = "How to make taco?"
        self.assertEqual(self._look("How to make tacos?", said, tacos=9), said)
        said = "My team has completely the first part."
        better = "My team has completed the first part."
        self.assertEqual(self._look(better, said, has_completed=16), better)

    def test_a_plain_slip_needs_no_reasons(self):
        for said, typed in (("He want a refund today.", "He wants a refund today."),
                            ("She ask me about it.", "She asked me about it."),
                            ("I have three meeting tomorrow.", "I have three meetings tomorrow."),
                            ("We needs more time.", "We need more time."),
                            ("I was suppose to call.", "I was supposed to call.")):
            self.assertEqual(self._look(typed, said, **{typed[:-1].replace(" ", "_"): 3}), typed)
            self.assertEqual(self._look(typed, said, **{said[:-1].replace(" ", "_"): 3}), said)
        # Not one: "I saw him leave", "a lot of award", "they almost die".
        for said, typed in (("I saw him leave.", "I saw him leaves."), ("A lot of award.", "A lot of awards."),
                            ("They almost die.", "They almost died."), ("I talk to him.", "I talked to him.")):
            self.assertEqual(self._look(typed, said, **{typed[:-1].replace(" ", "_"): 9}), said)

    def test_nobody_hears_the_d_in_used_to(self):
        self.assertEqual(self._look("We use to live next door.", used_to_live=3), "We used to live next door.")
        self.assertEqual(self._look("It rained. I use to play.", used_to_play=3), "It rained. I used to play.")
        self.assertEqual(self._look("She's use to the noise.", used_to_the=3), "She's used to the noise.")
        text = "It's the knife we use to cut it."
        self.assertEqual(self._look(text, used_to_cut=5), text)
        self._look("We use the new one.")
        self.assertEqual(self.judge.asked, [])

    def test_two_words_that_only_begin_alike_are_no_endings(self):
        said, better = "2. Weight the bags first", "2. Weigh the bags first"
        self.assertEqual(self._look(better, said, weigh_the=3), better)
        said, better = "Take a deep breathe now.", "Take a deep breath now."
        self.assertEqual(self._look(better, said, deep_breath=3), better)
        said, worse = "The older one is fine.", "The old one is fine."
        self.assertEqual(self._look(worse, said, old_one=8), said)

    def test_agreement_of_the_small_words_is_put_right_but_not_against_the_sentence(self):
        said, better = "The results was late again.", "The results were late again."
        self.assertEqual(self._look(better, said, results_were=7), better)
        self.assertEqual(self._look(better, said, results_were=5), said)
        said = "In whose diagram is each particle shown?"
        self.assertEqual(self._look("In whose diagram are each particle shown?", said,
                                    diagram_is=4), said)

    def test_a_sound_alike_the_model_came_up_with_needs_less(self):
        said, better = "Put the coats over their.", "Put the coats over there."
        self.assertEqual(self._look(better, said, over_there=3), better)
        self.assertEqual(self._look(better, said, over_there=1), said)

    def test_a_word_taken_back_keeps_the_capital_of_its_place(self):
        self.assertEqual(self._look("Tacos are easy to make.", "taco are easy to make."),
                         "Taco are easy to make.")

    def test_a_sentence_about_the_words_themselves_stays(self):
        for text in ("Replace higher with hire in the title.", "I typed cache, not cash.",
                     "The mail arrives before the male nurse does."):
            self.assertEqual(self._look(text, hire_with=9, cash_not=9, male_arrives=9, mail_nurse=9), text)

    def test_git_only_in_front_of_its_own_words(self):
        self.assertEqual(self._look("How do I undo my last get commit?", git_commit=9),
                         "How do I undo my last git commit?")
        text = "Did you get the commit I made?"
        self.assertEqual(self._look(text, git=9), text)
        self.assertEqual(self.judge.asked, [])

    def test_what_one_change_makes_plain_is_seen_in_a_second_round(self):
        class Chain(_Judge):
            def _worth(self, text):
                return 5 * ("git status" in text) + 5 * ("git status and then git push" in text)
        judge = Chain()
        text = "Run get status and then get push."
        self.assertEqual(flow._second_look(text, text, judge), "Run git status and then git push.")
        self.assertEqual(len(judge.asked), 2)

    def test_should_of(self):
        self.assertEqual(self._look("We should of asked first.", should_have=9),
                         "We should have asked first.")
        self.assertEqual(self._look("They couldn't of known that.", have_known=9),
                         "They couldn't have known that.")
        text = "We should of course ask first."
        self.assertEqual(self._look(text, should_have=9), text)
        self.assertEqual(self.judge.asked, [])

    def test_no_between_two_marks(self):
        self.assertEqual(self._look("The red one, know, the blue one.", no=9),
                         "The red one, no, the blue one.")
        text = "You know, the blue one."
        self.assertEqual(self._look(text, no=9), text)

    def test_each_sentence_is_asked_about_once_and_long_ones_in_windows(self):
        self._look("It rained. The rolls are here. Meet me at the pole.")
        self.assertEqual([t for t, _p in self.judge.asked[0]],       # each with the one before
                         ["It rained. The rolls are here.", "The rolls are here. Meet me at the pole."])
        long = " ".join(["and so it went on"] * 20) + " until the roll was over."
        self._look(long)
        ((text, places),) = self.judge.asked[0]
        self.assertLess(len(text.split()), 40)
        self.assertEqual(text[places[0][0]:places[0][1]], "roll")

    def test_the_sentence_before_can_decide(self):
        class Kitchen(_Judge):
            def _worth(self, text):
                return 9 * ("bored" in text) - 20 * ("chess" in text and "bored" in text)
        text = "We play chess. The board is set."
        self.assertEqual(flow._second_look(text, text, Kitchen()), text)
        self.assertEqual(flow._second_look("The board is set.", "The board is set.", Kitchen()),
                         "The bored is set.")

    def test_a_new_sentence_and_its_first_word_are_settled_one_after_the_other(self):
        # Both at once were cut out of the text at each other's old places: "Cloude said".
        for said, text, typed in (
                ("I asked about the bug cloud said it was fine.",
                 "I asked about the bug. cloud said it was fine.",
                 "I asked about the bug. Claude said it was fine."),
                ("I am at the door weight for me.", "I am at the door. weight for me.",
                 "I am at the door. Wait for me.")):
            self.assertEqual(self._look(text, said, claude_said=6, wait_for=6), typed)

    def test_lines_are_sentences_of_their_own(self):
        text = "1. Order the board games\n2. Weight the bags first"
        self.assertEqual(self._look(text, weigh_the=9).splitlines()[0], "1. Order the board games")

    def test_the_table_is_sound(self):
        for word, others in flow._SOUND_ALIKES.items():
            self.assertNotIn(word, others)
            self.assertTrue(others and word.isalpha() and word.islower(), word)
            for other in others:                     # no number or "none" is ever put in
                if (word, other) not in (("won", "one"), ("knot", "not")):
                    self.assertIsNone(flow._light_meaning_word(other.lower()), other)

    def test_frequent_words_do_not_cost_time(self):
        for text in ("Add a table to the page this week.", "I have time to find a way tomorrow.",
                     "The customer heard about it through the whole night."):
            self.assertEqual(self._look(text), text)
            self.assertEqual(self.judge.asked, [], text)
        self.assertEqual(self._look("Our add on the site is too long.", our_ad=9),
                         "Our ad on the site is too long.")


class WeighTests(unittest.TestCase):
    """The real arithmetic, on a model small enough to check by hand."""

    def setUp(self):
        try:
            import mlx.core as mx
        except Exception:
            self.skipTest("needs mlx")
        self.mx = mx
        words = ["<pad>", "\n", "a", "b", "c", "d", "e"]
        table = mx.log(mx.array([[1.0 if i == j else 0.1 * (1 + (i * 3 + j * 5) % 7)
                                  for j in range(7)] for i in range(7)]))

        class Inner:
            def __call__(self, x):
                return mx.eye(7)[x]                  # the "thought" is the last word

            class embed_tokens:
                @staticmethod
                def as_linear(h):
                    return h @ table

        class Tok:
            def encode(self, text, add_special_tokens=False):
                return [words.index(ch) for ch in text if ch != " "]
        self.table, self.words = table, words
        self.rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        self.rep.model = type("M", (), {"model": Inner()})()
        self.rep.tokenizer = Tok()

    def _likely(self, text):
        ids = self.rep.tokenizer.encode("\n" + text)
        t = self.table - self.mx.logsumexp(self.table, axis=1, keepdims=True)
        return sum(float(t[a, b]) for a, b in zip(ids, ids[1:]))

    def test_gains_are_differences_of_whole_sentences(self):
        groups = [("a b c d", [(2, 3, "e"), (2, 3, "d"), (0, 1, "c")]), ("d d a", [(4, 5, "b")])]
        got = self.rep.weigh(groups)
        for (text, places), gains in zip(groups, got):
            for (a, b, other), gain in zip(places, gains):
                self.assertAlmostEqual(
                    gain, self._likely(text[:a] + other + text[b:]) - self._likely(text), places=2)

    def test_what_was_asked_ahead_is_not_worked_out_again(self):
        self.rep.answers = {}
        groups = [("a b c", [(2, 3, "e")])]
        first = self.rep.weigh(groups)
        self.rep.model = None                        # would fail if it were asked
        self.assertEqual(self.rep.weigh(groups), first)


if __name__ == "__main__":
    unittest.main()

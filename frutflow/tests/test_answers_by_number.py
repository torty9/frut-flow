"""Answers to numbered questions: "Yes for one, no for two." The "no" is an answer there, not
the "no" of "Tuesday, no, Friday". Taken for a correction it turned the answer around: "Yes for
one, no for two." was typed as "Yes for two."."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "fuzzy_correct": False, "learn_vocab": False}


def typed(text):
    with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
        return str(flow.clean(text, BASIC, {}, undo=True))


class AnswerTests(unittest.TestCase):
    def stays(self, *cases):
        for said in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)

    def becomes(self, *cases):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)

    def test_no_to_a_number_is_an_answer(self):
        self.stays("Yes for one, no for two.",
                   "Yes for one, yes for two, no for three and yes for four.",
                   "No for 1, yes for 2, yes for 3 and no for 4.",
                   "Yes to one, no to two, yes to three.",
                   "Yes one, no two, yes three, no four.",
                   "Yes one, no two.",
                   "Yes for one and two, no for three.",
                   "Yes to one through four, no to five.",
                   "Yes on Monday, no on Tuesday.",
                   "Yeah, for one, no for two, yes for three.",
                   "Okay, so yes to 1, no to 2, and 3 I'm not sure about.",
                   "I'd say yes to one, no to two, and maybe to three.",
                   "Yes, do 1. No to 2. Yes, do 3.",
                   "Do 1. No to 2 and 3.",
                   "Number two, no. Number three, yes.",
                   "Take two, no. Take three, yes.",
                   "Question 4, no. Question 5, I don't know. Question 6, yes.",
                   "Option A, no. Option B, yes.",
                   "A yes, B no, C no idea.",
                   "Number three, no, leave it as it is.")

    def test_a_run_of_answers_keeps_all_of_them(self):
        self.becomes(("One, yes. Two, no. Three, I don't know. Four, ask me again later.",
                      "1. Yes\n2. No\n3. I don't know\n4. Ask me again later"),
                     ("One, no, two, no, three, yes.", "1. No\n2. No\n3. Yes"),
                     ("Number one, yes, number two, no, number three, yes.", "1. Yes\n2. No\n3. Yes"))

    def test_no_to_a_day_or_a_name(self):
        self.stays("Monday, yes. Tuesday, no. Wednesday, maybe.",
                   "Monday, no. Tuesday, no. Wednesday, yes.",
                   "Monday, yes, Tuesday, no, Wednesday, yes.",
                   "Monday yes, Tuesday no, Wednesday yes.",
                   "The first one, no. The second one, yes.",
                   "The first, no, the second, yes, the third, no.",
                   "First one yes, second one no.",
                   "Chrome, yes, Safari, no, Firefox, maybe.",
                   "Anna, yes. Mark, no. Mike, maybe.")

    def test_other_words_of_regret_said_to_a_point(self):
        self.stays("One, I mean it. Two, sorry about that.",
                   "One, sorry. Two, thank you.",
                   "One, scratch that. Two, keep it.",
                   "One, never mind. Two, keep it.",
                   "The first one, never mind. The second one, yes.",
                   "One, wait. Two, go.",
                   "Monday, sorry. Tuesday, yes.")
        self.becomes(("Step one, actually two steps.", "Step 1, actually two steps."))

    def test_no_in_front_of_an_amount(self):
        self.stays("No, 3 is too many.", "Two is fine. No, three is too many.",
                   "Two options? No, three.", "Are we meeting at two? No, three.",
                   "Did you fix two? No. Three is still broken.", "Do I want two? No, one is enough.")

    def test_corrections_still_take_back(self):
        self.becomes(("Let's meet at two, no, three.", "Let's meet at three."),
                     ("Let's meet at two, no at three.", "Let's meet at three."),
                     ("Let's meet at two. No, at three.", "Let's meet at three."),
                     ("Let's meet at two, no. Three.", "Let's meet at three."),
                     ("Let's meet at two, no, three o'clock.", "Let's meet at three o'clock."),
                     ("Yes, let's meet at two, no, three.", "Yes, let's meet at three."),
                     ("Let's meet at two, no three.", "Let's meet at three."),
                     ("Yes, two, no, three.", "Yes, three."),
                     ("I'd say maybe two, no, three.", "I'd say maybe three."),
                     ("Yes, on Tuesday, no, Wednesday.", "Yes, on Wednesday."),
                     ("Yes please, at five, no, six.", "Yes please, at six."),
                     ("Yes, the second, no, the third.", "Yes, the third."),
                     ("It's on the fifth, no, the sixth.", "It's on the sixth."),
                     ("I need five, no, six. And tell him yes.", "I need six. And tell him yes."),
                     ("Yes to one, no, sorry, to two.", "Yes to two."),
                     ("I like option two. No, option three.", "I like option 3."),
                     ("Let's meet at two, sorry, three.", "Let's meet at three."),
                     ("Let's meet at two, I mean, three.", "Let's meet at three."),
                     ("Let's meet at two, actually three.", "Let's meet at three."),
                     ("Let's meet at two, make that three.", "Let's meet at three."),
                     ("Let's do Monday, scratch that. Tuesday, please.", "Let's do Tuesday, please."),
                     ("Buy two, scratch that. Three, please.", "Buy three, please."),
                     ("Tell Mark, no, Mike.", "Tell Mike."),
                     ("Ask Anna, no, Mark, if he has time.", "Ask Mark if he has time."),
                     ("Which one? Three, no, two.", "Which one? Two."))

    def test_the_spoken_commands_still_work(self):
        self.becomes(("We need milk. Scratch that. We need eggs.", "We need eggs."),
                     ("One, two, three. Scratch that. Let's go.", "Let's go."),
                     ("Never mind, do number two.", "Do number two."))


if __name__ == "__main__":
    unittest.main()

"""Marks that were only a pause, and commas between two sentences: the judge decides."""
from __future__ import annotations

import math
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class _Judge:
    """Stands in for _LocalRepairer.weigh: likes the texts that contain the given phrases."""

    def __init__(self, likes):
        self.likes, self.asked = likes, []

    def _worth(self, text):
        return sum(v for k, v in self.likes.items() if k in text)

    def __call__(self, sentences):
        self.asked.append(sentences)
        return [[self._worth(t[:a] + other + t[b:]) - self._worth(t) for a, b, other in places]
                for t, places in sentences]


class MarksTests(unittest.TestCase):
    def _look(self, text, said=None, **likes):
        self.judge = _Judge({k.replace("_", " ").replace(" COMMA", ",").replace(" DOT", "."): v
                             for k, v in likes.items()})
        return flow._settle_marks(said or text, text, self.judge)

    def test_a_pause_is_no_end_of_a_sentence(self):
        text = "I went to the store. Because we needed milk."
        self.assertEqual(self._look(text, store_because=7), "I went to the store because we needed milk.")
        self.assertEqual(self._look(text, store_because=3.5), text)
        text = "Send it to Laura. Who takes care of the contracts."
        self.assertEqual(self._look(text, Laura_COMMA_who=11, Laura_who=9),
                         "Send it to Laura, who takes care of the contracts.")

    def test_half_a_sentence_in_front(self):
        self.assertEqual(self._look("After we finish the kitchen. We can start on the bathroom.",
                                    kitchen_COMMA_we=7),
                         "After we finish the kitchen, we can start on the bathroom.")
        self._look("If it rains, we stay home. We can start on Monday.")
        self.assertEqual(self.judge.asked, [])

    def test_a_comma_between_two_sentences(self):
        text = "The baby fell asleep, please don't ring the bell."
        self.assertEqual(self._look(text, asleep_DOT_Please=5), "The baby fell asleep. Please don't ring the bell.")
        self.assertEqual(self._look(text, asleep_DOT_Please=1), text)
        text = "I'm taking the day off tomorrow, Priya is covering my shift."
        self.assertEqual(self._look(text, tomorrow_DOT_Priya=5),
                         "I'm taking the day off tomorrow. Priya is covering my shift.")

    def test_most_marks_are_not_even_asked_about(self):
        for text in ("We need milk, eggs, the bread, and my hat.", "Well, I think it's fine.",
                     "I called Tom. The meeting is off.", "We meet at 9 a.m. And that's early.",
                     "Hi, I'm Laura.", "Sarah, Mike Miller, Tom, and I went home.", "I love it. So.",
                     "It works! And it's fast.", "In the morning, I go for a run.",
                     "Milk.\nAnd eggs from the store.", "1. Call the bank\n2. Because we said so"):
            self.assertEqual(self._look(text), text)
            self.assertEqual(self.judge.asked, [], text)

    def test_a_comma_of_the_models_own_goes_again(self):
        said = "Find out where the session is checked and tell me."
        text = "Find out where the session is, checked and tell me."
        self.assertEqual(self._look(text, said, is_checked=9), said)
        self.assertEqual(self._look(text, said, is_checked=4), text)
        self.assertEqual(self._look(text, text, is_checked=9), text)      # you paused there yourself
        self.assertEqual(self._look("We missed every target, co-founders and all of us.",
                                    "We missed every target co-founders and all of us.", target_co=9),
                         "We missed every target co-founders and all of us.")

    def test_a_comma_in_a_new_start_stays(self):
        text = "Then we can paint this one, this one next to the door."
        self.assertEqual(self._look(text, one_this=9), text)
        self.assertEqual(self._look("Tell me what he said, that one over there in the house.", said_that=9),
                         "Tell me what he said that one over there in the house.")

    def test_a_dash_instead_of_a_period(self):
        self.assertEqual(self._look("Bring both jerseys - Parking fills up fast.", jerseys_DOT_Parking=9),
                         "Bring both jerseys. Parking fills up fast.")
        text = "We meet at nine - or ten."
        self.assertEqual(self._look(text, nine_DOT_Or=9), text)
        self._look("Bring both jerseys — Parking fills up fast.")        # the engine writes no such dash
        self.assertEqual(self.judge.asked, [])

    def test_every_question_is_asked_by_itself_and_with_the_sentence_in_front(self):
        self._look("We met at noon. It rained. So we left early. The rest is fine. And it was fun.")
        self.assertEqual([t for asked in self.judge.asked for t, _places in asked],
                         ["We met at noon. It rained. So we left early.",
                          "So we left early. The rest is fine. And it was fun."])
        self.assertTrue(all(len(asked) == 1 for asked in self.judge.asked))

    def test_a_line_is_judged_by_itself(self):
        self._look("Hi Tom. It rained,\n\nWe left. So it was fun.")
        self.assertEqual([t for asked in self.judge.asked for t, _places in asked], ["We left. So it was fun."])

    def test_names_keep_their_capital_inside(self):
        for word, inside in (("The", "the"), ("I", "I"), ("I'm", "I'm"), ("We're", "we're"), ("Don't", "don't"),
                             ("Sarah", "Sarah"), ("GitHub", "GitHub"), ("NASA", "NASA"), ("Monday", "Monday"),
                             ("Let's", "let's"), ("Couple", "couple")):
            self.assertEqual(flow._in_small(word), inside)


class _Repairer:
    """A tidying model that changes nothing, and a judge."""
    repo_id, takes_draft = flow.DEFAULT_CONFIG["local_repair_model"], False

    def __init__(self, likes):
        self.weigh = _Judge(likes)

    def generate_chat(self, messages, **_kw):
        return messages[-1]["content"]


class WhereItIsAskedTests(unittest.TestCase):
    SAID = ("We put up some lights along the fence and moved the old bench under the maple in the yard. So "
            "there's somewhere to sit and read when it gets warm again. The rest of the yard can wait until "
            "next spring, because nobody has the time to dig up the old roots before that.")

    def _clean(self, said, **cfg):
        old, flow._LOCAL_REPAIRER = flow._LOCAL_REPAIRER, _Repairer({"yard so": 9})
        self.addCleanup(setattr, flow, "_LOCAL_REPAIRER", old)
        return str(flow.clean(said, {**flow.DEFAULT_CONFIG, "cleanup": "local", "learn_vocab": False, **cfg}))

    def test_across_the_pieces_the_model_gets(self):
        self.assertTrue(any(p.startswith("So ") for p in flow._in_pieces(self.SAID)))
        self.assertIn("in the yard so there's somewhere", self._clean(self.SAID))

    def test_not_where_you_say_your_marks_yourself_or_in_another_language(self):
        self.assertIn("in the yard. So there's", self._clean(self.SAID + " Period."))
        self.assertIn("in the yard. So there's", self._clean(self.SAID, language="de"))
        for said in ("I went there period because we needed milk.", "Both jerseys dash parking is full."):
            self.assertTrue(flow._SAID_MARK_RE.search(said))

    def test_what_is_known_comes_first(self):
        said = "The baby fell asleep, please don't ring. Fine. We met at noon. So we left early."
        self.assertGreater(next(iter(flow._doubtful_marks(said, said)))[0], said.index("noon"))
        asked = []
        flow._settle_marks(said, said, lambda q: asked.append(q[0][0]) or [[0.0] * len(q[0][1])])
        self.assertEqual(asked, ["The baby fell asleep, please don't ring.", "Fine. We met at noon. So we left early."])

    def test_what_was_finished_while_you_talked_on_is_asked_at_once(self):
        flow._AHEAD.wanted = lambda: True
        self.addCleanup(setattr, flow._AHEAD, "wanted", None)
        self._clean(self.SAID)
        self.assertGreater(len(flow._LOCAL_REPAIRER.weigh.asked), 1)      # and again at the end, from memory


class SmallThingsTests(unittest.TestCase):
    def _typed(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow.basic_cleanup(said), typed)

    def test_i(self):
        self._typed(("They are fine with saying i don't know.", "They are fine with saying I don't know."),
                    ("The teams and i have seen it, and i'm sure.", "The teams and I have seen it, and I'm sure."),
                    ("Check that i is less than n.",) * 2, ("Write for i in range.",) * 2,
                    ("See option (i), i.e. the first.",) * 2)

    def test_mom_and_dad(self):
        self._typed(("Tell mom I'm late.", "Tell Mom I'm late."),
                    ("It's for mom and dad's anniversary.", "It's for Mom and Dad's anniversary."),
                    ("My mom and dad are here.",) * 2, ("She's a mom of two.",) * 2,
                    ("Those are for the mom group.",) * 2, ("This is for mom and her sister.",) * 2)

    def test_the_app_store(self):
        self._typed(("Submit it to the app store.", "Submit it to the App Store."),
                    ("Every phone has an app store.",) * 2)


class LastPeriodTests(unittest.TestCase):
    def test_only_behind_other_sentences_and_not_where_you_broke_off(self):
        for said, typed in (
                ("It was hard. They will make you a better leader", "It was hard. They will make you a better leader."),
                ("Fix the alarm",) * 2, ("It was hard. They turned out okay, so",) * 2,
                ("It was hard. That is because you're",) * 2, ("It was hard. We are at step 14",) * 2,
                ("Two things:\n1. It was hard. They are late",) * 2, ("Hi. Thanks,\nGreg",) * 2,
                ("It works. Have a look at example.com",) * 2, ("It works. The file is in src/header",) * 2,
                ("It works. Write to laura@gmail",) * 2):
            self.assertEqual(flow._last_period(said), typed)


class HelloTests(unittest.TestCase):
    def test_a_greeting_as_people_type_it(self):
        for said, typed in (
                ("Hey, Marcus. I've started this five times.", "Hey Marcus, I've started this five times."),
                ("Hey, Marcus. The meeting is at nine.", "Hey Marcus, the meeting is at nine."),
                ("Hi, team, the office is closed.", "Hi team, the office is closed."),
                ("Hi everyone. We're here.", "Hi everyone, we're here."),
                ("Hi. How are you?",) * 2, ("Hey, quick question about Friday.",) * 2,
                ("Hey, Good job. I like it.",) * 2, ("Hi, Tom here. I'm outside.",) * 2,
                ("Good morning, everybody, and thanks for coming.",) * 2, ("Hey, hey, slow down.",) * 2, ("Good morning. I'd like to reschedule.",) * 2):
            with self.subTest(said=said):
                self.assertEqual(flow._lay_out(said), typed)

    def test_a_long_letter_in_every_app(self):
        rest = "I've started this five times, so I'm just going to say it. " * 6
        self.assertTrue(flow._lay_out("Hey, Marcus. " + rest).startswith("Hey Marcus,\n\nI've started"))
        self.assertTrue(flow._lay_out("Hey Marcus, " + rest).startswith("Hey Marcus,\n\nI've started"))
        for said in ("Hey Claude, " + rest, "Hey team, " + rest, "Hey Marcus, " + rest[:60]):
            self.assertNotIn("\n", flow._lay_out(said))

    def test_the_closing_line_of_a_mail(self):
        said = "Hi Tom, is there any chance we could push the start back? Thanks, and sorry for the shuffle."
        self.assertEqual(flow._lay_out(said, mail=True),
                         "Hi Tom,\n\nIs there any chance we could push the start back?\n\n"
                         "Thanks, and sorry for the shuffle.")
        said = ("Hi Tom, the numbers are attached. Best regards, Dr. Ananya Patel, Department of Public Health, "
                "Columbia University.")
        self.assertEqual(flow._lay_out(said, mail=True),
                         "Hi Tom,\n\nThe numbers are attached.\n\nBest regards,\nDr. Ananya Patel, Department of "
                         "Public Health, Columbia University")
        for said in ("Hi Sam, got it. Thanks for sending it.",
                     "Hi Sam, please give my best regards to Laura, Mike, and the whole team.",
                     "Hi Sam, the kitchen and the bathroom are both done. Thanks to your team we finished early."):
            self.assertEqual(flow._lay_out(said, mail=True).count("\n\n"), 1)


if __name__ == "__main__":
    unittest.main()

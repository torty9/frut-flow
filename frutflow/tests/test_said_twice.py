"""Repeats and fillers in what you say: a slip goes, what is meant twice stays. Sentences from
the big test of 2026-12-28, as the speech model writes them."""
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


class SaidTwice(unittest.TestCase):
    def becomes(self, *cases):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)

    def stays(self, *texts):
        self.becomes(*((t, t) for t in texts))

    def test_words_no_clause_ends_in(self):
        self.becomes(
            ("There's only a few that I that I like to watch.", "There's only a few that I like to watch."),
            ("It's the same number that you, that you call.", "It's the same number that you call."),
            ("If you if you want to come, just say so.", "If you want to come, just say so."),
            ("So it's it's so it's today and tomorrow.", "So it's today and tomorrow."),
            ("Hi, I'm, I'm returning the modem.", "Hi, I'm returning the modem."),
            ("And and go ahead and get it out of the way.", "And go ahead and get it out of the way."),
            ("But but she enjoys it.", "But she enjoys it."),
            ("She goes into goes into all that.", "She goes into all that."),
            ("We have different types of different types of parties.", "We have different types of parties."))

    def test_at_the_start_of_a_clause(self):
        self.becomes(
            ("You know, it it it feels good.", "You know, it feels good."),
            ("Are are you are you are you following that trend?", "Are you following that trend?"),
            ("Did you - did you feed the dog yet?", "Did you feed the dog yet?"),
            ("I haven't I haven't had something like that happen.", "I haven't had something like that happen."),
            ("Yeah, but we couldn't we couldn't plan our trip.", "Yeah, but we couldn't plan our trip."),
            ("Is it is it hard to keep track of?", "Is it hard to keep track of?"),
            ("I saw the redesign and it it looks great.", "I saw the redesign and it looks great."),
            ("Yes, of course, these are these are these are these are priorities.",
             "Yes, of course, these are priorities."),
            ("I'm so, I'm so proud of you, babe.", "I'm so proud of you, babe."),
            ("And then, and then the girl came in.", "And then the girl came in."),
            ("Once once you've seen one, you've seen them all.", "Once you've seen one, you've seen them all."))

    def test_more_than_twice(self):
        self.becomes(("I like to to to work a couple of days.", "I like to work a couple of days."),
                     ("The pasta with the with the with the lemon was great.", "The pasta with the lemon was great."),
                     ("I I I think we should go.", "I think we should go."),
                     ("And I need to r r r write a reply.", "And I need to write a reply."))

    def test_meant_twice(self):
        self.stays(
            "If it works it works.", "What is done is done.", "Whatever it was it was loud.",
            "When I click it it doesn't work.", "When I see you you smile.", "I'll tell you you should have come.",
            "What you do you do well.", "The money we had we had to spend.", "The guy she works with works with Tom.",
            "What I asked for I asked for politely.", "She promised me that that would be okay.",
            "What it is is a scheduling problem.", "I gave her her keys back.", "I'll do this this week.",
            "If you don't don't worry about it.", "What are you looking for for her birthday?",
            "When he came in in the morning, he was tired.", "I think I think too much.", "I mean, I mean it.",
            "Not once, once is not enough.", "I know I know, I'm late.", "Come on, come on, we're late.",
            "She said it over and over and over again.", "A deal is a deal is a deal.",
            "Pfizer and Johnson and Johnson both reported this week.", "Combine them with and and or.",
            "Write an if if the value is null.", "I'm so so sorry about that.", "I'm not not saying that.",
            "It's less than, less than or equal to, and greater than.", "The battery is an A A battery.",
            "Whatever it is, it is not a bug.", "When entering the window, the window cursor changes.")

    def test_where_the_model_puts_the_comma_in(self):
        said, repaired = "Yes of course these are these are fine.", "Yes, of course, these are these are fine."
        for record, want in ((False, "Yes, of course, these are fine."), (True, repaired)):
            with mock.patch.object(flow, "local_repair", return_value=repaired), \
                    mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
                self.assertEqual(str(flow.clean(said, {**BASIC, "cleanup": "local"}, {}, record=record)), want)

    def test_every_word_of_a_recording_stays(self):
        with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
            self.assertEqual(str(flow.clean("I haven't I haven't had it.", BASIC, {}, record=True)),
                             "I haven't I haven't had it.")

    def test_what_comes_once_costs_nothing(self):
        with mock.patch.object(flow, "_drop_one_start", side_effect=AssertionError("looked for nothing")):
            self.stays("We met at the office and then went to the store at noon to look at the new phone.")


class Fillers(SaidTwice):
    def test_the_mark_of_a_filler_goes_with_it(self):
        self.becomes(("Uh-huh? Well, that's good.", "Well, that's good."), ("Hm? What did you say?", "What did you say?"),
                     ("Um? I'm not sure.", "I'm not sure."), ("Hmm?", ""),
                     ("What do you think, hm?", "What do you think?"), ("That was, uh! Terrible.", "That was! Terrible."))

    def test_uhhuh_mm_and_er(self):
        self.becomes(("Uhhuh. And I was losing jobs.", "And I was losing jobs."),
                     ("Mm, where are you from?", "Where are you from?"),
                     ("Er, hold on, let me check the calendar.", "Hold on, let me check the calendar."),
                     ("Yes, er, I think so.", "Yes, I think so."))
        self.stays("The bolt is 5 mm wide.", "Width in mm: 40.", "How many mm?", "Measure in cm, mm, or inches.",
                   "To err is human.", "Take her to the ER, not the OR.", "Huh? What was that?", "Uh-uh, not today.")


if __name__ == "__main__":
    unittest.main()

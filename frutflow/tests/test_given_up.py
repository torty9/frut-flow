"""A start you gave up ("I'm I hate onions", "under the my chair") and a piece of a word ("a bu
butterfly"). The rules only say what could go; whether it goes, the sentence without it decides."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402


def judge(gain):
    """A stand-in for the model: every sentence reads better by `gain` without the piece."""
    return lambda asked: [[gain for _place in places] for _text, places in asked]


class GivenUpTests(unittest.TestCase):
    def settled(self, *cases):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(flow._as_meant(said, judge(20.0)), want)
                self.assertEqual(flow._as_meant(said, judge(-1.0)), said)

    def nothing_asked(self, *cases):
        for said in cases:
            with self.subTest(said=said):
                self.assertEqual(flow._given_up(said), [])

    def test_the_start_that_was_given_up_goes(self):
        self.settled(("I'm I hate onions on a pizza.", "I hate onions on a pizza."),
                     ("Your coat is under the my chair.", "Your coat is under my chair."),
                     ("We bought some a red lamp.", "We bought a red lamp."),
                     ("Then our we went to the beach.", "Then we went to the beach."),
                     ("You roll a six and it you win.", "You roll a six and you win."),
                     ("That is what the I told my sister.", "That is what I told my sister."),
                     ("I there's milk in the fridge.", "There's milk in the fridge."),
                     ("They he plays the piano.", "He plays the piano."),
                     ("Take off the some leaves first.", "Take off some leaves first."))

    def test_always_is_kept(self):
        self.settled(("Well, he always he waits until noon.", "Well, he always waits until noon."),
                     ("It never it rains in July.", "It never rains in July."))

    def test_an_is_too_many_goes(self):
        self.settled(("He's has a dog and a cat.", "He has a dog and a cat."),
                     ("I'm was late for the bus.", "I was late for the bus."),
                     ("You’re should turn left there.", "You should turn left there."))

    def test_a_piece_of_a_word_goes(self):
        self.settled(("I saw a bu butterfly.", "I saw a butterfly."),
                     ("The bread is bak not baked yet.", "The bread is not baked yet."),
                     ("She knitted a green sk scarf.", "She knitted a green scarf."))

    def test_what_is_english_is_not_even_asked(self):
        self.nothing_asked("What it is is a small box.", "I know that that is wrong.", "We had had enough by then.",
                           "Are you in on it?", "Flip the on switch.", "Can we have a do over?", "Leave it as is.",
                           "Open the to do list.", "The if block is wrong.", "The baby is a he, and I'm glad.",
                           "Is it a he or a she?", "If you want it you can have it.", "When I see it I know it.",
                           "With it you can do more.", "Make it do it by itself.", "Give each the same chance.",
                           "The I/O buffer is full.", "The N A S A site is down.", "Open a pr and merge it.",
                           "Send me a pic of it.", "Check the ui on the phone.", "Move the files in usr/lib to the disk.",
                           "When I am I'll call you.", "As soon as we are we can start.", "Because I was I had to pay.",
                           "I found some a minute ago.", "Give some a try.", "Click on the my account link.",
                           "The I in the word team is missing.", "The I beam is too short.", "She he and I went home.",
                           "But it you know works.", "We will we promise.", "He would he said.",
                           "Please re read the letter.", "Bring your A game today.", "I lost my I.D. card.",
                           "It isn't easy to see but it is it just takes time.", "No I did I just forgot.",
                           "He lives on the 5 th floor.")

    def test_capital_letter_where_a_sentence_opens(self):
        self.assertEqual(flow._as_meant("We're we need a break. The I want the blue one.", judge(20.0)),
                         "We need a break. I want the blue one.")


if __name__ == "__main__":
    unittest.main()

"""You change your mind in the middle of a sentence: typed is what you landed on. The speech model puts
commas and periods anywhere, so none of this may hang on one. And what only sounds like a change of
mind stays, word for word."""
import itertools
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "fuzzy_correct": False, "learn_vocab": False}


def typed(text, **more):
    with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
        return str(flow.clean(text, BASIC, {}, undo=True, **more))


class Sentences(unittest.TestCase):
    def becomes(self, *cases):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)

    def stays(self, *texts):
        """Nothing is taken back. (A number may still be written as one.)"""
        for said in texts:
            with self.subTest(said=said):
                with mock.patch.object(flow, "_resolve_corrections", side_effect=lambda s: s):
                    want = typed(said)
                self.assertEqual(typed(said), want)


class AnyMarks(Sentences):
    """Every comma and period around the words that take back may be there, or not."""
    def always(self, front, cue, behind, want, but=()):
        parts = [*cue.split("|"), behind]
        for marks in itertools.product((", ", ". ", " "), repeat=len(parts)):
            said = front + "".join(mark + (p[0].upper() + p[1:] if mark == ". " else p)
                                   for mark, p in zip(marks, parts))
            if marks not in but:
                with self.subTest(said=said):
                    self.assertEqual(re.sub("[,.]", "", typed(said)).lower(), want.lower())

    def test_a_time(self):
        for cue in ("no|actually", "no|wait", "wait|no", "sorry", "I mean", "actually"):
            self.always("The show starts at eight", cue, "eight thirty so be on time", "The show starts at 8:30 so be on time")

    def test_a_price_and_a_date(self):
        self.always("The rent is six hundred", "sorry", "six hundred and fifty dollars", "The rent is $650")
        self.always("The rent is 600", "sorry", "$650", "The rent is $650")
        self.always("It's due on the third", "I mean", "the thirteenth", "It's due on the 13th")

    def test_a_day(self):
        self.always("Let's go on Monday", "no|actually", "Thursday morning", "Let's go on Thursday morning")
        self.always("I'll bring it back tonight", "I mean", "tomorrow morning", "I'll bring it back tomorrow morning")

    def test_the_clause_said_again(self):
        for cue in ("no|wait", "wait|no", "no|sorry", "actually", "sorry"):
            self.always("Give it to Clara", cue, "give it to Victor and tell him why", "Give it to Victor and tell him why")

    def test_a_name(self):
        self.always("Give it to Clara", "no|wait", "Victor", "Give it to Victor")
        self.always("Give it to Clara", "I mean", "Victor", "Give it to Victor")

    def test_with_dont(self):
        for cue in ("no|wait", "actually"):
            self.always("Water the plants and feed the cat", cue, "don't feed the cat",
                        "Water the plants and don't feed the cat")


class ChangeOfMind(Sentences):
    def test_days_weeks_and_dates(self):
        self.becomes(
            ("She lands Tuesday the 3rd. No wait, Wednesday the 4th at noon.", "She lands Wednesday the 4th at noon."),
            ("I'll send it today, sorry, tomorrow.", "I'll send it tomorrow."),
            ("I'll send it tomorrow, no, Friday.", "I'll send it Friday."),
            ("Let's push it to next week, I mean next month.", "Let's push it to next month."),
            ("We open next Tuesday, no, next Thursday.", "We open next Thursday."),
            ("It's due on the 5th, no, the sixth.", "It's due on the 6th."))

    def test_long_numbers(self):
        self.becomes(
            ("It costs a hundred and fifty, sorry, two hundred and fifty dollars.", "It costs $250."),
            ("It costs a hundred, no, fifty dollars.", "It costs $50."),
            ("It's four hundred dollars. Sorry, $450.", "It's $450."),
            ("Set the budget to two thousand, no, two thousand five hundred.", "Set the budget to 2,500."),
            ("The train is at seven ten, no, seven twenty.", "The train is at 7:20."),
            ("Let's meet at two no wait three.", "Let's meet at three."))
        self.stays("It costs a hundred and fifty, sorry, sixty.",       # 60 or 160?
                   "I paid a hundred, no, she paid a hundred.")

    def test_names(self):
        self.becomes(
            ("Ask Clara, no wait, Victor and tell him it's urgent.", "Ask Victor and tell him it's urgent."),
            ("Can you tell Clara, I mean Victor that the call moved?", "Can you tell Victor that the call moved?"),
            ("We're flying to Denver, sorry, Dallas on Friday.", "We're flying to Dallas on Friday."))
        self.stays("Thanks, Clara. Sorry, Victor is out today.", "Call Clara. Sorry, Victor and I are running late.",
                   "Ask Clara. No wait. Stop.", "I like Paris. Actually London is nicer.",
                   "I met Clara. I mean Victor introduced us.", "Is Clara coming? No. Is Victor coming? No.",
                   "Clara, no. Victor, yes.", "Clara no, Victor yes.")

    def test_the_clause_said_again(self):
        self.becomes(
            ("Put it in the fridge, no wait, put it in the freezer.", "Put it in the freezer."),
            ("Can you book the table for six? No wait, can you book the table for eight?",
             "Can you book the table for eight?"),
            ("Hey Clara. Please send the notes to Ben. No, wait, send the notes to Tom before noon.",
             "Hey Clara, please send the notes to Tom before noon."),
            ("Call me at five. Actually no. Call me at six.", "Call me at six."),
            ("She works at the bank. No wait, she works at the library.", "She works at the library."),
            ("I think she's in Rome, no wait, she's in Paris.", "I think she's in Paris."),
            ("Make it red. Actually, make it blue.", "Make it blue."),
            ("Call Clara, no wait, call Victor.", "Call Victor."),
            ("Turn left, no, turn right at the corner.", "Turn right at the corner."),
            ("Ping Clara on Slack, no, actually ping Victor on Slack.", "Ping Victor on Slack."),
            ("Pay the rent and call Clara, scratch that, call Victor.", "Pay the rent and call Victor."),
            ("Call me. No wait, call me tomorrow.", "Call me tomorrow."))

    def test_what_is_told_about_yourself_stays(self):
        self.stays("I like it. No, actually I like it a lot.", "I like it. Actually, I like it a lot.",
                   "It was good. No, actually it was great.", "He was happy, no, thrilled.",
                   "I can't come. Sorry, I can't make it.", "I missed your call. Sorry, I missed the second one too.",
                   "I love it. I mean, I really love it.", "Work is hard. Actually, work is fun.",
                   "I have a meeting at two. Oh wait, I have a dentist appointment at three.")

    def test_where_more_would_go_than_what_comes(self):
        self.stays("Send the report to Clara at three. No wait, send the report to Victor.",
                   "Can you send the report to Clara? No wait, can you send it to Victor?",
                   "I'll be in the office until five. No wait, I'll be there until six.",
                   "Go to the store and get milk. Actually, go to the bakery.",
                   "Tell her I said hi. Actually, tell her to call me.",
                   "Call Clara. Actually, call Victor too.", "Take care. Actually, take a look at this before you go.",
                   "I lost the key to the house. No wait, the key is in my pocket.",
                   "Where is the car? No wait, the car is in the garage.")

    def test_no_no_gets_lost(self):
        self.stays("No, actually I liked it.", "Sorry, I'm late.", "I said no, wait for me.", "Yes for one, no for two.",
                   "Don't put it in the fridge, no wait, put it in the freezer.", "Don't call Clara. No, call Victor.",
                   "I don't think she works at the bank, no wait, she works at the library.",
                   "I'm not sure. No wait, I'm sure.", "It's not fine. No wait, it's fine.",
                   "Don't invite Clara. Actually, invite Clara.", "Tell Clara no, tell Victor maybe.",
                   "There was no wait there was a line but it moved fast.", "At table two no one came.",
                   "Did you call Clara? No. Wait, did you call Victor?", "Not with Clara, no wait, with Victor.",
                   "I don't want the red one, no, the blue one.", "The red one, no, the blue one, yes.")

    def test_taken_back_with_dont(self):
        self.becomes(
            ("Invite Clara. Actually, don't invite Clara.", "Don't invite Clara."),
            ("Please book the flight. Wait, no, don't book the flight yet.", "Please don't book the flight yet."),
            ("Buy milk and call the plumber. Actually don't call the plumber, I'll do it.",
             "Buy milk and don't call the plumber, I'll do it."))
        self.stays("I'll go home and call Clara. Actually, don't call Clara.",
                   "If he's there, call Clara. Actually, don't call Clara.",
                   "I want you to invite Clara. Actually, don't invite Clara.",
                   "Should I invite Clara? No, don't invite Clara.",
                   "Buy milk. Actually, don't buy milk chocolate.")

    def test_a_part_of_the_sentence(self):
        self.becomes(
            ("Send it to the design team, no, the sales team by noon.", "Send it to the sales team by noon."),
            ("We're in the big meeting room, no, sorry, the training room on the first floor.",
             "We're in the training room on the first floor."),
            ("Put it on the left side, no wait, on the right side.", "Put it on the right side."),
            ("Leave the key with Clara, no wait, with Victor.", "Leave the key with Victor."),
            ("Close the window. No wait, the door.", "Close the door."),
            ("Turn left at the bridge, sorry, right at the bridge.", "Turn right at the bridge."))
        self.stays("I like the red one, actually the blue one looks better.", "He's the best player, no, the greatest player ever.",
                   "I opened the door. No wait, the window was open.", "Turn on the lights. No wait, the power's out.",
                   "Call the doctor. No wait, the doctor called already.", "Stay in the car. No, wait in the house.",
                   "I gave it to Clara. No wait, to be fair, she took it.", "He looked at me. No wait, at first he looked away.",
                   "We're leaving on Monday. No wait, on Monday we have school.",
                   "I was in the car, I mean, in the middle of nowhere.",
                   "He's at the gym. No wait, that works for me.", "One of the lights is out. No, the power went out.",
                   "The one on the left is broken. Actually, this one is broken.", "Clean the kitchen. No wait, your turn.",
                   "You should talk to Clara. No wait, reply to Clara.", "Meet me in the lobby. No wait, in the morning.",
                   "It's for Clara. No wait, for Victor and me it was fine.")

    def test_a_new_sentence_behind_the_day(self):
        self.stays("Call me Monday. Actually, Tuesday at 3 is better.", "See you tomorrow. Sorry, today was crazy.",
                   "I'm free today, actually tomorrow too.", "Monday no, Tuesday no, Wednesday yes.",
                   "From Monday to Wednesday, no, from Tuesday to Thursday.", "This week, no. Next week, yes.",
                   "On Monday we wait, on Tuesday, no wait, we wait on Tuesday too.",
                   "Let's talk tomorrow. No, actually Tuesday and Friday are full.",
                   "That's the plan for today. No, wait until Friday.", "See you Monday. Sorry, Tuesday, I have to work.",
                   "I'll be there at seven. No wait, one second.", "It's due Friday. I mean, tomorrow at noon we leave.")

    def test_the_little_word_in_front(self):
        self.becomes(("Let's meet on Monday, no, tomorrow.", "Let's meet tomorrow."),
                     ("Let's meet today, no, on Tuesday.", "Let's meet on Tuesday."),
                     ("Fix it by the 5th, no, the 6th.", "Fix it by the 6th."),
                     ("Send it by Monday, no, by Tuesday.", "Send it by Tuesday."))

    def test_stirring_is_no_change_of_mind(self):
        self.stays("Add the milk, wait, add the flour, wait, add the eggs.", "Push the button, wait, push the button again.",
                   "Open the app and actually open the settings.", "Press no, wait for the beep, and press yes.")

    def test_a_recording_keeps_every_word(self):
        said = "Give it to Clara. No wait, give it to Victor."
        self.assertEqual(typed(said, record=True), said)
        with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
            out = flow.clean(said, BASIC, {}, undo=True)
        self.assertEqual((str(out), out.corrected, out.verbatim), ("Give it to Victor.", True, said))


class SaidTwice(Sentences):
    def test_who_and_who_is(self):
        self.becomes(("So if you you're thinking about it, go ahead.", "So if you're thinking about it, go ahead."),
                     ("I I'm not sure about that.", "I'm not sure about that."), ("And he he's always late.", "And he's always late."),
                     ("I saw it and it it's great.", "I saw it and it's great."),
                     ("So if you th you're thinking about it, go ahead.", "So if you're thinking about it, go ahead."))
        self.stays("Thank you you're the best.", "So do I, I'm late too.", "When I open it it's empty.", "I told you you're late.",
                   "She and I I'm sure will be fine.", "Whatever I am I'm happy.")

    def test_still_and_i_think(self):
        self.becomes(("I wanted to see if you still if you still need the ladder.", "I wanted to see if you still need the ladder."),
                     ("Well, I think I think the old one was fine.", "Well, I think the old one was fine."),
                     ("I guess, I guess we could try it.", "I guess we could try it."))
        self.stays("I think I think too much.", "I guess I guess wrong a lot.", "I know I know the answer.",
                   "What I think I think is right.", "Do what you should, what you should do is rest.",
                   "You can go if you can, if you can't, stay home.")


if __name__ == "__main__":
    unittest.main()

"""What broke in the rules for changes of mind and for breaths when somebody set out to break them:
all of it ordinary sentences that lost words, or said something else than you did."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402
from tests.test_breaths import heard  # noqa: E402
from tests.test_change_of_mind import Sentences  # noqa: E402


class NothingIsLost(Sentences):
    def test_what_you_told_somebody(self):
        self.stays("I told him Monday. I meant Tuesday.", "I texted Ben. I meant Tom.", "I typed 15. I meant 50.")
        self.becomes(("See you Monday. No, I meant Tuesday.", "See you Tuesday."),
                     ("Send it to Karen. I mean Sharon.", "Send it to Sharon."))

    def test_both_are_wanted(self):
        self.stays("Call Ben. Actually, call Anna first.", "Close the window. No wait, close the door first.",
                   "Add a header. Actually, add a footer under it.", "Open the file. Actually, open the folder it's in.",
                   "Make a list of names. Actually, make a list of the ones who paid.",
                   "Remind me to call Dad. Actually, remind me to call Mom after that.",
                   "Do we have milk? Actually, do we have eggs?", "Do you have salt? Sorry, do you have pepper?",
                   "Show me the photo. No wait, show me later.", "Give me the keys. No wait, give me a second.")
        self.becomes(("Open the file. No, wait, open the folder first, then the file.",
                      "Open the folder first, then the file."),
                     ("Take the second exit. No wait, take the first exit.", "Take the first exit."))

    def test_one_more_order_for_later(self):
        self.stays("Turn off the TV. Actually, turn off the lights when you leave.",
                   "Send the draft to Ben. Actually, send the draft to Kim once it's done.",
                   "Lock the front door. Sorry, lock the back door before you go.")
        self.becomes(("Turn off the TV. Actually, turn off the lights.", "Turn off the lights."),
                     ("Send the draft to Ben. No wait, send the draft to Kim once it's done.",
                      "Send the draft to Kim once it's done."))

    def test_i_mean_goes_on(self):
        self.stays("Look at that dog. I mean, look at that face.", "Give me a break. I mean, give me a second to think.")

    def test_what_is_left_can_stand_alone(self):
        self.stays("I'm fine. No wait, I'm not.", "We're ready. No wait, we're not.",
                   "I have my keys. No wait, I have to go.", "I need a break. No wait, I need to finish this.",
                   "I left it at the office. No wait, at the airport, I had it.", "Call the bank. Sorry, behind the bank.",
                   "Thanks for your help. No wait, your turn.")
        self.becomes(("I'm sure. No wait, I'm not sure.", "I'm not sure."),
                     ("Turn it off. No, turn it on, no, turn it off.", "Turn it off."))

    def test_a_new_sentence_begins_with_a_capital_too(self):
        self.stays("She lives in Iowa. No wait. She's in Denver.", "I asked Tom. No wait. Let's ask Ben.",
                   "He's in Boston. No wait. Think about me for once.", "I'll ask Tom, no wait, Anna, do you know?")

    def test_no_word_without_a_vowel(self):
        self.stays("If you try you'll see.", "If I try I'm going to fail.", "When they cry they're usually hungry.",
                   "If you fly you'll be there by noon.", "I think I think it through too often.")
        self.becomes(("So if you th you're thinking about it, go ahead.", "So if you're thinking about it, go ahead."))

    def test_numbers_and_days(self):
        self.stays("Call Anna first. Sorry. Second, we need chairs.", "I made it for Tom. No wait, for some reason, that broke.",
                   "At five, no one answered.", "Of the first ten, no one passed.",
                   "We're full today. I'm sorry, tomorrow at noon?", "See you on Tuesday. No wait, tomorrow, I can't.",
                   "See you Monday. Actually, Thursday at 2:30 works better for me.")
        self.becomes(("Set it to 10:30am, sorry, eleven thirty.", "Set it to 11:30 am."),
                     ("Take the first exit. No wait, the second, it's closer.", "Take the second exit, it's closer."))


class BreathsThatStay(unittest.TestCase):
    def _typed(self, text, comma=-0.5):
        cfg = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "learn_vocab": False}
        return str(flow.clean(heard(text, *[comma] * 9), cfg, {"app": "Notes", "bundle_id": "com.apple.Notes"}))

    def test_a_question_stays_one(self):
        self.assertEqual(self._typed("The numbers look off. And can you send me the old file."),
                         "The numbers look off. And can you send me the old file?")
        for text in ("The meeting is at three. And where is the key?", "I'm fine. And you?", "We should go. But when?",
                     "Two reasons. Because it's cheap."):
            self.assertEqual(self._typed(text), text)

    def test_because_without_a_comma(self):
        for text in ("I left early. Because of the snow the trains were late all day.",
                     "We had plans. Because he was sick we stayed home."):
            self.assertEqual(self._typed(text), text)
        for text in ("I stayed home. Because of what he said.", "I can't come tonight. Because I have to work.",
                     "I'm late. Because of the rain.", "We should ask. Because I think we can do better."):
            self.assertEqual(self._typed(text), text.replace(". Because", ", because"))

    def test_no_endless_sentence(self):
        self.assertEqual(self._typed("He was tired. But he went. And he stayed. But he left early. And that was that."),
                         "He was tired, but he went, and he stayed. But he left early, and that was that.")

    def test_both_rules_in_one_dictation(self):
        for said, want in (
                ("Send it to Olivia. No wait. Send it to Hannah. And tell her I'm late.",
                 "Send it to Hannah, and tell her I'm late."),
                ("Book it for Tuesday. And invite Carlos. Actually, don't invite Carlos, just send him the notes.",
                 "Book it for Tuesday, and don't invite Carlos, just send him the notes."),
                ("Turn left at the church. Sorry, right at the church. And then go straight.",
                 "Turn right at the church, and then go straight."),
                ("Three things. One, call the bank. And two, call the plumber. No wait, call the electrician. "
                 "And three, water the plants.",
                 "Three things:\n1. Call the bank\n2. Call the electrician\n3. Water the plants")):
            self.assertEqual(self._typed(said), want)


if __name__ == "__main__":
    unittest.main()

"""The shape of what is typed: question marks, titled lists, dates, codes, prices, names."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class QuestionMarkTests(unittest.TestCase):
    def test_a_plain_question_gets_its_mark(self):
        for said in ("How do I fix a squeaky door hinge", "Could you send me the link.",
                     "Can you add an index on the users table, and then switch the query to use it.",
                     "So can you check the numbers again.", "Are you coming tonight.",
                     "Is there any reason we still send the weekly report.",
                     "What's the difference between the two.", "Why don't we meet on Friday.",
                     "Have you seen my keys.", "Hey Sam, can you call me back.",
                     "Do you want the window seat or the aisle.", "Can you pick up milk, eggs, and bread.",
                     "Where did you put the scissors.", "How was your weekend.",
                     "Can you hear me now, or is it still choppy.", "Could you help me with this, please.",
                     "What do you think is going on.", "Did we get the invoice.",
                     "Can we meet at 3:30.", "How are you.", "What is this.", "Where was it.", "How much is it.",
                     "Can you help me, Tom.", "Are you there, mom.", "Should I bring a jacket.",
                     "What time does it start.", "What's going on here.", "How often do you change the filter.",
                     "Can you send it to Mr. Lee.", "Can you come at 9 a.m. or is that too early.",
                     "Can you order 5 lbs. of flour.", "Did you climb Mt. Hood last summer.",
                     "Do you have time on Jan. 5 or Jan. 6."):
            self.assertEqual(flow._ask_marks(said), said.rstrip(".") + "?")

    def test_words_that_open_a_note_or_a_remark_as_well(self):
        for text in ("Did the laundry and took out the trash.", "Did that already.", "Does the job.",
                     "Was a pleasure meeting you today.", "Wasn't that bad.", "Is the same error as yesterday.",
                     "Can't this week, maybe next week.", "Which is why we're late.", "Which should be fine.",
                     "So do I.", "So am I.", "So does my wife.", "And so can you.", "But so do you guys.",
                     "So did we last year.", "So do I and so does everyone else.", "So can you if you try.",
                     "May we meet again.", "May I never see that place again.",
                     "Where is the best place to park depends on the day.",
                     "What's going on is that two people quit.",
                     "What's missing is a clear owner.", "What is needed is more time.",
                     "What's happening is the app crashes on launch.", "Now is a good time.",
                     "Who did it doesn't matter.", "Where's the best place to park is a question for Tom.",
                     "How many people are coming is still unclear.", "Have people sign in at the front desk.",
                     "Don't you forget to call your mom.", "Have I got news for you.", "Am I glad that's over.",
                     "Should there be any delay I'll text you.", "Were it not for the rain we would be done.",
                     "Should you have any questions, please let me know.", "Can do.", "Do the dishes first.",
                     "Have a nice day.", "What I need is a new laptop.", "How to make tacos.", "What a day.",
                     "How you do it is up to you.", "When you're done, call me.", "Could be worse.",
                     "I wonder if you can help.", "Tell me what is wrong.", "Is it done? Yes.",
                     "Can you hear me...", "How long the server waits before it gives up.",
                     "We had fruits, nuts etc. which are in the kitchen."):
            self.assertEqual(flow._ask_marks(text), text)

    def test_a_question_that_goes_on_as_a_sentence_stays(self):
        for text in ("Can you send me the file, I need it for the meeting.",
                     "Can you pick up some milk on your way home, thanks.",
                     "Where are you, I'm at the entrance.", "Are you kidding, that's amazing.",
                     "Do I regret it, not at all.", "Can you turn down the music, the baby is sleeping.",
                     "Can you pick me up, if not I'll take the bus.", "Can you wait, please I need five minutes.",
                     "Can you call me back, after five I'm free."):
            self.assertEqual(flow._ask_marks(text), text)

    def test_abbreviations_and_quotes(self):
        self.assertEqual(flow._ask_marks("Can we meet at 3 p.m."), "Can we meet at 3 p.m.?")
        self.assertEqual(flow._ask_marks("Do you live in the U.S."), "Do you live in the U.S.?")
        for text in ('Can you write "Thanks for coming."',
                     "Why did you learn the trumpet? to join a band."):
            self.assertEqual(flow._ask_marks(text), text)

    def test_only_the_sentence_that_asks(self):
        self.assertEqual(flow._ask_marks("I pushed the fix. Can you review it. Thanks."),
                         "I pushed the fix. Can you review it? Thanks.")
        self.assertEqual(flow._ask_marks("1. Can we ship it\n2. Fix the header"),
                         "1. Can we ship it?\n2. Fix the header")


class TitledListTests(unittest.TestCase):
    def test_a_title_and_its_items(self):
        for said, typed in (
                ("Goals for this week: Finish the first draft of the grant section, clean out the "
                 "garage, and get to bed before midnight at least four nights.",
                 "Goals for this week:\n- Finish the first draft of the grant section\n- Clean out "
                 "the garage\n- Get to bed before midnight at least four nights"),
                ("Packing for the cabin: wool socks, board games, and bug spray, even though it's "
                 "supposed to be cold.",
                 "Packing for the cabin:\n- Wool socks\n- Board games\n- Bug spray, even though it's "
                 "supposed to be cold"),
                ("Goals for this week: write 1,500 words a day, walk 10,000 steps, and cut out sugar.",
                 "Goals for this week:\n- Write 1,500 words a day\n- Walk 10,000 steps\n- Cut out sugar"),
                ("Options: rent at 1,800 a month, buy now, or wait until spring.",
                 "Options:\n- Rent at 1,800 a month\n- Buy now\n- Wait until spring")):
            self.assertEqual(flow._lay_out(said), typed)

    def test_sentences_with_commas_stay_sentences(self):
        for text in ("Plan for tomorrow: we meet at 9, then drive to Boston, and come back.",
                     "The plan is to wash, dry, and fold everything.",
                     "Steps, ramps, and elevators are all available.",
                     "Things are slow, loud, and expensive.",
                     "Options for dinner are pizza, tacos, and soup.",
                     "My ideas for the name are bad, old, and boring.",
                     "Our goals for the year were growth, margin, and speed.",
                     "Notes from the meeting with Finance, Thursday, October 23rd.",
                     # Without a colon nobody can tell a title from a task:
                     "Buy groceries for dinner, call the plumber, pay the rent, and wash the car.",
                     "Send reminders to Sarah, Mike, Tom, and Lisa.",
                     "Ideas for birthdays, weddings, graduations, and holidays.",
                     "The supplies for the trip, the tent, the stove, and the cooler all fit in the trunk.",
                     "Great plan. See you at 7, bring wine, and don't be late.",
                     "Plan for Saturday, June 6, brunch at ten, museum at noon, and dinner at seven."):
            self.assertEqual(flow._lay_out(text), text)


class BareGreetingTests(unittest.TestCase):
    def test_in_a_mail_app_the_greeting_gets_its_line(self):
        for said, typed in (
                ("Hi, I'm following up on order 44729, which was supposed to arrive Monday.",
                 "Hi,\n\nI'm following up on order 44729, which was supposed to arrive Monday."),
                ("Hi. Starting next month, my husband will pick her up every day. Thanks.",
                 "Hi,\n\nStarting next month, my husband will pick her up every day.\n\nThanks."),
                ("Hey, Marcus. I've started this email five times, so I'm just going to say it.",
                 "Hey Marcus,\n\nI've started this email five times, so I'm just going to say it."),
                ("Hey, man, thanks for helping me out yesterday.",
                 "Hey man,\n\nThanks for helping me out yesterday."),
                ("Hi, professor Lee, I missed the lecture on Tuesday because I was sick.",
                 "Hi professor Lee,\n\nI missed the lecture on Tuesday because I was sick."),
                ("Hi, mom and dad, we landed safely and the hotel is nice.",
                 "Hi mom and dad,\n\nWe landed safely and the hotel is nice."),
                ("Good morning, sir, I wanted to follow up on my application.",
                 "Good morning sir,\n\nI wanted to follow up on my application."),
                ("Hey, quick question, are you still selling the car on Saturday?",
                 "Hey,\n\nQuick question, are you still selling the car on Saturday?"),
                ("Good morning. I'd like to move my appointment to next week. Thank you, Victor Reyes.",
                 "Good morning,\n\nI'd like to move my appointment to next week.\n\nThank you,\n"
                 "Victor Reyes")):
            self.assertEqual(flow._lay_out(said, mail=True), typed)
            self.assertNotIn("\n", flow._lay_out(said, mail=False))

    def test_a_short_reply_stays_on_one_line(self):
        for text in ("Hello, thanks.", "Hi, sounds good to me.", "Hey, no problem.",
                     "Hey, hey, hey, slow down and tell me what happened.",
                     "Hello, hello, can you hear me now or not?"):
            self.assertEqual(flow._lay_out(text, mail=True), text)


class NumberShapeTests(unittest.TestCase):
    def _typed(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow.tidy_numbers(said), typed)
                self.assertEqual(flow.tidy_numbers(typed), typed)

    def test_days_of_the_month(self):
        self._typed(("Setup opens at 7am on the twelfth, so plan ahead.",
                     "Setup opens at 7am on the 12th, so plan ahead."),
                    ("The deadline is noon on the thirty-first.", "The deadline is noon on the 31st."),
                    ("We married on the twenty-first, and it rained.",
                     "We married on the 21st, and it rained."),
                    ("It's due on the first.", "It's due on the 1st."),
                    ("We leave on the third.", "We leave on the 3rd."))
        for text in ("Meet me on the first floor.", "On the second try it worked.",
                     "It's on the eleventh floor.", "Happy Fourth of July!",
                     "He came in from the third base side.", "It's getting hotter by the second.",
                     "Every step builds on the first.", "The second one is different from the first.",
                     "We passed on the first, but the second one looks good.",
                     "The elevator stops on the thirteenth and fourteenth floors.",
                     # Never one of two:
                     "I'm off from the tenth to the fifteenth.", "It happened on the second, not the first.",
                     "I get paid on the fifteenth and the thirtieth."):
            self.assertEqual(flow.tidy_numbers(text), text)

    def test_a_time_behind_from_and_to(self):
        self._typed(("She'd be in the evening group from 6 to 7.30.", "She'd be in the evening group from 6 to 7:30."),
                    ("We meet from 9 to 10.15.", "We meet from 9 to 10:15."))
        for text in ("Take between 2 and 2.15 milligrams.", "The pH should be between 7 and 7.40.",
                     "The price went from 6 to 7.30.", "It rose from 6 to 7.30.",
                     "The score moved from 6 to 7.30.", "The rate is between 6 and 7.30."):
            self.assertEqual(flow.tidy_numbers(text), text)

    def test_phone_numbers_and_codes(self):
        self._typed(("Call me at 555-213-880-7.", "Call me at 555-213-8807."),
                    ("The order number is a B seven seven three one.", "The order number is AB7731."),
                    ("Mom's flight number is United Twelve 08.", "Mom's flight number is United 1208."),
                    ("The confirmation code is Q X 4 7 R 2.", "The confirmation code is QX47R2."))
        for text in ("I have a number of questions.", "Call 555-213-88 for help.",
                     "My number is a mess.", "In this case a 50 50 split makes sense.",
                     "The order is a two three day wait.", "The serial number is a four five digit code.",
                     "The number I two three times called was wrong.",
                     "We need to order twenty 16-ounce cups.", "We have room for twenty 10-year-olds.",
                     "The range is 100-200-300 5 times over.", "The invoice is for ten 90 minute sessions."):
            self.assertEqual(flow.tidy_numbers(text), text)

    def test_a_currency_nobody_named_is_not_added(self):
        for text in ("We have 110 rooms at 169 a night.", "It costs 2,100 a month.",
                     "The rate limit is 100 per hour.", "I was at 180 a year ago."):
            self.assertEqual(flow.tidy_numbers(text), text)

    def test_a_correction_that_is_a_question_stays(self):
        for text in ("Was it the second or, sorry, the third?",):
            self.assertEqual(flow._resolve_corrections(text), text)
        self.assertEqual(flow._resolve_corrections("It was my second, or rather third, attempt."),
                         "It was my third attempt.")


class KnownNameTests(unittest.TestCase):
    def test_names_it_always_gets_wrong(self):
        for said, typed in (
                ("We host it on Versal with a Postgus database from Superbase.",
                 "We host it on Vercel with a Postgres database from Supabase."),
                ("Ask ChatGBT about Versal's pricing.", "Ask ChatGPT about Vercel's pricing."),
                ("Open cloud code and run the tests.", "Open Claude Code and run the tests."),
                ("We're moving the Fast API's settings.", "We're moving the FastAPI's settings."),
                ("Run cube control get pods.", "Run kubectl get pods."),
                ("The Quen models are on hugging face.", "The Qwen models are on Hugging Face."),
                ("A webhog handler for the idipotency key.",
                 "A webhook handler for the idempotency key.")):
            self.assertEqual(flow.basic_cleanup(said), typed)

    def test_words_that_only_look_like_them(self):
        for text in ("Deploy the cloud code tonight.", "The queen of England.",
                     "Our new cloud code is much cleaner.", "We run cloud code in two regions.",
                     "Did you get hub caps for the truck?", "It's a super base layer for skiing.",
                     "Type script into the search bar.", "Mr. Quen called about the lease.",
                     "Buy a pie torch for the kitchen.", "She answered with a hugging face and a heart.",
                     "The versal letters in the old book are red.", "Let's chat GPT later.",
                     "He drove a versatile van.", "The file is called versal.txt.",
                     "She stood on a super base of concrete.", "We need a fast API for this.",
                     "They only use open AI models.", "The cube control is hard to turn.",
                     "Send her the hugging face emoji.",
                     "Mail me at sam@versal.com."):
            self.assertEqual(flow.basic_cleanup(text), text)

    def test_a_taught_spelling_still_wins(self):
        from unittest import mock
        with mock.patch.object(flow, "load_corrections", return_value={"vercel": "Versal"}):
            out = flow.clean("The Versal chip is fast.", {**flow.DEFAULT_CONFIG, "cleanup": "basic"})
        self.assertEqual(str(out), "The Versal chip is fast.")


class GluedSentenceTests(unittest.TestCase):
    def test_the_space_the_engine_forgot(self):
        self.assertEqual(flow.basic_cleanup("I'm on the feature branch.how do I undo it?"),
                         "I'm on the feature branch. How do I undo it?")
        for text in ("Open the file main.the.txt now.", "Call promise.then in the handler.",
                     "Use numpy.where instead of the loop.",
                     "Go to example.com and look.", "It costs 3.50 a day."):
            self.assertEqual(flow.basic_cleanup(text), text)


class MarkBeforeSmallLetterTests(unittest.TestCase):
    def _look(self, said, text, likes):
        def weigh(sentences):
            return [[10.0 * (likes in t[:a] + o + t[b:]) for a, b, o in places]
                    for t, places in sentences]
        return flow._second_look(said, text, weigh)

    def test_a_new_sentence_a_comma_or_nothing(self):
        said = "It was a Friday night and I need a reply."
        text = "It was a Friday night. and I need a reply."
        for better in ("night. And I", "night, and I", "night and I"):
            self.assertEqual(self._look(said, text, better),
                             text.replace("night. and I", better))

    def test_marks_you_were_heard_to_make_stay(self):
        for text in ("Meet at 5 p.m. and bring it.", "It was dot com. like I said.",
                     "Ask Dr. smith about it."):
            self.assertEqual(flow._second_look(text, text, lambda s: [[0.0] * len(p) for _t, p in s]),
                             text)


if __name__ == "__main__":
    unittest.main()

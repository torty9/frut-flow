"""Lists behind a title that was said with a pause: "Agenda for Monday. Budget review, ..."."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class TitledListTests(unittest.TestCase):
    def _lists(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow._lay_out(said), typed)
                self.assertEqual(flow._lay_out(typed), typed)

    def test_the_title_ends_with_a_period_or_a_comma(self):
        plan = ("Study plan for the exam:\n- Review the basics\n- Redo the practice test\n- Make flashcards\n"
                "- Schedule the real exam")
        self._lists(
            ("Study plan for the exam. Review the basics, redo the practice test, make flashcards, and "
             "schedule the real exam.", plan),
            ("Study plan for the exam, review the basics, redo the practice test, make flashcards, and "
             "schedule the real exam.", plan),
            ("Study plan for the exam. Review the basics. Redo the practice test. Make flashcards. And "
             "schedule the real exam.", plan),
            ("Agenda for Monday. Budget review, hiring update, office move, and open questions.",
             "Agenda for Monday:\n- Budget review\n- Hiring update\n- Office move\n- Open questions"),
            ("Packing list for Denver. We still need a warm jacket, hiking boots, and gloves. Call me.",
             "Packing list for Denver. We still need:\n- A warm jacket\n- Hiking boots\n- Gloves\n\nCall me."),
            ("Steps to reproduce. Open the app. Click on Settings. Toggle dark mode. The app crashes.",
             "Steps to reproduce:\n1. Open the app\n2. Click on Settings\n3. Toggle dark mode\n\nThe app crashes."))

    def test_the_verb_may_be_any_word_behind_a_title(self):
        self._lists(("Steps for the release. Freeze the branch. Run the tests. Build the installer.",
                     "Steps for the release:\n1. Freeze the branch\n2. Run the tests\n3. Build the installer"),
                    ("Ideas for Dad's birthday. A fishing trip, a new grill, or tickets to the game.",
                     "Ideas for Dad's birthday:\n- A fishing trip\n- A new grill\n- Tickets to the game"),
                    ("Topics for Thursday. The new page, the backlog, and who covers the holidays.",
                     "Topics for Thursday:\n- The new page\n- The backlog\n- Who covers the holidays"),
                    ("Decisions from today. We keep the logo. We drop the blog. And we launch in June.",
                     "Decisions from today:\n- We keep the logo\n- We drop the blog\n- We launch in June"))
        for text in ("Shopping for shoes. Boring. Expensive. Loud.",
                     "Bugs in the kitchen. Ants, roaches, and who knows what else is in there.",
                     "Notes from Tom. Nothing new. Everything as before. Call him if you need more.",
                     "Tools for the job. I have a hammer, a saw, and a drill in the truck, so don't bring any.",
                     "My notes on the draft. Overall I like it. The intro drags a bit. The ending is strong."):
            self.assertEqual(flow._lay_out(text), text)

    def test_a_number_behind_a_noun_that_takes_one(self):
        self._lists(("Three lessons from building a product this year. One your first users teach you more than a "
                     "survey. Two, speed beats planning. Three, nobody cares about your tech stack.",
                     "Three lessons from building a product this year:\n1. Your first users teach you more than a "
                     "survey\n2. Speed beats planning\n3. Nobody cares about your tech stack"))
        for text in ("We are in year one. Two people left. Three stayed.",
                     "It was a hard year. One of us left. Two of us stayed. Three came back.",
                     "Read page one. Two pictures are missing there. Three are blurry."):
            self.assertEqual(flow._lay_out(text), text)

    def test_whose_day(self):
        self._lists(("Today's tasks. Laundry, dishes, and the tax return.",
                     "Today's tasks:\n- Laundry\n- Dishes\n- The tax return"),
                    ("Tomorrow's agenda: budget review, hiring update, and open questions.",
                     "Tomorrow's agenda:\n- Budget review\n- Hiring update\n- Open questions"),
                    ("Monday's schedule. Dentist at nine, lunch with Tom, and the parent meeting at six.",
                     "Monday's schedule:\n- Dentist at nine\n- Lunch with Tom\n- The parent meeting at six"),
                    ("Supplies. Tape, boxes, and a marker.", "Supplies:\n- Tape\n- Boxes\n- A marker"))
        for text in ("Today's plan. We meet at nine, eat at noon, and leave at five.",
                     "Goals. Everybody needs them, nobody writes them down, and most people forget them.",
                     "Two goals. Tom, Mike, and Sarah went wild.",
                     "Today's schedule. Busy, busy, and more busy.",
                     "Tonight's menu is great. Salmon, potatoes, and cake, all homemade."):
            self.assertEqual(flow._lay_out(text), text)

    def test_questions_for_somebody(self):
        self._lists(("Questions for the landlord. Is the heating included? When can we move in? Who pays for "
                     "repairs? Thanks.", "Questions for the landlord:\n- Is the heating included?\n- When can we "
                     "move in?\n- Who pays for repairs?\n\nThanks."))
        for text in ("I have questions. Is the heating included? When can we move in? Who pays for repairs?",
                     "Questions about the move. Is Tom coming? He said he would.",
                     "Agenda for Monday. Is Tom coming? Who has the keys? When do we start?"):
            self.assertEqual(flow._lay_out(text), text)

    def test_what_comes_behind_the_last_thing(self):
        self._lists(("Stock check. We're down to 8 bags, 3 tins, and 2 cases of oat milk, reorder from Ridgeline Supply.",) * 2,
                    ("Stock check for the shop. We're down to 8 bags, 3 tins, and 2 cases of oat milk, reorder from "
                     "Ridgeline Supply.", "Stock check for the shop. We're down to:\n- 8 bags\n- 3 tins\n- 2 cases of "
                     "oat milk\n\nReorder from Ridgeline Supply."),
                    ("Packing for the cabin: wool socks, board games, and bug spray, even though it's cold.",
                     "Packing for the cabin:\n- Wool socks\n- Board games\n- Bug spray, even though it's cold"))

    def test_a_greeting_in_front_gets_its_line(self):
        self._lists(("Hi Tom. Agenda for Tuesday. Hiring plan, office lease, and the summer party.",
                     "Hi Tom,\n\nAgenda for Tuesday:\n- Hiring plan\n- Office lease\n- The summer party"))

    def test_a_dash_between_the_points(self):
        self._lists(("Reminders for the game. Get there early - Parking fills up fast - oh, and bring cash. Thanks.",
                     "Reminders for the game:\n- Get there early\n- Parking fills up fast\n- Oh, and bring cash\n\n"
                     "Thanks."),
                    ("Packing list - socks - shoes - a warm hat.", "Packing list:\n- Socks\n- Shoes\n- A warm hat"))
        for text in ("Notes from the review. We met at noon. The numbers - all of them - look good - so far.",
                     "Notes from the review with Tom, last week - it was short - and fun - for once.",
                     "The plan for the week - as far as I know - is still open."):
            self.assertEqual(flow._lay_out(text), text)

    def test_behind_a_colon_as_before(self):
        self._lists(("Our options: sell it for 12,500, keep it, or rent it out.",
                     "Our options:\n- Sell it for 12,500\n- Keep it\n- Rent it out"))

    def test_what_i_need(self):
        want = ":\n- Call the bank\n- Pay the rent\n- Email Dana"
        self._lists(("Things I need to do today. Call the bank, pay the rent, and email Dana.",
                     "Things I need to do today" + want),
                    ("What we have to finish before Friday, call the bank, pay the rent, and email Dana.",
                     "What we have to finish before Friday" + want))
        for text in ("What I need is time, money, and sleep.", "What we have, honestly, is a mess, a deadline, and no plan.",
                     "Things we need to talk about. The budget is over, the client is mad, and Tom quit."):
            self.assertEqual(flow._lay_out(text), text)

    def test_a_remark_belongs_to_the_step_before_it(self):
        self._lists((
            "Passport plan before the trip. Find the old ones first. I think they're in the safe. Then get new "
            "photos. Fill out the forms, and mail everything with a check. And set a reminder.",
            "Passport plan before the trip:\n- Find the old ones first. I think they're in the safe.\n- Then get "
            "new photos.\n- Fill out the forms.\n- Mail everything with a check.\n- Set a reminder."))

    def test_action_items_in_the_middle_of_a_text(self):
        self._lists((
            "Travel was on target. Action items. Raj pulls the report by Friday. I write up the request. And we "
            "meet again on November 12th. Everyone liked the new template.",
            "Travel was on target.\n\nAction items:\n- Raj pulls the report by Friday\n- I write up the request\n"
            "- We meet again on November 12th\n\nEveryone liked the new template."))

    def test_action_items_first(self):
        self._lists((
            "Total impact was 41 minutes. Action items first, add a check to the pipeline. Second, require "
            "notifications. Third, add a smoke test.",
            "Total impact was 41 minutes. Action items:\n1. Add a check to the pipeline\n2. Require notifications\n"
            "3. Add a smoke test"))

    def test_sentences_stay_sentences(self):
        for text in ("Buy groceries for dinner, call the plumber, pay the rent, and wash the car.",
                     "Send reminders to Sarah, Mike, Tom, and Lisa.", "Great ideas. Simple, clean, and easy to build.",
                     "Great plan. See you at 7, bring wine, and don't be late.",
                     "Plan to leave at nine. Pack snacks, charge the camera, and fill the tank.",
                     "Plan for delays, leave early, charge your phone, and bring water.",
                     "Buy groceries. Call the plumber, pay the rent, and wash the car.",
                     "Gifts for the kids. Buy something small, wrap it, and hide it in the closet.",
                     "Plan for Saturday, June 6, brunch at ten, museum at noon, and dinner at seven.",
                     "Ideas for birthdays, weddings, graduations, and holidays.",
                     "The supplies for the trip, the tent, the stove, and the cooler all fit in the trunk.",
                     "Check the schedule for Monday, call Tom, book the room, and send the invite.",
                     "Plan for tonight. We have dinner at six, watch the game, and go home.",
                     "Highlights from the trip. We saw the canyon, ate amazing food, and met new people.",
                     "Tasks for Monday. Can you call Tom, email Sarah, and book the room?",
                     "Agenda for Monday. We start at nine. Tom talks about the budget. Lunch is at noon.",
                     "Next steps. I think we should wait.", "Plan for the day. Get up early. Then we'll see."):
            with self.subTest(said=text):
                self.assertEqual(flow._lay_out(text), text)

    def test_a_list_without_any_mark_waits_until_the_marks_are_set(self):
        said = ("here is what we did first we cut the roadmap in half second we met every week third we called our "
                "customers the result was more revenue and three new customers and a team that felt energized instead "
                "of exhausted and the lesson is that sometimes you have to slow down and simplify before you can "
                "speed up again and that is what we will do next year too")
        self.assertEqual(flow._lay_out(said), said)
        self.assertIn("\n3. We called our customers\n\nThe result", flow._lay_out(
            "Here is what we did. First we cut the roadmap in half, second we met every week, third we called our "
            "customers. The result was more revenue."))


class WholeCountTests(unittest.TestCase):
    """A count without a gap is a list, even if a number or two has a mark on one side only."""

    def _lists(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow._lay_out(said), typed)

    def test_the_count_proves_its_weak_numbers(self):
        self._lists(
            ("Seven lessons from this year. One. Your first users matter most. Two, speed beats planning every single "
             "time three, nobody cares about your tech stack. Four. Charge more. Five. Take a week off. Six, hire "
             "people who disagree with you. Seven write down your decisions.",
             "Seven lessons from this year:\n1. Your first users matter most\n2. Speed beats planning every single "
             "time\n3. Nobody cares about your tech stack\n4. Charge more\n5. Take a week off\n6. Hire people who "
             "disagree with you\n7. Write down your decisions"),
            ("Here is my plan. One, we call the vendor. Two, we ask for a discount three, we compare the offers. Four, "
             "we decide on Friday.",
             "Here is my plan:\n1. We call the vendor\n2. We ask for a discount\n3. We compare the offers\n4. We "
             "decide on Friday"),
            ("I have five questions. One, who pays. Two, when do we start three, where do we meet. Four, who brings "
             "the speakers. Five, how do we get home.",
             "I have five questions:\n1. Who pays\n2. When do we start\n3. Where do we meet\n4. Who brings the "
             "speakers\n5. How do we get home"),
            ("Four things about the trip. First, we leave at six. Second, everybody brings a sleeping bag third, "
             "there is no shower. Fourth, dogs are welcome.",
             "Four things about the trip:\n1. We leave at six\n2. Everybody brings a sleeping bag\n3. There is no "
             "shower\n4. Dogs are welcome"))

    def test_three_are_enough_if_you_announced_three(self):
        self._lists(("Three things. One, the heating is broken two, the window doesn't close. Three, the door squeaks.",
                     "Three things:\n1. The heating is broken\n2. The window doesn't close\n3. The door squeaks"),
                    ("There it is. One, the heating is broken two, the window doesn't close. Three, the door squeaks.",
                     ) * 2)

    def test_no_half_lists(self):
        self._lists(("There are six rules. One, be on time. Two, bring your own cup. To be honest, I forgot the "
                     "third. Four, no phones. Five, be nice. Six, have fun.",) * 2,
                    ("Five notes. One, the lamp is too bright. Two, the desk is fine three, the chair squeaks three, "
                     "the shelf leans. Four, the rug is new. Five, the door sticks.",) * 2,        # which "three"?
                    # What has nothing to do with the count does no harm.
                    ("Two things. One, the lease is up in May. Two, the keys are with Tom. Four days are enough. "
                     "Five. That's my guess.",
                     "Two things:\n1. The lease is up in May\n2. The keys are with Tom\n\nFour days are enough. "
                     "Five. That's my guess."),
                    ("Number one, call the bank. Number two, call Ann. Four, five people will be there.",
                     "1. Call the bank\n2. Call Ann\n\nFour, five people will be there."),
                    ("First, call the bank. Second, call Ann. Third, book the room. We meet on the fifth, I think.",
                     "1. Call the bank\n2. Call Ann\n3. Book the room\n\nWe meet on the fifth, I think."))

    def test_numbers_in_a_sentence(self):
        for said in ("I have one, two, maybe three, four at most.",
                     "At one time three people were waiting outside, and two of them left.",
                     "One, two, three, four, five, six, seven, testing.",
                     "My number is five five five, one two three, four five six seven.",
                     "It's one of the four five star reviews we got this week.",
                     "Room one is free, room two is taken, room three, I'm not sure, and room four is free.",
                     "Player one starts, player two waits, player three, you're out, player four, go.",
                     "One was fine. Two was better. Three, the last one, was the best. Four was too much.",
                     "Give me one, take two, leave three, and keep four for later.",
                     "We have one car. Two would be better. Three, no way. Four is silly.",
                     "She came first, he came second, I came third, and you came fourth.",
                     "There's one in the kitchen, two in the bath, three, I think, in the garage, and four outside."):
            with self.subTest(said=said):
                self.assertEqual(flow._lay_out(said), said)
        self._lists(("Three things. One, take the bus three, it's faster. Two, bring cash. Three, call me.",
                     "Three things:\n1. Take the bus three, it's faster\n2. Bring cash\n3. Call me"),
                    ("Three things. One, milk. Two, bread, but buy three, they're cheap. And then call Tom.",
                     "Three things:\n1. Milk\n2. Bread, but buy three, they're cheap\n\nAnd then call Tom."))


class ParagraphTests(unittest.TestCase):
    def test_a_heading_stays_with_its_text(self):
        text = ("Set up the laptop and sign in to all the accounts you were given on the first morning. Then have "
                "lunch with the team in the big kitchen on the second floor. Day 3. Pair with your buddy on a small "
                "starter task and get familiar with the code base and with the way we deploy it. Ask for help early.")
        for pause in ((["3"], ["pair", "with"]),):
            self.assertFalse(any(p.endswith("Day 3.") for p in flow._paragraphs(text, (pause,))))
        # "But yeah." is none.
        text = ("I want the page to look like the one we made for the bakery last summer, with the big photo and "
                "the short lines of text. Keep it simple and friendly, nobody reads long sentences on a phone. But "
                "yeah. Also, there will be a second page for the prices, and it should have a table with three "
                "columns and a button under each of them. Put the smallest one on the left.")
        self.assertEqual([p.split()[0] for p in flow._paragraphs(text)], ["I", "Also,"])
        self.assertEqual([p.split()[0] for p in flow._paragraphs(text.replace("But yeah.", "Part 2."))], ["I", "Part"])


if __name__ == "__main__":
    unittest.main()

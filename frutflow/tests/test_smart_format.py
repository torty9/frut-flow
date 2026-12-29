"""Smart formatting: lists, paragraphs, email shape, spoken corrections, numbers.

The inputs are what the Parakeet speech model really writes when somebody says
these things (measured with `say`), not what one would expect it to write: a
spoken list comes out as "One, milk, two, eggs", "1 fix it 2 ship it", "Number 1.
Check the logs." and more."""
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "fuzzy_correct": False,
         "learn_vocab": False}


def typed(text, *, undo=True, **context):
    with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
        return str(flow.clean(text, BASIC, context, undo=undo))


class ListTests(unittest.TestCase):
    GROCERIES = "I need three things from the store:\n1. Milk\n2. Eggs\n3. Bread"

    def check(self, cases):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)

    def test_every_way_the_engine_writes_a_counted_list(self):
        self.check((
            ("I need three things from the store. One, milk, two, eggs, three, bread.",
             self.GROCERIES),
            ("I need three things from the store. One, milk. Two, eggs. Three, bread.",
             self.GROCERIES),
            ("I need three things from the store. 1. Milk. 2. Eggs. 3. Bread.", self.GROCERIES),
            ("There are a few things to do 1 fix the button 2 make the text bigger 3 push it "
             "to GitHub.",
             "There are a few things to do:\n1. Fix the button\n2. Make the text bigger\n"
             "3. Push it to GitHub"),
            ("There are a few things to do: 1. Fix the button, 2 make the text bigger, 3. Push "
             "it.",
             "There are a few things to do:\n1. Fix the button\n2. Make the text bigger\n"
             "3. Push it"),
            ("The options are 1 keep it 2 sell it or 3 give it away.",
             "The options are:\n1. Keep it\n2. Sell it\n3. Give it away"),
            ("The agenda is 1 intro 2 budget review 3 hiring 4 questions.",
             "The agenda is:\n1. Intro\n2. Budget review\n3. Hiring\n4. Questions"),
            ("For the sandwiches, we need 1. Ham and cheese, 2. Salt and pepper, 3. Chips.",
             "For the sandwiches, we need:\n1. Ham and cheese\n2. Salt and pepper\n3. Chips"),
            ("1. Two buttons are missing. 2. The menu is broken. 3. One of the links is dead.",
             "1. Two buttons are missing\n2. The menu is broken\n3. One of the links is dead"),
        ))

    def test_numbers_and_steps_with_a_name(self):
        self.check((
            ("Number 1. Check the logs. Number 2. Restart the server.",
             "1. Check the logs\n2. Restart the server"),
            ("Number 1 check the logs number 2 restart the server number 3 tell the team.",
             "1. Check the logs\n2. Restart the server\n3. Tell the team"),
            ("These are the steps. Step 1 Download the file. Step 2 Open it. Step 3. Drag it "
             "over. That's it.",
             "These are the steps:\n1. Download the file\n2. Open it\n3. Drag it over\n\n"
             "That's it."),
            ("My top two priorities are number one getting the site live and number two hiring "
             "a designer.",
             "My top two priorities are:\n1. Getting the site live\n2. Hiring a designer"),
        ))

    def test_ordinals(self):
        want = "Here's what I need:\n1. Clean up the code\n2. Write the tests\n3. Deploy it"
        self.check((
            ("Here's what I need. First, clean up the code. Second, write the tests. Third, "
             "deploy it.", want),
            ("Here's what I need. First clean up the code, second write the tests, and finally, "
             "deploy it.", want),
            ("Firstly, we have no budget, secondly, we have no time, and thirdly, nobody wants "
             "this.", "1. We have no budget\n2. We have no time\n3. Nobody wants this"),
            ("There's two reasons. One, it's too expensive, and two, it takes way too long.",
             "There's two reasons:\n1. It's too expensive\n2. It takes way too long"),
        ))

    def test_letters_and_bullets(self):
        self.check((
            ("A. Use the old one. B. Buy a new one. C. Wait until January.",
             "A. Use the old one\nB. Buy a new one\nC. Wait until January"),
            ("Shopping list, bullet point milk, bullet point eggs, bullet point bread.",
             "Shopping list:\n- Milk\n- Eggs\n- Bread"),
            ("Bullet milk bullet eggs bullet bread.", "- Milk\n- Eggs\n- Bread"),
            ("Dash milk dash eggs dash bread.", "- Milk\n- Eggs\n- Bread"),
            ("Next item, the budget. Next item, the hiring plan.",
             "- The budget\n- The hiring plan"),
            ("Bullet point, call the bank.", "- Call the bank"),
            ("Here's the list: apples, oranges, two bananas, bread.",
             "Here's the list:\n- Apples\n- Oranges\n- Two bananas\n- Bread"),
        ))

    def test_a_two_heard_as_to(self):
        self.check((
            ("There are a few things I want you to do. One fix the button to make the text bigger "
             "three push it to GitHub.",
             "There are a few things I want you to do:\n1. Fix the button\n2. Make the text "
             "bigger\n3. Push it to GitHub"),
            # Two candidates, so nobody can say which one was the number.
            ("One go to get the milk to make a cake three call Tom.",) * 2,
            ("One of us has to go to the store.",) * 2,
        ))

    def test_lines_you_dictate_look_alike(self):
        self.check((
            ("New line milk, new line eggs, new line bread.", "Milk\nEggs\nBread"),
            ("Hey Mike, new line just checking in on the invoice.",
             "Hey Mike\nJust checking in on the invoice."),
        ))

    def test_odd_but_real(self):
        self.check((
            ("Bullet point: the left headlight is out. Next, bullet, the tires are bald.",
             "- The left headlight is out\n- The tires are bald"),
            ("Pros. Bullet point. It's close. Bullet point. There's a balcony. Cons. Bullet "
             "point. No elevator. Bullet point. The neighbor plays drums.",
             "Pros.\n- It's close\n- There's a balcony\n\nCons.\n- No elevator\n- The neighbor "
             "plays drums"),
            ("The page needs 1. our opening hours. 2. A photo of the door. 3. A phone number.",
             "The page needs:\n1. Our opening hours\n2. A photo of the door\n3. A phone number"),
            ("Colors for the nursery 1 yellow 2 mint 3 peach.",
             "Colors for the nursery:\n1. Yellow\n2. Mint\n3. Peach"),
            ("Tonight's orders are 1. 2 large pizzas, 2, 1 small salad, 3, 3 sodas.",
             "Tonight's orders are:\n1. 2 large pizzas\n2. 1 small salad\n3. 3 sodas"),
            ("Yes. One, call the bank. Two, pay the rent. Three, rest.",
             "Yes.\n1. Call the bank\n2. Pay the rent\n3. Rest"),
            ("Do the following one fix the button on the home page 2 make the text bigger and 3 "
             "push it.",
             "Do the following:\n1. Fix the button on the home page\n2. Make the text bigger\n"
             "3. Push it"),
        ))

    def test_what_follows_the_list_stands_on_its_own(self):
        self.assertEqual(
            typed("There are three things we still need. 1. The signed contract. 2. The logo "
                  "files. 3. Access to the website. Once we have those we can start."),
            "There are three things we still need:\n1. The signed contract\n2. The logo files\n"
            "3. Access to the website\n\nOnce we have those we can start.")

    def test_items_of_several_sentences_keep_their_periods(self):
        self.assertEqual(
            typed("1. The header is too big. 2. The footer overlaps. I think it's the padding. "
                  "3. The form doesn't send. Let me know when it's done."),
            "1. The header is too big.\n2. The footer overlaps. I think it's the padding.\n"
            "3. The form doesn't send.\n\nLet me know when it's done.")

    def test_questions_keep_their_mark_and_names_their_case(self):
        self.assertEqual(
            typed("I have two questions. One, when does it start? And two, how much is it?"),
            "I have two questions:\n1. When does it start?\n2. How much is it?")
        self.assertEqual(typed("Bullet point iPhone cable. Bullet point macOS update."),
                         "- iPhone cable\n- macOS update")

    def test_prose_stays_prose(self):
        for said in (
                "Press 1 for sales, 2 for support, or 3 for billing.",
                "We won 1, lost 2 and tied 3.",
                "I called at one, two people answered, and three hours later they called back.",
                "I'll be there at 1, 2 at the latest.",
                "I've been there one, two, maybe three times.",
                "We have one car, two bikes and three scooters.",
                "The kids are 1, 3 and 5 years old.",
                "1, 2, 3, testing.", "5, 4, 3, 2, 1, go.",
                "Turn to page 1, then 2, then 3.",
                "Take exit 1, then 2 blocks later turn right at street 3.",
                "Step 1 is always the hardest. After step 2 it gets easier.",
                "Number 1 is speed, number 2 is accuracy, number 3 is price.",
                "My number one goal is to finish this. My number two goal is to sleep.",
                "I'll take a number one with fries and a number two with a Coke.",
                "Chapter 1 was boring, chapter 2 was better, chapter 3 was amazing.",
                "One, I don't know. Maybe we should ask someone.",
                "One of my friends said two things matter, first the price and second the quality.",
                "First I want to say thank you. Second, I am sorry about the delay.",
                "First of all, thanks for coming. The second quarter was great.",
                "The first time I tried it, it crashed. The second time it worked.",
                "First, open the file. Then, copy the text. Finally, paste it in the email.",
                "He finished first, she finished second, and I came third.",
                "The bullet point feature is broken and the number one reason is speed.",
                "Option A is cheaper but option B is faster.",
                "I need to buy milk, eggs, bread, butter, and some coffee.",
                "Can you make a list of the groceries, milk, eggs, and like six apples?",
                "Here's the thing. I was tired, hungry, and mad.",
                "Press 1 if you want sales, 2 if you want support, 3 if you want a person.",
                "The meetings are 1 p.m., 2 p.m., and 3 p.m.",
                "On page 1 the title is wrong, on page 2 the image is missing, and on page 3 "
                "the link is dead.",
                "On page 1 click save, on page 2 click next, and on page 3 click done.",
                "At 1 call Bob, at 2 call Ann, at 3 call Joe.",
                "Table 1 the Smiths, table 2 the Halls, table 3 the Lees.",
                "We have 1 bedroom, 2 bedroom and 3 bedroom apartments.",
                "Next point I want to make is that we need more time.",
                "Bullet trains are fast.",
                "I need a dash of salt and a dash of pepper, then dash over to the store."):
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)

    def test_a_list_does_not_span_pages(self):
        filler = "We talked about the weather and the drive for quite a while. " * 40
        said = f"First, the budget is done. {filler}Second, the site is live. {filler}Third, we hire."
        self.assertNotIn("1. ", typed(said))


class ParagraphTests(unittest.TestCase):
    LONG = ("So I looked at the numbers from last week and they're honestly better than I "
            "expected. Sign-ups went up and the churn went down a little bit. Anyway, the other "
            "thing I wanted to talk about is the new website. I think the home page is too busy "
            "and we should cut half of the text. The pricing page is fine. Also, can you ask Dana "
            "about the video? She said she would send it on Monday but I haven't seen anything "
            "yet. If she can't do it, we should find someone else.")

    def test_long_prose_breaks_where_the_topic_changes(self):
        parts = typed(self.LONG).split("\n\n")
        self.assertEqual([p.split()[0] for p in parts], ["So", "Anyway,", "Also,"])
        self.assertEqual(" ".join(parts), self.LONG)       # nothing but breaks changed

    def test_short_dictations_stay_one_paragraph(self):
        said = ("The build is green again. I fixed the test that kept failing. Anyway, I'm off "
                "to lunch. See you later.")
        self.assertEqual(typed(said), said)

    def test_a_pause_places_the_break(self):
        firsts = "Painters Roofers Plumbers Drivers Welders Cooks Nurses Pilots".split()
        parts = [f"{who} came by early and left again before the evening got cold."
                 for who in firsts]
        text = " ".join(parts)
        for who in ("Drivers", "Welders"):
            pauses = ((["cold"], [who.lower(), "came"]),)
            starts = [p.split()[0] for p in flow._paragraphs(text, pauses)]
            self.assertIn(who, starts)
        self.assertNotEqual(flow._paragraphs(text, ((["cold"], ["drivers", "came"]),)),
                            flow._paragraphs(text, ((["cold"], ["welders", "came"]),)))

    def test_the_engine_reports_where_you_paused(self):
        def token(text, start):
            return mock.Mock(text=text, start=start)
        result = mock.Mock(sentences=[mock.Mock(tokens=[
            token(" We", 0.0), token(" ship", 0.3), token(".", 0.5), token(" An", 1.6),
            token("yway", 1.7), token(",", 1.9), token(" thanks", 2.0), token(".", 2.2),
            token(" Bye", 2.4), token(".", 2.5)])])
        text = "We ship. Anyway, thanks. Bye."
        out = flow.ParakeetTranscriber._with_pauses(
            mock.Mock(_PAUSE_SECONDS=0.8), text, result)
        self.assertEqual(out, text)
        self.assertEqual(out.pauses, ((["ship"], ["anyway", "thanks"]),))

    def test_abbreviations_end_no_sentence(self):
        self.assertEqual(flow._split_sentences("We meet at 9 a.m. on Monday. Mr. Hall comes too. "
                                               "It ends at 5 p.m. We eat after."),
                         ["We meet at 9 a.m. on Monday.", "Mr. Hall comes too.",
                          "It ends at 5 p.m.", "We eat after."])


class EmailTests(unittest.TestCase):
    def test_greeting_and_sign_off(self):
        want = ("Hi Sarah,\n\nThanks for the contract. Can you send the final version by "
                "Friday?\n\nThanks,\nTom")
        for said in ("Hi Sarah, thanks for the contract. Can you send the final version by "
                     "Friday? Thanks, Tom.",
                     "Hi, Sarah. Thanks for the contract. Can you send the final version by "
                     "Friday? Thanks, Tom."):
            self.assertEqual(typed(said), want)
        self.assertEqual(
            typed("Dear Mr. Johnson, I am writing to confirm our call on Monday at 10 a.m. "
                  "Please let me know if that still works. Best regards. Dana."),
            "Dear Mr. Johnson,\n\nI am writing to confirm our call on Monday at 10 a.m. Please "
            "let me know if that still works.\n\nBest regards,\nDana")

    def test_a_list_inside(self):
        self.assertEqual(
            typed("Hi team, we still need three things. One, the logo. Two, the text. Three, the "
                  "photos. Once we have those we can start. Thanks, Dana."),
            "Hi team,\n\nWe still need three things:\n1. The logo\n2. The text\n3. The photos\n\n"
            "Once we have those we can start.\n\nThanks,\nDana")

    def test_a_mail_app_needs_only_the_greeting(self):
        said = "Hey Mike, are you free tomorrow? I have a question about the invoice."
        self.assertEqual(typed(said), said)
        self.assertEqual(typed(said, bundle_id="com.apple.mail"),
                         "Hey Mike,\n\nAre you free tomorrow? I have a question about the "
                         "invoice.")
        self.assertIn("Hey Mike,\n\n", typed(said, bundle_id="com.google.Chrome",
                                             title="Inbox - Gmail"))

    def test_love_from_the_cabin(self):
        self.assertEqual(typed("Hi, Grace and Paul. We had a wonderful weekend. The keys are "
                               "under the pot. Love, Nina."),
                         "Hi Grace and Paul,\n\nWe had a wonderful weekend. The keys are under "
                         "the pot.\n\nLove,\nNina")

    def test_not_an_email(self):
        for said in ("Give my best regards to Sarah.", "Thanks for the update, Bob.",
                     "Hi, I was wondering if you're free. It won't take long.",
                     "Hey John, got it. That works for me. Thanks, John."):
            self.assertEqual(typed(said), said)


class CorrectionTests(unittest.TestCase):
    def test_you_get_what_you_landed_on(self):
        for said, want in (
                ("Let's meet at 2, actually 3.", "Let's meet at 3."),
                ("Let's meet at 2. Actually 3.", "Let's meet at 3."),
                ("Send it on Thursday, no wait, Friday.", "Send it on Friday."),
                ("Let's do lunch on Tuesday, sorry, I mean Wednesday, at 1.",
                 "Let's do lunch on Wednesday at 1."),
                ("The total is $400, no, $500.", "The total is $500."),
                ("The total is $400, no, 500.", "The total is $500."),
                ("Meet me at 3, wait no, 4.30, at the office.", "Meet me at 4:30 at the office."),
                ("It's due on the 5th, actually the 6th of March.", "It's due on the 6th of March."),
                ("Book a table for 4, sorry, 5 people at 7 p.m.",
                 "Book a table for 5 people at 7 p.m."),
                ("We leave on the third, I mean the fourth of May.", "We leave on the 4th of May."),
                ("It's due on the twelfth, sorry, the thirteenth.", "It's due on the 13th."),
                ("Can you tell Mark, I mean Mike, that the call moved?",
                 "Can you tell Mike that the call moved?"),
                ("I think we should, I think we should go with the blue one.",
                 "I think we should go with the blue one."),
                ("Move the call to 10.30. Scratch that. 11.30.", "Move the call to 11:30."),
                ("Let's meet at 4, actually make it 5.", "Let's meet at 5."),
                ("Let's meet at 4, wait, 5.", "Let's meet at 5."),
                ("They want 20%, no wait, 25% of the deal.", "They want 25% of the deal."),
                ("I ran four miles, wait, five miles, before breakfast.",
                 "I ran five miles before breakfast."),
                ("Put them at table 9, no sorry, table 11.", "Put them at table 11."),
                ("So we need to, we need to move the date.", "So we need to move the date."),
                ("Send it to the marketing team, scratch that, send it to sales.",
                 "Send it to sales.")):
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)

    def test_what_only_sounds_like_a_correction_stays(self):
        for said in ("I don't think it's Tuesday, I mean it could be, but Friday sounds better.",
                     "It's not Tuesday, actually Wednesday.",
                     "I actually like it, actually, three people said so.",
                     "We met at 2. Actually 3 people came.",
                     "We sold two, actually three people called about the last one.",
                     "I love you, I love you, I love you.",
                     "Heat the oven to 350, wait 20 minutes, then put it in.",
                     "The title says 2025, make it 2026.",
                     "That's a good one, actually one of the best.",
                     "Remind me on Monday, sorry, Tuesday is a holiday.",
                     "I'll be there Tuesday, actually Wednesday too.",
                     "When I say 10, I mean 10, not 15.",
                     "Whatever it was, it was loud.",
                     "If you can, you can bring a friend."):
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)

    def test_a_recording_keeps_every_word(self):
        said = "Let's meet at 2, actually 3."
        self.assertEqual(str(flow.clean(said, BASIC, {}, record=True)), said)

    def test_history_can_show_what_you_said(self):
        out = flow.clean("Let's meet at 2, actually 3.", BASIC, {})
        self.assertTrue(out.corrected)
        self.assertEqual(out.verbatim, "Let's meet at 2, actually 3.")
        self.assertFalse(flow.clean("Let's meet at 3.", BASIC, {}).corrected)


class WhereItLandsTests(unittest.TestCase):
    LIST = "One, milk, two, eggs, three, bread."

    def test_one_line_places_get_one_line(self):
        for context in ({"bundle_id": "com.microsoft.Excel"}, {"title": "Costs - Google Sheets"},
                        {"one_line": True}):
            self.assertEqual(typed(self.LIST, **context), self.LIST)
            self.assertNotIn("ullet", typed("Dash milk, dash eggs, dash bread.", **context))

    def test_it_can_be_switched_off(self):
        for cfg in ({**BASIC, "smart_format": False}, {**BASIC, "cleanup": "none"},
                    {**BASIC, "language": "es"}):
            self.assertEqual(str(flow.clean(self.LIST, cfg, {})), self.LIST)

    def test_a_profile_can_switch_it_off_in_one_app(self):
        cfg = flow._normalize_config({"app_profiles": [
            {"app": "Terminal", "bundle_id": "com.apple.Terminal", "smart_format": False}]})
        self.assertFalse(flow.effective_config(cfg, "Terminal", "com.apple.Terminal")[0]
                         ["smart_format"])
        self.assertTrue(flow.effective_config(cfg, "Mail", "com.apple.mail")[0]["smart_format"])

    def test_a_list_starts_at_the_margin(self):
        self.assertEqual(flow._shape_for_insert("1. Milk\n2. Eggs", "verbatim", BASIC),
                         "1. Milk\n2. Eggs")
        self.assertEqual(flow._shape_for_insert("Hi Tom,\n\nYes.", "verbatim", BASIC),
                         "Hi Tom,\n\nYes.")
        self.assertEqual(flow._shape_for_insert("We need:\n1. Milk", "verbatim", BASIC),
                         " We need:\n1. Milk")

    def test_a_failure_types_the_words_plain(self):
        with mock.patch.object(flow, "_lay_out", side_effect=RuntimeError("boom")), \
                mock.patch("builtins.print"):
            self.assertEqual(typed(self.LIST), self.LIST)


class RepairGuardTests(unittest.TestCase):
    """What the small model may not do to a text, whatever it answers."""

    def repaired(self, src, answer, strength="full"):
        model = mock.Mock(takes_draft=False)
        model.generate_chat.return_value = answer
        cfg = {**BASIC, "local_repair_strength": strength}
        with mock.patch.object(flow, "_get_local_repairer", return_value=model), \
                mock.patch.object(flow, "distinctive_terms", return_value=[]), \
                mock.patch.object(flow, "_relevant_correction_examples", return_value=[]):
            out = flow.local_repair(src, cfg)
        self.messages = model.generate_chat.call_args[0][0]
        return out

    SRC = "We need three things:\n1. Call there office\n2. Send it\n3. Book a table\n\nThanks."

    def test_the_lines_stay(self):
        good = self.SRC.replace("there", "their")
        self.assertEqual(self.repaired(self.SRC, good), good)
        self.assertEqual(self.repaired(self.SRC, good.replace("\n", "  \n")), good)
        self.assertEqual(self.repaired(self.SRC, good.replace("Send it\n", "Send it.\n")), good)
        # Lines joined, a mark changed, a line added, a blank line gone: your lines
        # stay, and so does the one good fix.
        for bad in (good.replace("\n", " "), good.replace("2. ", "- "), good + "\nBye.",
                    good.replace("\n\n", "\n")):
            for strength in ("full", "light"):
                self.assertEqual(self.repaired(self.SRC, bad, strength), good)
        self.assertEqual(self.repaired(self.SRC, "Sure, here you go."), self.SRC)
        self.assertEqual(self.repaired("Tell there team we ship today and rest tomorrow.",
                                       "Tell their team we ship today\n\nand rest tomorrow."),
                         "Tell their team we ship today and rest tomorrow.")

    def test_only_a_text_with_lines_sees_the_line_examples(self):
        self.repaired(self.SRC, self.SRC)
        with_lines = len(self.messages)
        self.repaired("Call there office today please.", "Call their office today please.")
        self.assertEqual(with_lines - len(self.messages), len(flow._LOCAL_REPAIR_LINE_SHOTS))

    def test_no_new_facts(self):
        for src, bad in (
                ("The crew will be there on Monday at 7 with the truck.",
                 "The crew will be there on Monday at 7 p.m. with the truck."),
                ("There are like 40 wells within five miles of it.",
                 "There are at least 40 wells within five miles of it."),
                ("It has to be big enough for my dad to read.",
                 "It has to be big enough for your dad to read."),
                ("Send it to the marketing team and then call the sales office.",
                 "Send it to the sales team and then call the marketing office."),
                ("Can you send me the final version by Friday?",
                 "Can you please send me the final version by Friday?")):
            with self.subTest(bad=bad):
                self.assertEqual(self.repaired(src, bad), src)

    def test_a_refused_repair_still_gives_its_safe_fixes(self):
        self.assertEqual(
            self.repaired("Tell there team the crew comes at 7 on Monday.",
                          "Tell their team the crew comes at 7 p.m. on Monday."),
            "Tell their team the crew comes at 7 on Monday.")

    def test_a_split_half_day_is_joined_again(self):
        self.assertEqual(self.repaired("We meet at 3:30 p.m. on Monday.",
                                       "We meet at 3:30 p. m. on Monday."),
                         "We meet at 3:30 p.m. on Monday.")


class NeverMindTests(unittest.TestCase):
    def test_the_model_never_sees_what_you_took_back(self):
        seen = []
        cfg = {**BASIC, "cleanup": "local"}
        with mock.patch.object(flow, "local_repair",
                               side_effect=lambda text, *_a, **_k: seen.append(text) or text):
            out = flow.clean("Send it to the marketing team, scratch that, send it to sales.",
                             cfg, {}, undo=True)
        self.assertEqual((str(out), out.undone, seen), ("Send it to sales.", 0,
                                                        ["Send it to sales."]))

    def test_only_a_live_dictation_obeys_it(self):
        said = "Call the plumber. Never mind. Book the dentist."
        self.assertEqual(typed(said, undo=False), said)
        self.assertEqual(typed(said), "Book the dentist.")
        out = flow.clean("Never mind.", BASIC, {}, undo=True)
        self.assertEqual((str(out), out.undone), ("", 1))
        self.assertIsNone(flow.clean("Book the dentist.", BASIC, {}, undo=True).undone)

    def test_what_is_left_is_laid_out_too(self):
        out = flow.clean("Call the plumber. Scratch that. Two things. One, book the dentist. "
                         "Two, pay the rent.", BASIC, {}, undo=True)
        self.assertEqual(str(out), "Two things:\n1. Book the dentist\n2. Pay the rent")
        self.assertTrue(out.laid_out)


class PropertyTests(unittest.TestCase):
    TEXTS = (ParagraphTests.LONG, ListTests.GROCERIES,
             "Hi Sarah, thanks for the contract. We need two things. One, the logo. Two, the "
             "text. Thanks, Tom.",
             "Okay, so there are a couple of things. Number 1, fix the window. Number 2, look at "
             "the settings page because it feels slow. After that, let me know.")

    def test_formatting_twice_changes_nothing(self):
        for text in self.TEXTS:
            once = flow._add_paragraphs(flow._lay_out(text))
            self.assertEqual(flow._add_paragraphs(flow._lay_out(once)), once)

    def test_no_word_is_lost_or_added(self):
        spoken = set("one two number first second and".split())
        for text in self.TEXTS:
            out = flow._add_paragraphs(flow._lay_out(text))
            before = [w for w in flow._plain_words(text) if w not in spoken and not w.isdigit()]
            after = [w for w in flow._plain_words(out) if w not in spoken and not w.isdigit()]
            self.assertEqual(before, after)

    def test_it_takes_no_time(self):
        hostile = ("Ha" + "ha" * 400 + " that is funny. " + ParagraphTests.LONG,
                   "one two first 1. step number bullet point fix the and, " * 300,
                   "at 2, actually 3, no wait, " * 300, "list: " + "a, " * 3000,
                   "Hi " + "Ann Bob " * 1500, " " * 9000 + "one")
        for text in (ParagraphTests.LONG * 3, *hostile):
            start = time.perf_counter()
            flow._add_paragraphs(flow._lay_out(flow._resolve_corrections(text)))
            self.assertLess(time.perf_counter() - start, 3.0)        # (0.2 s alone)


if __name__ == "__main__":
    unittest.main()

"""Everyday sentences that only look like what the text rules are made for: "a new slash command",
"so, okay, let's meet at two, no, three", "hey, Kim. Slack is down." Each was spoiled once, most of
them where two rules that are right alone wanted the same place."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


def typed(said: str) -> str:
    """What the text rules alone make of it."""
    cfg = dict(flow.DEFAULT_CONFIG, cleanup="basic", learn_vocab=False)
    return str(flow.clean(said, cfg, {"app": "Notes", "bundle_id": "com.apple.Notes", "terms": []}, undo=True))


class EverydayTraps(unittest.TestCase):
    def _typed(self, *pairs):
        for said, want in pairs:
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)
                self.assertEqual(typed(want), want)             # twice changes nothing

    def _same(self, *texts):
        self._typed(*((t, t) for t in texts))

    def test_the_slash_itself(self):
        self._same("Create a new slash command for deploys.", "Is there a built-in slash command for that?",
                   "The new slash commands are in the docs.", "The trailing slash matters here.",
                   "Use a forward slash between the names.", "The extra slash caused a 404.",
                   "We saw the guitarist Slash play.", "The proposed budget slash hurts schools.")
        self._typed(("He's my boss slash mentor.", "He's my boss/mentor."),
                    ("Our first slash second quarter numbers are flat.", "Our first/second quarter numbers are flat."),
                    ("Add a time slash date column.", "Add a time/date column."),
                    ("Any questions slash concerns, let me know.", "Any questions/concerns, let me know."))

    def test_a_command_and_its_name(self):
        self._same("Create a slash command called slash deploy that takes one argument.",
                   "Every time I use the command slash compact it forgets the plan.",
                   "My skill slash caption is broken.", "I typed the word slash help.",
                   "Put it in a file called slash notes.", "After every task slash clear the chat.")
        self._typed(("The start slash stop button is broken.", "The start/stop button is broken."),
                    ("Add a light slash dark toggle.", "Add a light/dark toggle."))

    def test_an_okay_is_no_answer(self):
        self._typed(("So, okay, let's meet at two, no, three.", "So, okay, let's meet at three."),
                    ("Well, yeah, call Tom, no, Tim.", "Well, yeah, call Tim."),
                    ("Good idea, yes. Send it to Mark, no, Mike.", "Good idea, yes. Send it to Mike."),
                    ("He's not coming, no. We need two, no, three chairs.", "He's not coming, no. We need three chairs."),
                    ("Let's meet at two, no, three, okay?", "Let's meet at three, okay?"),
                    ("Let's do five, no, six, maybe.", "Let's do six, maybe."),
                    ("Set it to 20, no, 30, no, 40.", "Set it to 40."),
                    ("Call Tom, no, Tim, okay? And tell him we meet at two, no, three.",
                     "Call Tim, okay? And tell him we meet at three."))

    def test_an_answer_stays_one(self):
        self._typed(("One, yes. Two, no, three, I'd rather wait.", "1. Yes\n2. No\n3. I'd rather wait"),
                    ("One, yes, please. Two, no, three, I'd rather wait.", "1. Yes, please\n2. No\n3. I'd rather wait"),
                    ("Number one, yes. Number two, no, number three, I'm not sure.", "1. Yes\n2. No\n3. I'm not sure"))
        self._same("Yes for one, no for two.", "I'd say one, yes, two, no, three, I'm not sure.",
                   "I'd say one, no, two, no, three, yes.", "Monday, yes. Tuesday, no, Wednesday, only in the morning.")

    def test_a_name_behind_a_greeting(self):
        self._same("Hey, Marcus. Will called about the car.", "Hey, Kim. Slack is down.",
                   "Hi, Anna. Target is closed.", "Hi, Actually, I need to move our meeting.")
        self._typed(("Hey, guys, Slack is down again.", "Hey guys, Slack is down again."),
                    ("Hi, Tom, Will is asking for you.", "Hi Tom, Will is asking for you."),
                    ("Hey, Marcus. Will you be there?", "Hey Marcus, will you be there?"),
                    ("Hey, Tom. The car is ready.", "Hey Tom, the car is ready."),
                    ("Hey, Claude. Fix the tests.", "Hey Claude, fix the tests."),
                    ("Hi everyone. Couple reminders before the weekend.",
                     "Hi everyone, couple reminders before the weekend."))

    def test_a_sentence_begins_with_a_capital(self):
        self._typed(("That works. Sub agents are fine.", "That works. Subagents are fine."),
                    ("Is it done? Web hooks fire twice.", "Is it done? Webhooks fire twice."),
                    ("Keep the sub agents running.", "Keep the subagents running."),
                    ("Yes. Mac OS is updating.", "Yes. macOS is updating."))

    def test_said_twice_and_meant(self):
        self._same("He's a friend of a friend of mine.", "Step by step by step.")
        self._typed(("A lot of a lot of people came.", "A lot of people came."),
                    ("If if you want to.", "If you want to."))

    def test_praise_is_no_title(self):
        self._same("Great stuff in this PR. Clean, readable, and well tested.",
                   "Nice improvements to the page. Faster, cleaner, and easier to read.",
                   "Open questions. None so far. The budget is fine. Everyone is happy.")
        self._typed(("Ideas for the page. Make the title bigger, change the color, and remove the footer.",
                     "Ideas for the page:\n- Make the title bigger\n- Change the color\n- Remove the footer"))

    def test_numbers_next_to_other_words(self):
        self._same("We moved the office to 345 Main Street.", "For every one step forward we take two steps back.",
                   "For every one person who leaves, two more join.", "Every one page counts.",
                   "She had two slices and I three.", "It goes one two three one two three.", "We won six four six three.",
                   "On Friday the third and final round starts.", "Room twelve or thirty euros.")
        self._typed(("We moved the meeting to 315.", "We moved the meeting to 3:15."),
                    ("Every two week period is billed.", "Every two-week period is billed."),
                    ("Take I ninety five and I eighty.", "Take I-95 and I-80."),
                    ("Take Highway 71 and I thirty five to the airport.", "Take Highway 71 and I-35 to the airport."),
                    ("That's Bill four four one seven.", "That's Bill 4417."),
                    ("It costs ten or twenty euros.", "It costs €10 or €20."),
                    ("On Friday the third and on Monday the sixth.", "On Friday the 3rd and on Monday the 6th."))

    def test_mom_and_pop(self):
        self._same("We help mom and pop shops.", "Because mom guilt is real.")
        self._typed(("We flew with mom and dad to Denver.", "We flew with Mom and Dad to Denver."),
                    ("Tell mom I'm late.", "Tell Mom I'm late."))

    def test_a_sync_is_no_sink(self):
        # "We need a sync on Monday." became "a sink on Monday": the word people say at a computer stays.
        self.assertNotIn("sync", flow._SOUND_ALIKES)
        self.assertEqual(flow._SOUND_ALIKES["sink"], ["sync"])

    def test_a_new_sentence_stays_one(self):
        # The judge once made "She'll be back on Thursday and ask them to send the homework" and "The
        # office is closed on Friday, we're open until six" of these. Now it isn't even asked.
        for text in ("She'll be back on Thursday. And ask them to send the homework home.",
                     "The invoice is wrong. And please cancel the old one.",
                     "My flight lands at 10. And then pick me up at the airport.",
                     "The office is closed. On Friday, we're open until six.",
                     "I'm at home. When you're done, call me."):
            with self.subTest(text=text):
                self.assertEqual(flow._doubtful_marks(text, text), {})
        for text in ("I tried it. And it worked.", "Open the file. And make the title bigger.",
                     "I left early. Because I was tired.",
                     "While I was there. I saw your brother, and he looked tired."):
            with self.subTest(text=text):
                self.assertTrue(flow._doubtful_marks(text, text))

    def test_claude_and_its_neighbors(self):
        self._typed(("Is claude code faster than cursor?", "Is Claude Code faster than Cursor?"),
                    ("I use Claude code every day.", "I use Claude Code every day."),
                    ("Let claude code it.", "Let Claude code it."),
                    ("Can claude code this for me?", "Can Claude code this for me?"),
                    ("Delete the dot claude folder.", "Delete the .claude folder."),
                    ("Put that rule in claude dot md.", "Put that rule in CLAUDE.md."),
                    ("Build it with T T S and S T T.", "Build it with TTS and STT."))
        self._same("The box is smaller than a cursor.", "Use options B C D and E.")


if __name__ == "__main__":
    unittest.main()

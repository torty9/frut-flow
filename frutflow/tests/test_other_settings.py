"""What is switched off stays off: clean-up Off, smart formatting, "Corrects names", and languages other than English
get none of what was made for English with everything on. And what you say or taught yourself wins."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "learn_vocab": False}
OFF = {**BASIC, "cleanup": "none"}


def typed(text, cfg=BASIC, context=None, taught=None, **over):
    """What is typed, with `taught` as the only corrections there are."""
    with (tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()),
          mock.patch.object(flow, "CORRECTIONS_PATH", Path(d) / "corrections.json"),
          mock.patch.object(flow, "VOCAB_PATH", Path(d) / "vocab.json")):
        flow.CORRECTIONS_PATH.write_text(json.dumps(taught or {}), encoding="utf-8")
        return str(flow.clean(text, {**cfg, **over}, context or {}, undo=True))


class CleanUpOffTests(unittest.TestCase):
    def test_the_text_stays_as_it_was_heard(self):
        for said in ('He said "yes and then he left.', ", make a little app for that.", "Open cloud code, um, now.",
                     "Laura dot Jensen at gmail dot com", "Action items. Call Tom, email Sarah, and book the room.",
                     "Can you send me the file.", "I think that I that I like it."):
            self.assertEqual(typed(said, OFF), said)

    def test_with_clean_up_on_both_are_put_right(self):
        self.assertEqual(typed('He said "yes and then he left.'), "He said yes and then he left.")
        self.assertEqual(typed(", make a little app for that."), "Make a little app for that.")
        self.assertEqual(typed('It is 5\'10" tall.'), 'It is 5\'10" tall.')


class NamesTests(unittest.TestCase):
    SAID = ("We use superbase for it.", "Put it in the jupiter notebook.", "Open cloud code and run the tests.",
            "I use fruit flow every day.", "Clean up the code base.")

    def test_no_name_is_corrected_when_that_is_off(self):
        for said in self.SAID:
            self.assertNotEqual(typed(said), said)
            self.assertEqual(typed(said, fuzzy_correct=False), said)
        for said, want in (("My email is laura dot jensen at gmail dot com.", "My email is laura.jensen@gmail.com."),
                           ("She got a B plus on the test.", "She got a B+ on the test."),
                           ("Make it in three D.", "Make it in 3D.")):
            self.assertEqual(typed(said, fuzzy_correct=False), want)         # that is smart formatting

    def test_the_ear_is_not_asked_about_names_either(self):
        asked = []
        heard = flow.Transcript("I met Prius at the store idea.")
        heard.look = flow._Later(lambda: ((2, "Prius", None, lambda name: asked.append(name) or -9.0 * name.endswith("s")),
                                          (5, "store", "story", -0.5)))
        rep = types.SimpleNamespace(answers=None, weigh=lambda qs: [[12.0] * len(places) for _t, places in qs])
        with (mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep),
              mock.patch.object(flow, "local_repair", lambda text, *_a, **_k: text),
              mock.patch.object(flow, "distinctive_terms", lambda *_a, **_k: ["Priya"])):
            self.assertEqual(typed(heard, cleanup="local", fuzzy_correct=False), "I met Prius at the story idea.")
            self.assertEqual(asked, [])
            self.assertEqual(typed(heard, cleanup="local"), "I met Priya at the story idea.")
            heard.look = flow._Later(lambda: ((2, "Prius", None, lambda name: -9.0 * name.endswith("s")),))
            screen = {"terms": ["Prius"]}            # on the screen, but "Match names on screen" is off
            self.assertEqual(typed(heard, context=screen, cleanup="local", context_awareness=False),
                             "I met Priya at the store idea.")

    def test_what_you_taught_wins(self):
        for said, taught, want in (
                ("Open cloud code and run it.", {"cloud code": "Cloud Code"}, "Open Cloud Code and run it."),
                ("We use superbase for it.", {"superbase": "SuperBase"}, "We use SuperBase for it."),
                ("It is in the read me file.", {"read me file": "Read-Me"}, "It is in the Read-Me."),
                ("I use fruit flow every day.", {"fruit flow": "FruitFlow"}, "I use FruitFlow every day.")):
            self.assertEqual(typed(said, taught=taught), want)
        self.assertEqual(typed("Open cloud code and run it.", taught={"jon": "John"}), "Open Claude Code and run it.")

    def test_and_only_there(self):
        said = "Use cloud code for it. The web hook is broken, so ask R and D. It runs on post gres in cloud code."
        self.assertEqual(typed(said), "Use Claude Code for it. The webhook is broken, so ask R&D. "
                                      "It runs on Postgres in Claude Code.")
        self.assertEqual(typed(said, taught={"cloud code": "Cloud Code"}),
                         "Use Cloud Code for it. The webhook is broken, so ask R&D. It runs on Postgres in Cloud Code.")
        self.assertEqual(typed(said, taught={"post gres": "PG", "web hook": "hook"}),
                         "Use Claude Code for it. The hook is broken, so ask R&D. It runs on PG in Claude Code.")

    def test_a_number_in_it_stays_a_word_until_then(self):
        for said, taught, want in (
                ("Use the eleven labs API.", {"eleven labs": "ElevenLabs"}, "Use the ElevenLabs API."),
                ("We made it with eleven labs.", {"eleven labs": "ElevenLabs"}, "We made it with ElevenLabs."),
                ("We made it with eleven labs.", {"11 labs": "ElevenLabs"}, "We made it with ElevenLabs."),
                ("The GB ten is here.", {"gb ten": "GB10"}, "The GB10 is here."),
                ("I paid ten dollars to fifty cent.", {"fifty cent": "50 Cent"}, "I paid $10 to 50 Cent."),
                # But one word that is nothing but a number keeps no time from being written.
                ("We meet at four fifteen.", {"four": "for"}, "We meet at 4:15."),
                ("Use eleven labs at four fifteen.", {"four": "for", "eleven labs": "ElevenLabs"},
                 "Use ElevenLabs at 4:15.")):
            self.assertEqual(typed(said, taught=taught), want)

    def test_what_you_taught_wins_over_the_judge(self):
        rep = types.SimpleNamespace(              # it likes every other word better
            answers=None, weigh=lambda qs: [[12.0] * len(places) for _t, places in qs], takes_draft=True,
            generate_chat=lambda _messages, draft=None, **_k: draft)
        with (mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep),
              mock.patch.object(flow, "_LOCAL_REPAIRER", rep)):
            for said, other, taught, want in (
                    ("Please review my dock today.", "my doc", {"dock": "Dock"}, "Please review my Dock today."),
                    ("We built it with view and types.", "with Vue", {"view": "VIEW"},
                     "We built it with VIEW and types."),
                    ("Commit it and push it to Maine.", "to main", {"maine": "Maine Office"},
                     "Commit it and push it to Maine Office.")):
                for strength in ("light", "full"):
                    if strength == "full" or other == "my doc":        # (Light leaves code words alone)
                        self.assertIn(other, typed(said, cleanup="local", local_repair_strength=strength))
                    self.assertEqual(typed(said, taught=taught, cleanup="local", local_repair_strength=strength), want)
            heard = flow.Transcript("Is the store open today?")
            heard.look = flow._Later(lambda: ((2, "store", "story", -0.1),))
            self.assertIn("the story open", typed(heard, cleanup="local"))
            heard.look = flow._Later(lambda: ((2, "store", "story", -0.1),))
            self.assertEqual(typed(heard, taught={"store": "Store"}, cleanup="local"), "Is the Store open today?")


class SmartFormattingOffTests(unittest.TestCase):
    def test_nothing_is_laid_out(self):
        for said in ("My email is laura dot jensen at gmail.com.", "Go to docs dot acme.io slash start.",
                     "It's in source slash components slash header.tsx.",
                     "Action items. Call Tom, email Sarah, and book the room.", "Can you send me the file.",
                     "Hey, Marcus. I've started on the report.", "I think that I that I like it.",
                     "Let's take a ten-minute break.", "Leave on the twenty third of June."):
            self.assertNotEqual(typed(said), said)
            self.assertEqual(typed(said, smart_format=False), said)
        for said in NamesTests.SAID:             # (the README lists them there, too)
            self.assertEqual(typed(said, smart_format=False), said)


class OwnMarksTests(unittest.TestCase):
    """Who says "period" gets a period, also behind words that ask something."""

    def test_a_mark_you_say_stays(self):
        for said, want in (("Can you send me the file period", "Can you send me the file."),
                           ("How are you period new line I am fine period", "How are you.\nI am fine."),
                           ("Would you like some coffee period I made it fresh period",
                            "Would you like some coffee. I made it fresh.")):
            self.assertEqual(typed(said), want)
        self.assertEqual(typed("Can you send me the file."), "Can you send me the file?")


class OtherLanguagesTests(unittest.TestCase):
    def test_a_german_quotation_keeps_its_end(self):
        said = 'Er sagte: „Ich komme später."'
        for over in (dict(language="de"), dict(language="auto"), dict(OFF, language="de")):
            self.assertEqual(typed(said, **over), said)

    def test_no_english_rule_acts(self):
        for lang, said in (("de", "Er, ich und die Kinder fahren am Samstag."), ("nl", "Er, ik bedoel daar."),
                           ("es", "Once personas vinieron a la cena."), ("fr", "Six ou sept personnes."),
                           ("it", "Ho sei mele."), ("pt", "Um, dois, três.")):
            self.assertEqual(typed(said, language=lang), said)

    def test_the_judge_leaves_what_may_be_another_language(self):
        asked = []

        def weigh(questions):                    # it likes every other word better
            asked.append(questions)
            return [[12.0] * len(places) for _text, places in questions]
        rep = types.SimpleNamespace(answers=None, weigh=weigh, takes_draft=True,
                                    generate_chat=lambda _messages, draft=None, **_k: draft)
        with (mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep),
              mock.patch.object(flow, "_LOCAL_REPAIRER", rep)):
            for said in ("Cereal con leche.", "Male, malissimo, terribile.", "Red social nueva."):
                heard = flow.Transcript(said)
                heard.look = flow._Later(lambda: ((0, "Cereal", "serious", -0.1),))
                self.assertEqual(typed(heard, cleanup="local", language="auto"), said)
            self.assertEqual(asked, [])
            self.assertEqual(typed("The cereal is on the table.", cleanup="local", language="auto"),
                             "The serial is on the table.")
            self.assertEqual(typed("Cereal con leche.", cleanup="local"), "Serial con leche.")


if __name__ == "__main__":
    unittest.main()

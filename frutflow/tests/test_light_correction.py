"""Tests for Light correction (cleanup "local" with local_repair_strength "light").

Light runs the same on-device model as Full, then keeps only the edits that
cannot change what was said. The model replies below are real Qwen2.5-1.5B
outputs captured while building the feature, so these pin what Light keeps of
the rewrites that model actually makes. No model is loaded here.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402  imported after adding the repository root

merge = flow._light_merge


class KeepsLightEditsTests(unittest.TestCase):
    def test_sound_alikes_are_fixed(self):
        self.assertEqual(
            merge("Their going to be here at five, so make sure your ready.",
                  "They're going to be here at five, so make sure you're ready."),
            "They're going to be here at five, so make sure you're ready.")

    def test_apostrophes_and_capitals_are_fixed(self):
        self.assertEqual(
            merge("i dont know if this is going to work but lets try it anyway",
                  "I don't know if this is going to work but let's try it anyway"),
            "I don't know if this is going to work but let's try it anyway")

    def test_grammar_agreement_and_punctuation_are_fixed(self):
        self.assertEqual(
            merge("The results was better than we expected so the team is pretty "
                  "happy about it.",
                  "The results were better than we expected, so the team is pretty "
                  "happy about it."),
            "The results were better than we expected, so the team is pretty happy "
            "about it.")

    def test_should_of_becomes_should_have(self):
        self.assertEqual(
            merge("We should of left earlier, the traffic was really bad.",
                  "We should have left earlier; the traffic was really bad."),
            "We should have left earlier; the traffic was really bad.")

    def test_irregular_past_tense_is_fixed(self):
        self.assertEqual(
            merge("me and him went to the store yesterday and we buyed a lot of stuff",
                  "Me and him went to the store yesterday and we bought a lot of stuff"),
            "Me and him went to the store yesterday and we bought a lot of stuff")

    def test_stuttered_repeat_is_dropped(self):
        self.assertEqual(
            merge("The the meeting got moved to Thursday.",
                  "The meeting got moved to Thursday."),
            "The meeting got moved to Thursday.")
        self.assertEqual(
            merge("I was thinking, I was thinking that we go.",
                  "I was thinking that we go."),
            "I was thinking that we go.")

    def test_spacing_and_hyphen_fixes_are_kept(self):
        self.assertEqual(merge("we did alot of follow up work",
                               "we did a lot of follow-up work"),
                         "we did a lot of follow-up work")

    def test_a_question_mark_the_model_adds_is_kept(self):
        self.assertEqual(
            merge("Can you send me the report and let me know if their are any "
                  "blockers.",
                  "Can you send me the report, and let me know if there are any "
                  "blockers?"),
            "Can you send me the report, and let me know if there are any blockers?")


class RefusesRewordingTests(unittest.TestCase):
    def test_a_dropped_word_comes_back(self):
        self.assertEqual(
            merge("So I was thinking that we could maybe go to the store later.",
                  "So I was thinking that we could go to the store later."),
            "So I was thinking that we could maybe go to the store later.")

    def test_an_added_word_is_refused(self):
        self.assertEqual(merge("What time is the standup tomorrow?",
                               "What time is the standup meeting tomorrow?"),
                         "What time is the standup tomorrow?")
        self.assertEqual(merge("Send me the report by end of day.",
                               "Send me the report by end of the day."),
                         "Send me the report by end of day.")

    def test_a_synonym_is_refused_but_the_grammar_fix_beside_it_is_kept(self):
        self.assertEqual(
            merge("He don't really care about what we think, he just does whatever "
                  "he want.",
                  "He doesn't really care about what we think; he just does what he "
                  "wants."),
            "He doesn't really care about what we think; he just does whatever he "
            "wants.")

    def test_a_reworded_phrase_is_refused(self):
        self.assertEqual(
            merge("Less people are using the app on weekends then on weekdays.",
                  "Fewer people are using the app on weekends compared to weekdays."),
            "Less people are using the app on weekends then on weekdays.")

    def test_seams_take_your_punctuation_and_casing(self):
        # The model split the sentence where it dropped "and"; with "and" back,
        # the period and capital it made for that split must go too.
        self.assertEqual(merge("I went to the store and then we went home.",
                               "I went to the store. Then we went home."),
                         "I went to the store and then we went home.")

    def test_an_answer_types_your_words(self):
        self.assertEqual(merge("What time is the standup tomorrow?",
                               "The standup is at 10 am."),
                         "What time is the standup tomorrow?")
        self.assertEqual(merge("Write me a poem about the ocean.",
                               "Waves roll in under a silver moon."),
                         "Write me a poem about the ocean.")

    def test_numbers_are_never_respelled(self):
        self.assertEqual(merge("Meet me at five.", "Meet me at 5."),
                         "Meet me at five.")

    def test_unrelated_words_are_not_swapped(self):
        self.assertFalse(flow._light_word_ok("think", "thank"))
        self.assertFalse(flow._light_word_ok("on", "ones"))
        self.assertFalse(flow._light_word_ok("not", "now"))
        self.assertTrue(flow._light_word_ok("want", "wants"))
        self.assertTrue(flow._light_word_ok("stop", "stopped"))
        self.assertTrue(flow._light_word_ok("try", "tried"))


class FormattingTests(unittest.TestCase):
    def test_question_mark_is_never_lost(self):
        self.assertEqual(merge("Are you free tomorrow?", "Are you free tomorrow."),
                         "Are you free tomorrow?")

    def test_mixed_case_names_keep_their_casing(self):
        self.assertEqual(merge("I pushed it to GitHub today",
                               "I pushed it to Github today"),
                         "I pushed it to GitHub today")

    def test_line_breaks_survive(self):
        self.assertEqual(merge("Hi Anna,\n\nthe the draft is ready",
                               "Hi Anna, the draft is ready."),
                         "Hi Anna,\n\nthe draft is ready")

    def test_no_closing_period_is_added(self):
        self.assertEqual(merge("sounds good see you then",
                               "Sounds good, see you then."),
                         "Sounds good, see you then")

    def test_empty_model_reply_keeps_your_words(self):
        self.assertEqual(merge("Keep this exactly.", ""), "Keep this exactly.")


class LocalRepairWiringTests(unittest.TestCase):
    SRC = "So I was thinking that we could maybe go to the store later."
    REPLY = "So I was thinking that we could go to the store later."

    def setUp(self):
        for name, kwargs in (("distinctive_terms", {"return_value": []}),
                             ("load_correction_examples", {"return_value": {}})):
            p = mock.patch.object(flow, name, **kwargs)
            p.start()
            self.addCleanup(p.stop)

    def run_repair(self, **over):
        class Fake:
            def generate_chat(_self, messages, *, max_tokens, temp,
                              cache_key="repair"):
                return self.REPLY
        cfg = {**flow.DEFAULT_CONFIG, "cleanup": "local", **over}
        with mock.patch.object(flow, "_get_local_repairer", return_value=Fake()):
            return flow.local_repair(self.SRC, cfg)

    def test_full_is_the_default_and_keeps_your_words_too(self):
        self.assertEqual(flow.DEFAULT_CONFIG["local_repair_strength"], "full")
        self.assertEqual(self.run_repair(), self.SRC)

    def test_light_puts_the_dropped_word_back(self):
        self.assertEqual(self.run_repair(local_repair_strength="light"), self.SRC)

    def test_unknown_strength_is_reset_to_full(self):
        cfg = flow._normalize_config({**flow.DEFAULT_CONFIG,
                                      "local_repair_strength": "extreme"})
        self.assertEqual(cfg["local_repair_strength"], "full")
        cfg = flow._normalize_config({**flow.DEFAULT_CONFIG,
                                      "local_repair_strength": "Light"})
        self.assertEqual(cfg["local_repair_strength"], "light")


class OtherLanguagesTests(unittest.TestCase):
    """In English an accent the model puts on a name is its own idea. In Spanish or German it
    makes another word of it ("si", "sí"), and the speech model leaves it out now and then."""

    def _light(self, language, said, model):
        engine = mock.Mock(spec=["generate_chat"])
        engine.generate_chat.return_value = model
        with mock.patch.object(flow, "_get_local_repairer", return_value=engine), \
                mock.patch.object(flow, "distinctive_terms", return_value=[]), \
                mock.patch.object(flow, "load_correction_examples", return_value={}):
            return flow.local_repair(said, {**flow.DEFAULT_CONFIG, "language": language,
                                            "local_repair_strength": "light"}, {})

    def test_missing_accents_are_put_right(self):
        for language, said, right in (
                ("es", "No se si esta lista.", "No sé si está lista."),
                ("es", "Si, el viene mañana.", "Sí, él viene mañana."),
                ("es", "Dime que quieres comer.", "Dime qué quieres comer."),
                ("de", "Er ist großer als ich.", "Er ist größer als ich."),
                ("auto", "No se si esta lista.", "No sé si está lista.")):
            self.assertEqual(self._light(language, said, right), right)

    def test_english_names_stay_as_they_were_heard(self):
        self.assertEqual(self._light("en", "Ask Velasquez about it.", "Ask Velásquez about it."),
                         "Ask Velasquez about it.")


if __name__ == "__main__":
    unittest.main()

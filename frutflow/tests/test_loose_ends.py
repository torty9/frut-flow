"""Faults that only showed where two parts of the app meet: work that is done again when the key comes
up, memory that is kept although nobody asks for it, a rule that takes what another one needs."""
from __future__ import annotations

import gc
import json
import os
import sys
import tempfile
import time
import types
import unittest
import weakref
from pathlib import Path
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np  # noqa: E402

import flow  # noqa: E402
from tests import test_second_best as second_best  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "fuzzy_correct": False, "learn_vocab": False}


@unittest.skipIf(second_best._mx is None, "needs parakeet-mlx")
class NobodyAsksTests(unittest.TestCase):
    """The rivals of a transcript are worked out from what the GPU left behind, 1.4 MB for ten seconds.
    With "Clean up: Basic", in another language or for a file nobody ever asks for them."""

    def setUp(self):
        gc.disable()                                   # (as while the microphone is on)
        self.addCleanup(gc.enable)

    def test_all_of_it_goes_with_the_transcript(self):
        model = second_best.DecoderTests._model(second_best.DecoderTests(), 3)
        sound = second_best._mx.random.normal((1, 60, 8), key=second_best._mx.random.key(3)) * 3
        tokens = flow._tdt_greedy_decode(model, sound)[0][0]
        look = weakref.ref(tokens[0].look)
        self.assertIsNotNone(look())
        del tokens
        self.assertIsNone(look())

    def test_a_file_in_chunks_keeps_none_of_it(self):
        class Look:
            def __call__(self):
                return {}
        looks, engine = [], flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        merged = []

        def decode(audio):
            look, seconds = Look(), len(audio) / flow.SAMPLE_RATE
            looks.append(weakref.ref(look))
            tokens = [types.SimpleNamespace(text=" word", start=s, end=s + 0.2, duration=0.2, look=look, number=n)
                      for n, s in enumerate(np.arange(0.0, seconds, 0.5))]
            return types.SimpleNamespace(tokens=tokens, sentences=[types.SimpleNamespace(tokens=tokens)])

        def merge(before, new, overlap_duration):
            merged.append(sum(look() is not None for look in looks))
            return before + new
        engine._decode, engine._merge_contig, engine._lost_speech = decode, merge, lambda *_a, **_k: []
        engine._DecodingConfig = lambda: types.SimpleNamespace(sentence=None)
        engine.model = types.SimpleNamespace(preprocessor_config=types.SimpleNamespace(hop_length=160))
        engine._toks_to_sents = lambda tokens, _sentence: tokens
        engine._sents_to_result = lambda tokens: types.SimpleNamespace(text="".join(t.text for t in tokens))
        engine._transcribe_chunked(np.zeros(int(500 * flow.SAMPLE_RATE), np.float32))
        self.assertGreater(len(merged), 2)
        self.assertLessEqual(max(merged), 1)           # only that of the chunk it has just heard


class WhenTheKeyComesUpTests(unittest.TestCase):
    def test_only_what_is_new_is_tidied_up_to_ask_about_it(self):
        # In 320 words with 80 doubts this took 75 ms, all of it for sentences that were settled.
        said = "".join(f"We went over the plan for the {room}. The painter comes on Monday, so move the car. "
                       for room in "kitchen hall garden attic cellar porch office garage bathroom shed".split())
        words = said.split()
        rivals = [(k, words[k], "house", -0.8) for k in range(3, len(words), 4)]
        rep = second_best._Rep()
        rep.answers = {}
        with mock.patch.object(flow, "basic_cleanup", side_effect=flow.basic_cleanup) as tidied:
            flow._settle_rivals(said, rivals, rep)
            before = tidied.call_count
            flow._settle_rivals(said + "And one more thing about the tree.", rivals, rep)
        self.assertGreater(before, 20)
        self.assertLess(tidied.call_count - before, 6)


class YourWordsTests(unittest.TestCase):
    """Your names and corrections are asked for twice for each piece of a dictation."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.vocab, self.corrections = (Path(home.name) / f"{name}.json" for name in ("vocab", "corrections"))
        for name, path in (("VOCAB_PATH", self.vocab), ("CORRECTIONS_PATH", self.corrections)):
            patch = mock.patch.object(flow, name, path)
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def _write(path, data):
        new = path.with_suffix(".new")
        new.write_text(json.dumps(data))
        new.replace(path)

    def test_the_files_are_read_again_only_when_they_have_changed(self):
        self._write(self.vocab, {"vercel": {"count": 5, "form": "Vercel"}})
        self._write(self.corrections, {"frut": "fr\u00fct"})
        with mock.patch.object(flow, "_read_json", side_effect=flow._read_json) as read:
            for _ in range(20):
                self.assertEqual(flow.distinctive_terms(), ["fr\u00fct", "Vercel"])
            self.assertLessEqual(read.call_count, 2)
            self._write(self.vocab, {"grafana": {"count": 5, "form": "Grafana"}})
            self._write(self.corrections, {"frut": "Fr\u00fct"})
            self.assertEqual(flow.distinctive_terms(), ["Fr\u00fct", "Grafana"])
        self.corrections.unlink()
        self.assertEqual(flow.load_corrections(), {})

    def test_what_a_caller_does_with_them_is_not_remembered(self):
        self._write(self.corrections, {"versal": "Vercel"})
        flow.load_corrections()["new"] = "word"
        self.assertEqual(flow.load_corrections(), {"versal": "Vercel"})


class QuotationMarkTests(unittest.TestCase):
    def typed(self, text, **cfg):
        return str(flow.clean(text, {**BASIC, **cfg}, {}))

    def test_one_that_is_closed_with_another_sign_stays(self):
        said = 'Er sagte: „Ich komme morgen", und ging.'
        self.assertEqual(self.typed(said, language="de"), said)
        said = 'It says “Next" and then it goes on.'
        self.assertEqual(self.typed(said), said)

    def test_without_cleanup_everything_stays(self):
        for said in ('A button that says "Next and then it goes on.', ", make a little app."):
            self.assertEqual(self.typed(said, cleanup="none"), said)
            self.assertNotEqual(self.typed(said), said)


    def test_weight_is_not_always_wait(self):
        # What the real judge said: 8.5 and more for the slip, -1.7 and less where weight was meant.
        for said, gain, typed in (("Make the header green, weight, no, dark green.", 8.5,
                                   "Make the header green, wait, no, dark green."),
                                  ("I want to lose weight, no excuses this time.", -12.5, None),
                                  ("The bag is over the weight, no way they let it through.", -1.7, None)):
            rep = second_best._Rep()
            rep.weigh = lambda asked: [[gain if other == "wait," else -9.0 for _a, _b, other in places]
                                       for _t, places in asked]
            k = next(i for i, w in enumerate(said.split()) if w.startswith("weight"))
            self.assertEqual(flow._settle_rivals(said, ((k, "weight,", "white,", -1.0),), rep), typed or said)


class EndlessWordTests(unittest.TestCase):
    def test_what_a_broken_pass_leaves_behind_takes_no_time(self):
        text = "a" * 20_000 + " and a B B Q with T V"
        start = time.perf_counter()
        self.assertTrue(flow._tool_names(flow._known_names(text)).endswith(" and a BBQ with TV"))
        self.assertLess(time.perf_counter() - start, 1.0)          # (it takes 0.02 s, and took 4)


class RivalCapitalsTests(unittest.TestCase):
    def test_letters_that_stand_for_something_keep_theirs(self):
        rep = second_best._Rep(json=12)
        rep.weigh = mock.Mock(side_effect=lambda asked: [[12.0 if other.lower() == "json" else -9.0
                                                         for _a, _b, other in places] for _t, places in asked])
        got = flow._settle_rivals("Please open the Jason file again.", ((3, "Jason", "Mason", -0.4),), rep)
        self.assertEqual(got, "Please open the JSON file again.")


class TwoRulesTests(unittest.TestCase):
    def typed(self, text, **context):
        with mock.patch.object(flow, "load_corrections", return_value={}):
            return str(flow.clean(text, {**BASIC, "fuzzy_correct": True}, {"app": "Slack", **context}, undo=True))

    def test_maybe_is_no_answer(self):
        # "Yes for one, no for two" is one. "Maybe at five, no, six" takes something back.
        for said, typed in (("Maybe at five, no, six.", "Maybe at six."),
                            ("Maybe at five, no at six.", "Maybe at six."),
                            ("We could probably do Monday, no, Tuesday.", "We could probably do Tuesday."),
                            ("Is it okay at two, no, three?", "Is it okay at three?"),
                            ("Definitely on Friday, no, Saturday.", "Definitely on Saturday."),
                            ("Yes to one, no, two I'd rather keep.",) * 2, ("Maybe for one, no for two.",) * 2,
                            ("Okay for one, no for two, yes for three.",) * 2):
            self.assertEqual(self.typed(said), typed)

    def test_what_somebody_else_knows_or_sees_is_no_slip(self):
        for said in ("I know that you know that you are right.", "We think that they think that they won.",
                     "I see what you see what you do.", "That's a big if, if they even show up."):
            self.assertEqual(self.typed(said), said)
        self.assertEqual(self.typed("There's a few that I that I like."), "There's a few that I like.")
        self.assertEqual(self.typed("And if if it rains we stay."), "And if it rains we stay.")

    def test_a_file_name_spoken_aloud(self):
        # The dot is put in later, and by then "claude" had its capital: "Claude.md".
        self.assertEqual(self.typed("Update the claude dot md file."), "Update the CLAUDE.md file.")
        self.assertEqual(self.typed("Ask claude dot com about it."), "Ask claude.com about it.")

    def test_the_name_on_the_screen_comes_last(self):
        for yours, title, said, typed in (
                ("Jensen", "Laura Jenson - Mail", "Write to Jensen again.", "Write to Jenson again."),
                ("Meyer", "Tom Meier - Mail", "Call Meier again.", "Call Meier again."),
                ("Marc", "Mark as read - Mail", "I told Marc about it.", "I told Marc about it.")):
            with mock.patch.object(flow, "distinctive_terms", return_value=[yours]):
                self.assertEqual(self.typed(said, names=flow.names_in_sight("", title)), typed)

    def test_no_capitals_inside_an_address_a_path_or_a_flag(self):
        for said in ("Open https://example.com/claude/opus/3 now.", "The flag is --model=opus here.",
                     "Set it to `claude-opus-5` for now.", "The branch is feature/three-d-view.",
                     "Tag it #claude and #opus."):
            self.assertEqual(self.typed(said), said)
        self.assertEqual(self.typed("Go to example dot com slash claude slash opus."), "Go to example.com/claude/opus.")
        self.assertEqual(self.typed("Our claude-based tool uses opus agents."), "Our Claude-based tool uses Opus agents.")

    def test_everyday_words_among_the_technical_ones(self):
        for said in ("As more evolves, we will let you know.", "Allama Iqbal was a poet.",
                     "Every one person who comes helps.", "He has a big slash across his arm.",
                     "Let the cloud flare up."):
            self.assertEqual(self.typed(said), said)
        self.assertEqual(self.typed("We need more evolves for that."), "We need more evals for that.")


if __name__ == "__main__":
    unittest.main()

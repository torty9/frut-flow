"""Whatever goes wrong behind the microphone, what you said is typed: a rule that stumbles, a press in the very moment the
microphone begins to close. And nothing of it gets into the log, or stays on the graphics chip."""
from __future__ import annotations

import gc
import io
import re
import sys
import threading
import types
import unittest
import weakref
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    from tests.test_backend_audit import FastDecoderTests, _app, _mx
    from tests.test_work_in_pauses import RATE, Engine, _wait, _WorkerCase, clip, room, voice
except ImportError:                      # started inside tests/
    from test_backend_audit import FastDecoderTests, _app, _mx
    from test_work_in_pauses import RATE, Engine, _wait, _WorkerCase, clip, room, voice


class _Lock:
    """The app's state lock. `next_one` is a thread that has been waiting for it: it runs as soon as it is free."""

    def __init__(self, next_one):
        self._lock, self._depth, self._next = threading.RLock(), 0, next_one

    def __enter__(self):
        self._lock.acquire()
        self._depth += 1

    def __exit__(self, *_exc):
        self._depth -= 1
        self._lock.release()
        if not self._depth and self._next:
            turn, self._next = self._next, None
            turn()


class PressTests(unittest.TestCase):
    def test_a_press_in_the_moment_the_stop_begins_is_not_dropped(self):
        # The key came up and goes down again; between the two looks at the microphone the
        # capture worker begins to close it. Such a press waits behind the stop, like any other.
        app = _app()

        def stop_begins():
            app._mic_stopping, app._press_during_stop = True, False
        app._state_lock = _Lock(stop_begins)
        app._key_down, log = True, io.StringIO()
        with redirect_stdout(log):
            app._on_key_down()
        self.assertTrue(app._capture_requested or app._press_during_stop, log.getvalue())
        self.assertEqual(log.getvalue(), "")

    def test_a_press_during_the_stop_still_waits_for_it(self):
        app = _app()
        app._mic_stopping = app._key_down = True
        with redirect_stdout(io.StringIO()):
            app._on_key_down()
        self.assertTrue(app._press_during_stop)
        self.assertFalse(app._capture_requested)


class StumblingRuleTests(_WorkerCase):
    TALK = (0.6, voice(1.0, pitch=100), 0.2, voice(1.0, pitch=140), 0.5)
    #: as int() puts it, with the word it couldn't read
    ODD = ValueError("invalid literal for int() with base 10: 'tone140'")

    def test_the_words_are_typed_as_they_were_heard(self):
        app = self._app(Engine())
        with mock.patch.object(flow, "clean", side_effect=self.ODD):
            log = self._dictate(app, clip(*self.TALK), room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone100 tone140"])
        self.assertIn("typing your words as they were heard", log)
        self.assertNotIn("tone140", log)

    def test_every_step_may_stumble(self):
        for name in ("strip_asr_hallucinations", "basic_cleanup", "apply_undo", "apply_corrections",
                     "fuzzy_correct_text", "names_in_sight", "context_terms"):
            self.typed.clear()
            app = self._app(Engine(), context_awareness=True, fuzzy_correct=True, smart_format=True,
                            cleanup="basic")
            with (self.subTest(name), mock.patch.object(flow, name, side_effect=self.ODD),
                  mock.patch.object(flow, "capture_dictation_context", lambda _pid: {"field": "Hi John", "title": ""})):
                log = self._dictate(app, clip(*self.TALK), room(0.3, seed=9))
                self.assertEqual([t.lower().rstrip(".") for t in self.typed], ["tone100 tone140"])
                self.assertNotIn("tone140", log)

    def test_it_is_no_reason_to_stop_working_in_pauses(self):
        app = self._app(Engine(), cleanup="local")
        rep = types.SimpleNamespace(answers=None, repo_id="x")
        with (mock.patch.object(flow, "_LOCAL_REPAIRER", rep),
              mock.patch.object(flow, "clean", side_effect=self.ODD)):
            log = self._dictate(app, clip(*self.TALK), room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone100 tone140"])
        self.assertFalse(app._ahead_failed)
        self.assertIn(" ahead=0.", log)
        self.assertNotIn("tone140", log)

    def test_nor_does_an_early_pass_that_is_given_up_too_late(self):
        # _TalkedOn is no Exception, and here it has nothing to end any more.
        app = self._app(Engine())
        with mock.patch.object(flow, "clean", side_effect=flow._TalkedOn()):
            self._dictate(app, clip(*self.TALK), room(0.3, seed=9))
        with mock.patch.object(app, "_process", side_effect=flow._TalkedOn()):
            app._work_q.put((np.zeros(RATE, np.float32), 0.0))
            with redirect_stdout(io.StringIO()):
                self.assertTrue(_wait(lambda: app._work_q.unfinished_tasks == 0))
        self._dictate(app, clip(*self.TALK), room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone100 tone140"] * 2)

    def test_trouble_while_you_talk_never_ends_the_worker(self):
        # Without its thread nothing would be typed any more, until the next launch.
        for name in ("_work_ahead", "_warm_idle_models"):
            for error in (RuntimeError("no such buffer"), flow._TalkedOn()):
                self.typed.clear()
                app = self._app(Engine())
                with self.subTest(name), mock.patch.object(app, name, side_effect=error):
                    for _ in range(2):
                        self._dictate(app, clip(*self.TALK), room(0.3, seed=9))
                    self.assertEqual(self.typed, ["tone100 tone140"] * 2)

    def test_an_error_in_the_log_quotes_nothing(self):
        for error, line in ((self.ODD, "ValueError"), (KeyError("tone140"), "KeyError"), (IndexError("x"), "IndexError"),
                            (RuntimeError("[metal] out of memory"), "[metal] out of memory"), (RuntimeError(), "RuntimeError")):
            self.assertEqual(flow._what(error), line)


class HintTests(unittest.TestCase):
    def test_a_hint_from_a_longer_text_may_reach_behind_the_end_of_this_one(self):
        # In a pause it was "And then we should go to we should go to the shop", and the model
        # took one of them out. Now the same words are the last ones.
        pieces: dict = {}

        def encode(text, add_special_tokens=False):
            return [pieces.setdefault(p, len(pieces) + 1) for p in re.findall(r"\s*[^\s.]+|[.]", text)]
        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep._cache, rep._cache_mod = [], types.SimpleNamespace(trim_prompt_cache=lambda _c, _n: None)
        rep.tokenizer = types.SimpleNamespace(
            eos_token_ids={0}, eos_token_id=0, encode=encode,
            decode=lambda tokens: "".join(p for t in tokens for p, i in pieces.items() if i == t))
        rep._next_tokens = lambda tokens, n: [*tokens[len(tokens) - n + 1:], 0]      # it wants what is there
        text = "And then we should go."
        first, then, we, should, go, _stop = encode(text)
        for size in (3, 4, 5, 9):
            rep.answers = {"repairs": {(first, then, None, we, should, go): {encode(" the")[0]: size}}}
            self.assertEqual(rep._proofread([99], text, frozenset()), text)


class HeardOnceMoreTests(unittest.TestCase):
    def test_the_marks_around_a_word_put_right_fit_the_words_that_stay(self):
        # Only the capital behind a new word and the mark in front of it come along, not what is
        # on the other side of those neighbours: there your words, and their marks, stay.
        for was, now, right in (
                ("The windmill turns. Hazel likes it.", "The wind mill turns, hazel likes it.",
                 "The wind mill turns. Hazel likes it."),
                ("It was scarlet. Zebra acorn grew there.", "It was scarlet, zebra acorns grew there.",
                 "It was scarlet. Zebra acorns grew there."),
                ("I saw him home and slept.", "I saw them, home. And slept.", "I saw them, home and slept."),
                ("Good ideas, he explained that.", "Good ideas. Explain that.", "Good ideas. Explain that.")):
            self.assertEqual(" ".join(flow._put_right([was.split()], [now.split()])[0]), right)


    def test_what_is_said_twice_is_not_typed_three_times(self):
        # "ladybug" here, "lady bug" there: the four words were held against the second time they came.
        was = "Dagger, hazel ladybug elbow glacier. Flour lady bug elbow glacier olive sparrow, doorbell hermit."
        now = "Dagger, hazel lady bug elbow glacier. Flour ladybug elbow glacier olive sparrow, door bell hermit."
        self.assertEqual(" ".join(flow._put_right([was.split()], [now.split()])[0]), was)
        was = "I want you to fix the page now. I want you too fix the menu."
        now = "I want you too fix the page now. I want you to fix the menu."
        self.assertEqual(" ".join(flow._put_right([was.split()], [now.split()])[0]), now)


    def test_a_word_heard_first_brings_no_capital_into_a_sentence_that_goes_on(self):
        for was, now, then in (
                ("Harbor. Scarlet flowers.", "harbor, scarlett flowers.", "scarlet"),
                ("Harbor. Priya called.", "harbor, prius called.", "Priya"),             # a name keeps it
                ("at an Apple store.", "at an ample store.", "Apple"),                   # it had it anyway
                ("Harbor. Scarlet flowers.", "Harbor. Scarlett flowers.", "Scarlet")):
            self.assertEqual([r[2] for r in flow._heard_first(was.split(), now.split())], [then])


class GapTests(unittest.TestCase):
    """_mend: a stretch the model passed over is heard again, with a second of its neighbours."""

    @staticmethod
    def _tokens(*words):
        """From (word, start, end): its letters, and the mark behind it as a token of its own."""
        return [types.SimpleNamespace(text=text, start=at, duration=till - at, end=till)
                for word, start, end in words
                for text, at, till in ([(" " + word, start, end)] if word[-1].isalnum() else
                                       [(" " + word[:-1], start, end), (word[-1], end, end)])]

    def _mended(self, left, again, right):
        left, again, right = (self._tokens(*part) for part in (left, again, right))
        out = flow._mend(left, again, right, left[-1].end, right[0].start)
        return "".join(t.text for part in out for t in part).strip()

    def test_a_word_beside_the_gap_that_is_written_otherwise_does_not_come_twice(self):
        # (Each pass is off by a step or two, so "Goldfish" seems to begin in the gap.)
        for near, now in ((("Gold", 5.88, 6.0), "Goldfish"), (("Goldfish", 5.88, 6.2), "Gold"), (("Wether", 5.88, 6.2), "Weather")):
            right = [near, ("fish", 6.02, 6.2), ("swim.", 6.4, 6.8)] if near[0] == "Gold" else [near, ("swim.", 6.4, 6.8)]
            again = [("oboe.", 1.0, 1.4), ("Red", 2.0, 2.4), ("snow", 3.0, 3.4), ("falls.", 4.0, 4.4), (now, 5.7, 5.98)]
            again += [("fish", 6.02, 6.2)] if now == "Gold" else []
            with self.subTest(now):
                text = self._mended([("silver", 0.4, 0.8), ("oboe.", 1.0, 1.4)], [*again, ("swim.", 6.4, 6.8)], right)
                self.assertEqual(text, "silver oboe. Red snow falls. " + " ".join(w for w, *_t in right))
        for near, now in ((("Goldfish", 1.0, 1.1), [("Gold", 1.05, 1.2), ("fish", 1.2, 1.5)]),
                          (("wether", 1.0, 1.1), [("weather", 1.05, 1.5)])):
            with self.subTest(near[0]):
                text = self._mended([("silver", 0.4, 0.8), near], [*now, ("falls", 2.0, 2.4), ("down.", 3.0, 3.4), ("We", 5.0, 5.2)],
                                    [("We", 5.0, 5.2), ("swim.", 5.4, 5.8)])
                self.assertEqual(text, f"silver {near[0]} falls down. We swim.")

    def test_a_word_that_was_misheard_there_lends_it_no_capital(self):
        text = self._mended([("silver", 0.4, 0.8), ("oboe,", 1.0, 1.4)],
                            [("oboe,", 1.0, 1.4), ("over", 2.0, 2.4), ("there,", 2.6, 2.9), ("Weather", 5.0, 5.4)],
                            [("wether", 5.08, 5.4), ("swims.", 5.6, 5.9)])
        self.assertEqual(text, "silver oboe, over there, wether swims.")

    def test_what_is_new_is_put_in_as_before(self):
        text = self._mended([("silver", 0.4, 0.8), ("oboe", 1.0, 1.4)],
                            [("oboe,", 1.0, 1.4), ("over", 2.0, 2.4), ("there", 2.6, 2.9), ("ever", 4.0, 4.3), ("so", 5.0, 5.2)],
                            [("so", 5.0, 5.2), ("softly.", 5.4, 5.8)])
        self.assertEqual(text, "silver oboe, over there ever so softly.")


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class NothingStaysOnTheChipTests(unittest.TestCase):
    def test_a_pass_nobody_asked_about_is_gone_at_once(self):
        # Python's search for circles stands still while the microphone is on.
        model = FastDecoderTests._model(1, max_symbols=10)
        gc.disable()
        self.addCleanup(gc.enable)
        for ask in (False, True):
            found = flow._tdt_greedy_decode(model, _mx.random.normal((1, 200, 8), key=_mx.random.key(2)) * 3)[0][0]
            self.assertGreater(len(found), 50)
            look = weakref.ref(found[0].look)
            if ask:
                self.assertIsInstance(found[0].look(), dict)
            self.assertIsNotNone(look())
            del found
            self.assertIsNone(look(), "asked" if ask else "never asked")


if __name__ == "__main__":
    unittest.main()

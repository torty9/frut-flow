"""What may go wrong in the two things that make the wait after the key shorter (the speech model's decoder on the
processor, and the judge in one pass with the tidying model). Whatever fails there, the words are typed, and the
next dictation is as quick as before.

No model, microphone or file is touched."""
from __future__ import annotations

import io
import sys
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import flow  # noqa: E402
from tests import test_fast_passes as fast, test_one_pass as one, test_work_in_pauses as pauses  # noqa: E402

mx = fast.mx


@unittest.skipIf(mx is None, "needs parakeet-mlx")
class TheWriterFailsTests(unittest.TestCase):
    def _engine(self):
        engine, model = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber), fast.network(3)
        engine._mx, engine.model = mx, type("ParakeetTDT", (), {})()
        vars(engine.model).update(vars(model), decode_greedy=mock.Mock(side_effect=AssertionError("the library's")))
        engine._use_fast_decoder()
        return engine, model

    def test_the_graphics_chip_does_it_from_then_on(self):
        engine, model = self._engine()
        want = fast.tokens(flow._tdt_greedy_decode(model, fast.sound(3)))
        engine.writer.remember(True)
        self.assertEqual(fast.tokens(engine.model.decode_greedy(fast.sound(3))), want)
        said = io.StringIO()
        with mock.patch.object(flow._Writer, "write", side_effect=ValueError("broken")), redirect_stdout(said):
            for _again in range(2):
                self.assertEqual(fast.tokens(engine.model.decode_greedy(fast.sound(3))), want)
        self.assertIsNone(engine.writer)
        self.assertEqual(said.getvalue().count("\n"), 1)         # told once, and not the library's slow way

    def test_talking_on_is_no_failure(self):
        engine, _model = self._engine()
        engine.writer.remember(True)
        with mock.patch.object(flow._AHEAD, "wanted", lambda: False, create=True):
            self.assertRaises(flow._TalkedOn, engine.model.decode_greedy, fast.sound(3))
        self.assertIsNotNone(engine.writer)


class TheTryFailsTests(pauses._WorkerCase):
    LONG = pauses.WorkAheadTests.LONG

    def test_what_was_heard_in_the_pause_still_counts(self):
        engine = pauses.Engine()
        engine.writer = fast.RemembersEverything()
        app, hear = self._app(engine), engine.transcribe

        def broken(audio, **kw):
            if len(engine.calls) == 1:
                engine.calls.append(("ahead", len(audio)))
                raise RuntimeError("Metal")
            return hear(audio, **kw)
        engine.transcribe = broken
        self._dictate(app, pauses.clip(*self.LONG), pauses.room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone100 tone200 tone140 tone240"])
        self.assertFalse(app._ahead_failed)                      # working in pauses goes on
        self.assertIsNone(engine.writer)                         # only this isn't tried again
        self.assertEqual(self._kinds(engine), ["ahead", "ahead", "clip"])


class AFileInBetweenTests(one._WithATinyModel):
    """A file is tidied in the window while the key comes up: the same model, the same prompt cache."""

    def test_between_the_common_pass_and_the_tidying(self):
        rep, tokens = self.rep, [21, 22, 23, 24, 25]
        want = rep._next_tokens(tokens, 3)
        self._read_the_prompt()
        for other in ([41, 42], tokens, tokens[:3], [*self.prompt[-2:], 21, 22]):
            rep.answers = {}
            flow._AHEAD.words_first, flow._AHEAD.seconds = True, 0.04
            self.assertRaises(flow._TalkedOn, rep._next_tokens, tokens, 3)
            flow._AHEAD.words_first = False
            rep.judge([("we saw a store there", (9, 14, "story"))], rep.answers)
            self.assertIsNotNone(rep._told)
            got = []

            def file():                  # it reads something else behind the prompt, or the same, and leaves it there
                got.append(rep._next_tokens(other, 1))
                rep._cache_tokens = [*rep._cache_tokens, *other]
            thread = threading.Thread(target=file)
            with mock.patch.object(flow, "_AHEAD", threading.local()):
                thread.start()
                thread.join()
            self.assertEqual(rep._cache[0].offset, len(self.prompt) + len(other))
            rep._keep_shared_prefix(self.prompt)                 # as generate_chat does
            self.assertEqual(rep._next_tokens(tokens, 3), want, other)
            self.assertEqual(rep._cache[0].offset, len(self.prompt) + len(tokens))
            self._read_the_prompt()


if __name__ == "__main__":
    unittest.main()

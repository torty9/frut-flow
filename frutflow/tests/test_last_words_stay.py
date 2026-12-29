"""A soft last word that only the pass in the pause heard is typed (flow._lost_its_end)."""
from __future__ import annotations

import io
import sys
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402
from tests.test_work_in_pauses import RATE, clip, room, voice  # noqa: E402


class LastWordsStayTests(unittest.TestCase):
    def test_which_words_are_missing(self):
        said = "we need eggs and milk yes".split()
        for now, lost in (("we need eggs and milk", True), ("we need eggs and", True),
                          ("we need eggs", False),                # a stretch: another rule's
                          ("we need eggs and milk yes", False), ("we need eggs and milk and", False),
                          ("we need eggs and silk", False), ("", False)):
            self.assertEqual(flow._lost_its_end(said, now.split(), True), lost, now)
        for now, lost in (("eggs and milk", True), ("need eggs and", True), ("and milk", False),
                          ("eggs and milk yes", False), ("eggs and silk", False)):
            self.assertEqual(flow._lost_its_end(said, now.split(), False), lost, now)
        self.assertFalse(flow._lost_its_end(["yes"], [], True))
        self.assertFalse(flow._lost_its_end([], [], True))
        self.assertFalse(flow._lost_its_end("we need eggs um".split(), "we need eggs".split(), True))
        self.assertFalse(flow._lost_its_end("we need eggs l".split(), "we need eggs".split(), True))
        self.assertTrue(flow._lost_its_end("room 5".split(), ["room"], True))

    def _typed(self, before, end, seconds=1.0, later=-0.6):
        """What counts if the pass in the pause heard `before` and the finished clip `end`, whose
        last word began so much `later`."""
        heard = clip(0.6, voice(seconds), 0.3)
        audio, pauses = np.concatenate([heard, room(0.5, seed=9)]), flow._Pauses()
        pauses.hear(heard)
        pauses.mark()
        calls = []

        def heard_as(text, start):
            out = flow.Transcript(text)
            out.last_at = 0.6 + seconds - start
            return out
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.transcriber = types.SimpleNamespace(
            transcribe=lambda a: calls.append(len(a)) or heard_as(
                end, (len(audio) - len(a)) / RATE - later))
        app._kept, app._ahead = None, (pauses, heard, heard_as(before, 0.0), 0.0, flow._Kept())
        with redirect_stdout(io.StringIO()):
            got = app._heard_ahead(audio)
        return got and got[0], calls

    def test_the_word_the_pause_heard_stays(self):
        self.assertEqual(self._typed("We need eggs. Yes.", "We need eggs.")[0], "We need eggs. Yes.")

    def test_more_words_still_count(self):
        self.assertEqual(self._typed("We need eggs.", "We need eggs. Yes.")[0], "We need eggs. Yes.")

    def test_one_more_of_the_same_word_still_counts(self):
        before, end = "Well no no no no.", "No no no no no."
        self.assertIsNone(self._typed(before, end, seconds=12.0, later=0.5)[0])

    def test_another_word_still_counts(self):
        self.assertEqual(self._typed("We need eggs.", "We need legs.")[0], "We need legs.")

    def test_in_a_long_dictation_no_other_pass_is_needed(self):
        got, calls = self._typed("One two three four five. Yes.", "Three four five.", seconds=12.0)
        self.assertEqual((got, len(calls)), ("One two three four five. Yes.", 1))
        self.assertLess(calls[0], 8 * RATE)


if __name__ == "__main__":
    unittest.main()

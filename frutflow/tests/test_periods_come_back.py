"""The speech model stops writing periods now and then, and never starts again: such places are
written once more, and what came of it is remembered from pass to pass."""
from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np  # noqa: E402

import flow  # noqa: E402

try:
    import mlx.core as _mx
    import mlx.nn as _nn
    import parakeet_mlx  # noqa: F401
except ImportError:
    _mx = None


def _token(text, start, duration=0.08):
    return types.SimpleNamespace(text=text, start=start, duration=duration, end=start + duration)


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class DecoderTests(unittest.TestCase):
    """_write_pieces on small random networks that hardly ever write a period."""

    @staticmethod
    def _model(seed, less=12.0):
        from parakeet_mlx.rnnt import (JointArgs, JointNetwork, JointNetworkArgs,
                                       PredictArgs, PredictNetwork, PredictNetworkArgs)
        _mx.random.seed(seed)
        words = [f"▁w{i}" for i in range(11)] + ["."]
        model = types.SimpleNamespace(
            vocabulary=words, durations=[0, 1, 2, 3, 4], max_symbols=10, time_ratio=0.08,
            decoder=PredictNetwork(PredictArgs(True, len(words), PredictNetworkArgs(8, 2))),
            joint=JointNetwork(JointArgs(len(words), words, JointNetworkArgs(8, "relu", 8, 8), 5)))
        for net in (model.decoder, model.joint):
            net.update(_nn.utils.tree_map(lambda p: p * 4, net.parameters()))
        out = model.joint.joint_net[-1]
        out.bias = out.bias - _mx.array([0.0] * 11 + [less] + [0.0] * 6)
        return model, _mx.random.normal((1, 200, 8), key=_mx.random.key(seed)) * 3

    @staticmethod
    def _heard(tokens):
        return [(t.text, round(t.start / 0.08), round(t.duration / 0.08)) for t in tokens]

    def test_a_piece_comes_out_as_the_model_writes_it_behind_a_period(self):
        for seed in range(3):
            model, sound = self._model(seed)
            decoder, period = model.decoder, model.vocabulary.index(".")

            def behind_a_period(token, state):
                out, state = decoder(token, state)
                return decoder(_mx.array([[period]]), state) if token is None else (out, state)
            stand_in = types.SimpleNamespace(**{**vars(model), "decoder": behind_a_period})
            usual = flow._tdt_greedy_decode(stand_in, sound[:, 40:130])[0][0]
            piece = flow._write_pieces(model, sound, [(40, 130)], _mx.zeros(200))[0]
            self.assertGreater(len(piece), 5)
            self.assertEqual([(w, at - 40, long) for w, at, long in self._heard(piece)], self._heard(usual))

    def test_side_by_side_it_is_the_same_as_one_by_one(self):
        model, sound = self._model(1)
        pieces, pauses = [(0, 60), (50, 130), (110, 200), (190, 200)], _mx.ones(200)
        together = flow._write_pieces(model, sound, pieces, pauses)
        self.assertEqual(len(together), 4)
        for (first, last), found in zip(pieces, together):
            alone = flow._write_pieces(model, sound, [(first, last)], pauses)[0]
            self.assertEqual(self._heard(found), self._heard(alone))
            self.assertTrue(all(first <= at < last for _w, at, _d in self._heard(found)))

    def test_after_many_words_a_pause_ends_a_sentence(self):
        more = 0
        with mock.patch.object(flow, "_EASIER_END", [0.0] * 20 + [30.0]):
            for seed in range(3):
                model, sound = self._model(seed)
                plain = self._heard(flow._write_pieces(model, sound, [(0, 200)], _mx.zeros(200))[0])
                ended = self._heard(flow._write_pieces(model, sound, [(0, 200)], _mx.ones(200))[0])
                first = next((i for i, (text, *_at) in enumerate(ended) if text == "."), len(ended))
                self.assertEqual(plain[:first], ended[:first])         # up to there the same words
                self.assertGreaterEqual(first, min(20, len(ended)))
                more += sum(t[0] == "." for t in ended) - sum(t[0] == "." for t in plain)
        self.assertGreater(more, 3)

    def test_talking_on_ends_it(self):
        model, sound = self._model(1)
        with mock.patch.object(flow._AHEAD, "wanted", lambda: False, create=True):
            with self.assertRaises(flow._TalkedOn):
                flow._write_pieces(model, sound, [(0, 200)], _mx.zeros(200))


def _tokens(text, step=0.5):
    """A token for every word and one for every mark, as the model writes them."""
    out = []
    for n, word in enumerate(text.split()):
        body = word.rstrip(".,?!:;")
        out += [_token(" " + body, n * step), *(_token(c, n * step + 0.1, 0.0) for c in word[len(body):])]
    return out


def _text(tokens):
    return "".join(t.text for t in tokens).strip()


class MarksFromTests(unittest.TestCase):
    """The words stay as they were heard; only marks and capitals come from the second go."""

    def _marks(self, heard, again, least=1):
        return _text(flow._marks_from(_tokens(heard), _tokens(again), least))

    def test_periods_commas_and_capitals_are_taken_over(self):
        self.assertEqual(self._marks("revenue was down we lost two key engineers and i was tired",
                                     "Revenue was down. We lost two key engineers, and I was tired."),
                         "Revenue was down. We lost two key engineers, and I was tired.")
        self.assertEqual(self._marks("a vp of engineering said i don't know the all-time low",
                                     "A VP of Engineering said, I don't know. The all time low."),
                         "A VP of Engineering said, I don't know. The all-time low.")

    def test_no_word_is_changed_lost_or_added(self):
        heard = "on three things instead of twelve we literally printed the uh first ones that turns it around"
        again = "On three things instead of 12. We printed the first ones and. The turns it all around."
        self.assertEqual(self._marks(heard, again),
                         "On three things instead of twelve. We literally printed the uh first ones "
                         "that turns it around.")

    def test_a_go_it_left_out_the_second_time_gets_the_capital(self):
        self.assertEqual(self._marks("you break things what you need to move slow what you need is to move with care",
                                     "You break things. What you need is to move with care."),
                         "You break things. What you need to move slow what you need is to move with care.")
        heard = self._marks("it was late uh we went home", "It was late. We went home.")
        self.assertEqual(heard, "It was late. Uh we went home.")
        self.assertEqual(flow.basic_cleanup(heard), "It was late. We went home.")

    def test_a_sign_is_a_word(self):
        again = _tokens("A 34% increase. Zero losses.")
        for t in again[2:]:
            t.start += 0.5                                      # one word less, but the same moments
        self.assertEqual(_text(flow._marks_from(_tokens("a 34 percent increase zero losses"), again, 1)),
                         "A 34 percent increase. Zero losses.")

    def test_a_period_it_did_not_go_on_from_with_a_capital_is_none(self):
        self.assertEqual(self._marks("are there any patterns in which they spike",
                                     "Are there any patterns. in which they spike?"),
                         "Are there any patterns in which they spike?")

    def test_what_is_there_stays(self):
        self.assertEqual(self._marks("Hi, Owen. it is late, and we meet at 9 a.m. so go", "Hi owen it is late and we meet at 9 am so go."),
                         "Hi, Owen. it is late, and we meet at 9 a.m. so go.")

    def test_the_mark_behind_such_a_place_stays(self):
        # It ends where the model did write a mark, and the second go has only a comma there.
        heard, again = _tokens("we met at noon we ate. Then we left"), _tokens("We met at noon. We ate, then we left")
        self.assertEqual(_text(flow._marks_from(heard, again, 5)), "We met at noon. We ate. Then we left")

    def test_the_same_word_at_another_moment_is_another_word(self):
        heard, again = _tokens("no no we stay and no more"), _tokens("No.")
        again[0].start = again[1].start = 2.5
        self.assertEqual(_text(flow._marks_from(heard, again, 1)), "no no we stay and no. More")

    def test_only_where_it_had_stopped_writing_marks(self):
        heard = "It works, i think. so we went home and it was late and we slept"
        again = "It works. I think. So we went home. And it was late. And we slept."
        self.assertEqual(self._marks(heard, again, least=8),
                         "It works, i think. So we went home. And it was late. And we slept.")
        self.assertEqual(self._marks(heard, again, least=30), heard)

    def test_the_first_tokens_are_not_touched(self):
        heard = _tokens("it was late we went home at last")
        before = [t.text for t in heard]
        flow._marks_from(heard, _tokens("It was late. They went home. At last."), 1)
        self.assertEqual([t.text for t in heard], before)

    def test_marks_stand_in_time_where_they_stand_in_the_text(self):
        # The library sorts the tokens of a sentence by their time.
        heard, again = _tokens("it was late we went home"), _tokens("It was late. We went home.")
        for t in again:
            t.start -= 0.3
            t.end -= 0.3
        out = flow._marks_from(heard, again, 1)
        self.assertEqual(_text(sorted(out, key=lambda t: t.start)), "It was late. We went home.")
        self.assertEqual([t.start for t in out if t.text != "."], [t.start for t in heard])

    def test_what_hangs_on_a_token_stays_on_it(self):
        heard = _tokens("it was late we went home")
        heard[3].rivals = "more"
        self.assertEqual([getattr(t, "rivals", None) for t in flow._marks_from(
            heard, _tokens("It was late. We went home."), 1)][4], "more")


class CutUpTests(unittest.TestCase):
    def test_pieces_end_in_the_longest_pause_of_their_second_half(self):
        pauses = [(1.0, 1.9), (2.4, 2.8), (3.3, 3.5), (5.9, 6.3)]
        self.assertEqual(flow._cut_up(0.0, 9.0, pauses, [], 4.0), [(0.0, 2.8), (2.8, 6.3), (6.3, 9.0)])
        self.assertEqual(flow._cut_up(3.0, 6.0, pauses, [], 4.0), [(3.0, 6.0)])

    def test_without_a_pause_they_end_in_front_of_a_word(self):
        words = [i * 0.3 for i in range(40)]
        pieces = flow._cut_up(0.0, 11.0, [], words, 4.0)
        self.assertTrue(all(b in words for _a, b in pieces[:-1]))
        self.assertEqual([a for a, _b in pieces[1:]], [b for _a, b in pieces[:-1]])
        self.assertEqual(flow._cut_up(0.0, 9.0, [], [], 4.0), [(0.0, 4.0), (4.0, 8.0), (8.0, 9.0)])


class WithMarksTests(unittest.TestCase):
    """Which places are written once more, what comes of it, and what later passes remember."""

    TEXT = ("so we went to the shop and bought some bread and milk and then the two of us walked home in the "
            "rain because the bus was late again and nobody had an umbrella with them that day but it was warm "
            "so we did not mind and later we sat in the kitchen and talked about the summer for a long time "
            "until it got dark outside and somebody had to go home").split()
    ENDS = {"milk", "again", "warm", "mind", "time", "home"}

    def setUp(self):
        self.engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        self.engine._mx = types.SimpleNamespace(array=lambda a: a)
        self.engine.model = types.SimpleNamespace(time_ratio=0.08)
        self.written = []

    def _tokens(self, count, first=0, small=True):
        return [_token(" " + (w if small or n else w.capitalize()), (n * 0.4) + 0.2, 0.32)
                for n, w in enumerate(self.TEXT[first:count])]

    def _pass(self, tokens, seconds, first=0):
        """One pass over the first `seconds` of the dictation (from word `first` on)."""
        def write(_model, _features, pieces, _quiet):
            self.written.append([(round(a * 0.08, 1), round(b * 0.08, 1)) for a, b in pieces])
            out = []
            for a, b in pieces:
                new, part = True, []
                for n, w in enumerate(self.TEXT[first:]):
                    at = n * 0.4 + 0.2
                    if a * 0.08 - 0.05 <= at < b * 0.08:
                        part.append(_token(" " + (w.capitalize() if new else w), at, 0.32))
                        new = w in self.ENDS and first + n not in (len(self.TEXT) - 1,)
                        part += [_token(".", at + 0.32, 0.0)] * new
                out.append(part)
            return out
        with mock.patch.object(flow, "_write_pieces", write), contextlib.redirect_stdout(io.StringIO()):
            return _text(self.engine._with_marks(np.zeros((1, int(seconds / 0.08), 4)), tokens))

    def test_the_marks_come_back_and_every_word_stays(self):
        typed = self._pass(self._tokens(60), 24.5)
        self.assertIn("bread and milk. And then the two", typed)
        self.assertIn("was late again. And nobody", typed)
        self.assertEqual([w.strip(".").lower() for w in typed.split()], self.TEXT[:60])
        pieces = self.written[0]
        self.assertLessEqual(max(b - a for a, b in pieces), 8.2)        # so it takes no longer than that
        self.assertAlmostEqual(pieces[0][0], 0.2, delta=0.1)
        self.assertAlmostEqual(pieces[-1][1], 24.5, delta=0.1)

    def test_a_piece_that_starts_writing_late_has_no_capital(self):
        # In the middle of a sentence it may write nothing at first, and the first word it does
        # write looks like a beginning: "saving it up For performance reviews".
        words, real = self._tokens(len(self.TEXT)), flow._marks_from
        for first_word, typed in ((" The", " the"), (" I", " I"), (" VP", " VP")):
            seen = []

            def write(_model, _features, pieces, _quiet):
                return [[_token(" So", pieces[0][0] * 0.08)]] + [
                    [_token(first_word, b * 0.08 - 0.2)] for _a, b in pieces[1:]]
            with (mock.patch.object(flow, "_write_pieces", write),
                  mock.patch.object(flow, "_marks_from", lambda t, again, n: seen.append(again) or real(t, again, n))):
                self.engine._marked = ((), -float("inf"))
                self.engine._with_marks(np.zeros((1, 387, 4)), words)
            self.assertGreater(len(seen[0]), 3)
            self.assertEqual({t.text for t in seen[0][1:]}, {typed})

    def test_only_a_place_without_marks_is_written_again(self):
        few = self._tokens(29)
        self.assertIs(self.engine._with_marks(None, few), few)
        marked = self._tokens(20) + [_token(",", 8.1, 0.0)] + self._tokens(45)[20:]
        self.assertIs(self.engine._with_marks(None, marked), marked)
        front = [_token(" Well", 0.0), _token(",", 0.05, 0.0)]
        self.assertTrue(self._pass(front + self._tokens(60)[1:], 24.5).startswith("Well, we went to"))
        self.assertGreater(self.written[0][0][0], 0.4)                  # from behind the comma on

    def test_the_next_pass_remembers(self):
        first = self._pass(self._tokens(40), 16.3)
        self.assertEqual(len(self.written), 1)
        # The listen behind the key: 12 words more. Nothing is written again, and nothing is lost.
        last = self._pass(self._tokens(52), 21.1)
        self.assertEqual(len(self.written), 1)
        self.assertEqual(last.split()[:34], first.split()[:34])
        self.assertIn("was late again. And nobody", last)
        # Much more behind it: only that.
        self.assertIn("not mind. And later", self._pass(self._tokens(len(self.TEXT)), 29.0 + 3.0))
        self.assertEqual(len(self.written), 2)
        self.assertGreater(self.written[1][0][0], 8.0)

    def test_it_remembers_behind_a_cut_too(self):
        self._pass(self._tokens(60), 24.5)
        cut = self.TEXT.index("and", 12)                     # the clip begins later now
        typed = self._pass(self._tokens(60, first=cut), 24.5 - cut * 0.4, first=cut)
        self.assertEqual(len(self.written), 1)
        self.assertIn("was late again. And nobody", typed)

    def test_another_dictation_does_not_remember(self):
        self._pass(self._tokens(60), 24.5)
        other = [_token(f" {w}x", n * 0.4 + 0.2, 0.32) for n, w in enumerate(self.TEXT[:60])]
        self._pass(other, 24.5)
        self.assertEqual(len(self.written), 2)
        slower = [_token(t.text, t.start * 1.7, 0.32) for t in self._tokens(60)]
        self._pass(slower, 42.0)
        self.assertEqual(len(self.written), 3)

    def test_the_end_of_a_pass_is_not_remembered(self):
        # A recording ends in a period, whether the sentence does or not.
        self._pass(self._tokens(40), 16.3)
        kept, upto = self.engine._marked
        self.assertLess(max(t.end for t in kept), 14.9)
        self.assertAlmostEqual(upto, 14.8, delta=0.1)

    def test_trouble_costs_nothing(self):
        words = self._tokens(60)
        with mock.patch.object(flow, "_write_pieces", side_effect=RuntimeError("no")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertIs(self.engine._with_marks(np.zeros((1, 306, 4)), words), words)

    def test_talking_on_ends_it(self):
        with mock.patch.object(flow, "_write_pieces", side_effect=flow._TalkedOn()):
            with self.assertRaises(flow._TalkedOn):
                self.engine._with_marks(np.zeros((1, 306, 4)), self._tokens(60))
        self.assertEqual(self.engine._marked[0], ())                    # as if it had never run


if __name__ == "__main__":
    unittest.main()

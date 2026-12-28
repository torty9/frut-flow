"""Words the speech model left without their end ("a conspicu pulpit"). It is asked again
about the steps it jumped over, and only what it is sure of is put back.

No model and no recording: the fake below "hears" what a test puts into each step of 80 ms,
and like the real one it expects a piece only behind the piece it belongs to.
"""

from __future__ import annotations

import io
import sys
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    import mlx.core as _mx
    from parakeet_mlx import rnnt as _rnnt
    from parakeet_mlx.alignment import (AlignedToken, sentences_to_result,
                                        tokens_to_sentences)
except ImportError:
    _mx = None

WORDS = frozenset("""a we saw the and was seen sat in on it conspicuous conspicuously pulpit pulpits
    author authority approximate configure form norm normal permanent promote condor
    repentance venerable she walked""".split())
PIECES = ["▁a", "▁we", "▁saw", "▁the", "▁and", "▁was", "▁in", "▁cons", "p", "ic", "u", "ous",
          "▁pul", "pit", "s", ".", ",", "▁auth", "or", "▁app", "ro", "x", "im", "▁ven", "er", "able",
          "▁re", "pent", "ance", "▁pro", "mo", "te", "▁Cons", "'", "t", "▁did", "n", "ly"]
NUMPY = types.SimpleNamespace(
    array=np.array, argmax=np.argmax, max=np.max,
    softmax=lambda x, axis: np.exp(x) / np.exp(x).sum(axis=axis, keepdims=True))


class Token:
    """parakeet_mlx's AlignedToken, as far as anyone here looks."""

    def __init__(self, id, text, start, duration):  # noqa: A002
        self.id, self.text, self.start, self.duration = id, text, start, duration
        self.end = start + duration


class Model:
    """Knows PIECES. `sound` is {step: {piece: its share}}; what is left is "nothing more"."""

    time_ratio, vocabulary = 0.08, PIECES

    def __init__(self, sound, steps=40):
        self.asked = []
        size = len(PIECES) + 1
        self.features = np.zeros((1, steps, size + 5))
        for step in range(steps):
            shares = np.full(size, 1e-6)
            for piece, share in sound.get(step, {}).items():
                shares[PIECES.index(piece)] = share
            shares[-1] = max(1e-6, 1 - shares[:-1].sum())
            self.features[0, step, :size] = np.log(shares)
        self.joint = types.SimpleNamespace(enc=lambda x: x, pred=lambda x: x, joint_net=[])

    def decoder(self, ids, state):
        if ids is None:
            return None, "start"
        assert state == "start"
        self.asked.append([PIECES[i] for i, in ids.tolist()])
        return np.zeros((len(ids), 1, self.features.shape[2])), None


def tokens(*pieces):
    """("▁cons", step, jump) ... as the decoder hands them over."""
    return [Token(PIECES.index(p), p.replace("▁", " "), step * 0.08, jump * 0.08)
            for p, step, jump in pieces]


CUT = (("▁a", 0, 1), ("▁cons", 1, 3), ("p", 4, 2), ("ic", 6, 2), ("u", 8, 2),
       ("▁pul", 10, 1), ("pit", 11, 2), (".", 13, 1))


class CutWordsCase(unittest.TestCase):
    def setUp(self):
        for name, value in (("_ENGLISH_WORDS", WORDS), ("_NEWER_WORDS", frozenset(("config",)))):
            patch = mock.patch.object(flow, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def finish(self, pieces, sound):
        """What the words are afterwards, and the model that was (or was not) asked."""
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine._mx, engine.model = NUMPY, Model(sound)
        self.log = io.StringIO()
        with redirect_stdout(self.log):
            self.found = engine._finish_words(engine.model.features, tokens(*pieces))
        return "".join(t.text for t in self.found).strip(), engine.model


class LostEndsComeBackTests(CutWordsCase):
    def test_the_end_the_model_jumped_over(self):
        text, model = self.finish(CUT, {8: {"ous": 1.0}})
        self.assertEqual(text, "a conspicuous pulpit.")
        self.assertEqual(model.asked, [["▁a", "▁cons", "p", "ic", "u"]])    # no further than needed
        self.assertIn("put back", self.log.getvalue())
        self.assertNotIn("conspic", self.log.getvalue())         # the log keeps no words

    def test_wherever_in_the_jump_it_was(self):
        text, _model = self.finish(CUT, {9: {"ous": 0.97}})
        self.assertEqual(text, "a conspicuous pulpit.")

    def test_it_takes_its_place_in_time(self):
        self.finish(CUT, {9: {"ous": 1.0}})
        end = self.found[5]
        self.assertEqual((end.text, round(end.start / 0.08), round(end.end / 0.08)), ("ous", 9, 10))
        starts = [t.start for t in self.found]
        self.assertEqual(starts, sorted(starts))

    def test_before_a_comma_at_the_end_and_twice(self):
        cut = CUT[1:5]
        self.assertEqual(self.finish(cut + ((",", 10, 1), ("▁and", 11, 1)), {8: {"ous": 1.0}})[0],
                         "conspicuous, and")
        self.assertEqual(self.finish(cut, {8: {"ous": 1.0}})[0], "conspicuous")
        again = (("▁and", 20, 2), ("▁was", 22, 2), ("▁ven", 24, 2), ("er", 26, 3), ("▁pul", 29, 2),
                 ("pit", 31, 2))
        text, model = self.finish(CUT[:-1] + again, {8: {"ous": 1.0}, 27: {"able": 0.99}})
        self.assertEqual(text, "a conspicuous pulpit and was venerable pulpit")
        self.assertEqual(len(model.asked), 1)                    # both in one go


class NothingElseChangesTests(CutWordsCase):
    def same(self, pieces, sound, asked=True):
        text, model = self.finish(pieces, sound)
        self.assertEqual(text, "".join(p for p, _s, _j in pieces).replace("▁", " ").strip())
        self.assertEqual(bool(model.asked), asked)
        self.assertEqual(self.log.getvalue(), "")

    AUTH = (("▁the", 0, 2), ("▁auth", 2, 3), ("▁was", 5, 2))
    APPROX = (("▁the", 0, 2), ("▁app", 2, 2), ("ro", 4, 2), ("x", 6, 3), ("▁was", 9, 2))

    def test_what_was_said_short_on_purpose(self):
        self.same(self.AUTH, {})                        # "author" would be one: nothing to hear
        self.same(self.APPROX, {}, asked=False)         # no single piece makes a word of it

    def test_a_hunch_is_not_enough(self):
        self.same(CUT, {8: {"ous": 0.6}})
        self.same(self.AUTH, {3: {"or": 0.8}})

    def test_two_ends_that_would_both_do(self):
        self.same(CUT, {8: {"ous": 0.5, "s": 0.5}})

    def test_what_makes_no_word_of_it(self):
        self.same(self.AUTH, {3: {"im": 1.0}})                       # "authim"

    def test_the_next_word_is_not_its_end(self):
        self.same(CUT, {9: {"▁pul": 1.0}})
        self.same(CUT, {9: {".": 1.0}})

    def test_what_comes_after_the_jump_was_asked_for(self):
        self.same(CUT, {10: {"ous": 1.0}})

    def test_without_a_jump_there_is_nothing_to_ask(self):
        self.same(CUT[:4] + (("u", 8, 0),) + CUT[5:], {8: {"ous": 1.0}}, asked=False)

    def test_words_names_and_short_ones_are_never_asked_about(self):
        sure = {step: {"s": 1.0} for step in range(40)}
        for pieces in ((("▁a", 0, 1), ("▁pul", 1, 1), ("pit", 2, 3)),                # a word
                       (("▁Cons", 0, 2), ("p", 2, 2), ("ic", 4, 2), ("u", 6, 3)),    # a name, perhaps
                       (("▁pro", 0, 3), ("▁was", 3, 1)),                             # three letters
                       (("▁did", 0, 2), ("n", 2, 0), ("'", 2, 0), ("t", 2, 3))):
            with self.subTest(pieces=pieces):
                self.same(pieces, sure, asked=False)

    def test_another_language(self):
        """Half the words unknown: not cut words, but words this list does not know."""
        foreign = tuple(x for i in range(0, 24, 6) for x in (
            ("▁the", i, 1), ("▁ven", i + 1, 1), ("er", i + 2, 3)))
        self.same(foreign, {step: {"able": 1.0} for step in range(40)}, asked=False)

    def test_without_a_word_list(self):
        """Windows has none."""
        with mock.patch.object(flow, "_ENGLISH_WORDS", frozenset()):
            self.same(CUT, {8: {"ous": 1.0}}, asked=False)
            self.assertEqual(self.finish(CUT[1:5], {8: {"ous": 1.0}})[0], "conspicu")

    def test_trouble_costs_no_word(self):
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine._mx, engine.model = NUMPY, types.SimpleNamespace(vocabulary=PIECES)
        heard = tokens(*CUT)
        with redirect_stdout(io.StringIO()) as log:
            self.assertIs(engine._finish_words(np.zeros((1, 40, 8)), heard), heard)
            self.assertEqual(engine._finish_words(None, []), [])
        self.assertIn("couldn't look", log.getvalue())


class CutWordsTests(CutWordsCase):
    def test_which_words_may_have_lost_their_end(self):
        for text, want in (("a conspicu pulpit", {1: "conspicu"}), ("the config was seen", {}),
                           ("we saw it , a vener .", {5: "vener"}), ("Conspicu", {}),
                           ("a vener conspicu pulpit", {}),             # too many for English
                           ("we saw a zebu", {}),                       # no piece helps
                           ("we saw GPUS in x2ab and", {}), ("", {})):
            with self.subTest(text=text):
                pieces = [" " + w if w.isalnum() else w for w in text.split()]
                self.assertEqual(flow._cut_words(pieces, PIECES), want)


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class WithTheLibraryTests(CutWordsCase):
    def test_the_decoder_takes_a_sequence_time_first(self):
        """What _finish_words asks in one go is what the decoding loop asks step by step."""
        _mx.random.seed(4)
        net = _rnnt.PredictNetwork(_rnnt.PredictArgs(True, 12, _rnnt.PredictNetworkArgs(8, 2)))
        ids = [3, 1, 4, 1, 5, 9, 2, 6]
        _out, start = net(None, None)
        at_once, _state = net(_mx.array([[i] for i in ids]), start)
        at_once, state = np.array(at_once)[:, 0], start
        for i, token in enumerate(ids):
            out, state = net(_mx.array([[token]]), state)
            np.testing.assert_allclose(at_once[i], np.array(out[0, 0]), atol=1e-3)
        self.assertGreater(abs(at_once[1] - at_once[3]).max(), 0.01)    # the same piece, later

    def test_a_decoded_clip_gets_the_end_back(self):
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine._mx, engine._encoder_type = _mx, _mx.float32
        engine._get_logmel = lambda audio, _config: audio
        engine._toks_to_sents, engine._sents_to_result = tokens_to_sentences, sentences_to_result
        fake = Model({8: {"ous": 1.0}})
        engine.model = types.SimpleNamespace(
            preprocessor_config=None, vocabulary=PIECES, time_ratio=0.08, joint=fake.joint,
            encoder=lambda mel: (_mx.array(fake.features, _mx.float32), None),
            decode=lambda *a: ([[AlignedToken(t.id, t.text, t.start, t.duration)
                                 for t in tokens(*CUT)]], None),
            decoder=lambda ids, state: (None, state) if ids is None else (
                _mx.zeros((len(ids), 1, fake.features.shape[2])), None))
        with redirect_stdout(io.StringIO()):
            result = engine._decode(np.zeros(16, np.float32))
        self.assertEqual(result.text, "a conspicuous pulpit.")


if __name__ == "__main__":
    unittest.main()

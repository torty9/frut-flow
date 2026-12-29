"""The last listening after the key: the speech model's decoder on the processor, which remembers what it
wrote in the pause (_Writer), and the encoder's small steps put together (_join_small_steps). Both have to
give what the slow way gives, to the piece and to the bit."""
from __future__ import annotations

import gc
import io
import sys
import time
import types
import unittest
import weakref
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402
from tests import test_work_in_pauses as pauses  # noqa: E402

try:
    import mlx.core as mx
    import mlx.nn as nn
    from parakeet_mlx.conformer import Conformer, ConformerArgs
    from parakeet_mlx.rnnt import (JointArgs, JointNetwork, JointNetworkArgs, PredictArgs,
                                   PredictNetwork, PredictNetworkArgs)
except Exception:  # noqa: BLE001  Windows, or an Intel Mac
    mx = None


def network(seed, wide=8, layers=2, max_symbols=10, activation="relu"):
    """A small random speech decoder that has something to say."""
    mx.random.seed(seed)
    words = [f"▁w{i}" for i in range(14)]
    model = types.SimpleNamespace(
        vocabulary=words, durations=[0, 1, 2, 3, 4], max_symbols=max_symbols, time_ratio=0.08,
        decoder=PredictNetwork(PredictArgs(True, len(words), PredictNetworkArgs(wide, layers))),
        joint=JointNetwork(JointArgs(len(words), words, JointNetworkArgs(wide, activation, wide, wide), 5)))
    for net in (model.decoder, model.joint):
        net.update(nn.utils.tree_map(lambda p: p * 4, net.parameters()))
    return model


def as_the_app_stores_it(model):
    """16 bits, the joint network in 8, and the matrices _use_fast_decoder converts."""
    for net in (model.decoder, model.joint):
        net.set_dtype(mx.bfloat16)
    nn.quantize(model.joint, group_size=64, bits=8, class_predicate=lambda _p, m: isinstance(m, nn.Linear))
    first, *others = model.decoder.prediction["dec_rnn"].lstm
    for layer, name in ((first, "Wh"), *((other, n) for other in others for n in ("Wx", "Wh"))):
        layer[name] = layer[name].astype(mx.float32)
    mx.eval(model.decoder.parameters(), model.joint.parameters())
    return model


def sound(seed, steps=60, wide=8):
    return mx.random.normal((1, steps, wide), key=mx.random.key(seed)) * 3


def tokens(result):
    return [(t.id, t.start, t.duration, t.text) for t in result[0][0]]


@unittest.skipIf(mx is None, "needs parakeet-mlx")
class TheWriterTests(unittest.TestCase):
    def _writer(self, model):
        writer = flow._Writer(model)
        writer.remember(True)
        return writer

    def test_the_same_pieces_as_on_the_gpu(self):
        said = 0
        for seed in range(12):
            model = network(seed, layers=1 + seed % 2, max_symbols=(10, 1, 3)[seed % 3])
            features, writer = sound(seed), self._writer(model)
            want = tokens(flow._tdt_greedy_decode(model, features))
            for _again in range(2):
                self.assertEqual(tokens(flow._tdt_greedy_decode(model, features, None, writer)), want, seed)
            said += len(want)
        self.assertGreater(said, 200)

    def test_the_same_with_the_weights_as_they_are_stored(self):
        for seed in range(6):
            model, features = as_the_app_stores_it(network(seed, wide=64)), sound(seed, wide=64)
            want = tokens(flow._tdt_greedy_decode(model, features))
            self.assertGreater(len(want), 10)
            self.assertEqual(tokens(flow._tdt_greedy_decode(model, features, None, self._writer(model))), want)

    def test_what_it_has_written_before_it_does_not_work_out_again(self):
        model, features = network(3), sound(3, 120)
        writer = self._writer(model)
        found = flow._tdt_greedy_decode(model, features[:, :100], None, writer)[0][0]
        before = writer.places
        self.assertEqual(before, len(found))
        with mock.patch.object(writer, "_behind", side_effect=AssertionError("worked out again")):
            flow._tdt_greedy_decode(model, features[:, :100], None, writer)
        whole = flow._tdt_greedy_decode(model, features, None, writer)[0][0]
        self.assertEqual(writer.places - before, len(whole) - len(found))       # only what was added
        self.assertEqual(tokens([[whole]]), tokens(flow._tdt_greedy_decode(model, features)))

    def test_it_writes_only_while_a_dictation_goes_on(self):
        model = network(1)
        writer = flow._Writer(model)
        with mock.patch.object(writer, "write", wraps=writer.write) as write:
            for on, times in ((None, 0), (True, 1), (False, 1)):
                if on is not None:
                    writer.remember(on)
                flow._tdt_greedy_decode(model, sound(1), None, writer)
                self.assertEqual(write.call_count, times)
        self.assertIsNone(writer.known)

    def test_it_does_not_remember_without_end(self):
        model = network(2)
        writer = self._writer(model)
        writer.PLACES = 50
        for seed in range(20):
            flow._tdt_greedy_decode(model, sound(seed), None, writer)
            self.assertLess(writer.places, 50 + 600)
        want = tokens(flow._tdt_greedy_decode(model, sound(5)))
        self.assertEqual(tokens(flow._tdt_greedy_decode(model, sound(5), None, writer)), want)

    def test_talking_on_ends_it_and_what_it_knows_stays_true(self):
        model, asked = network(1), []
        writer = self._writer(model)
        with mock.patch.object(flow._AHEAD, "wanted", lambda: asked.append(1) or len(asked) < 5, create=True):
            with self.assertRaises(flow._TalkedOn):
                flow._tdt_greedy_decode(model, sound(1, 200), None, writer)
        self.assertEqual(len(asked), 5)
        self.assertGreater(writer.places, 0)
        self.assertEqual(tokens(flow._tdt_greedy_decode(model, sound(1, 200), None, writer)),
                         tokens(flow._tdt_greedy_decode(model, sound(1, 200))))

    def test_the_second_choices_are_the_same(self):
        checked = 0
        for seed in range(6):
            model, features = network(seed), sound(seed)
            writer = self._writer(model)
            a, b = (flow._rivals_by_word(flow._tdt_greedy_decode(model, features, None, w)[0][0])
                    for w in (None, writer))
            self.assertEqual([r[:3] for r in a], [r[:3] for r in b])
            for x, y in zip(a, b):
                if x[2] is None:                         # a way to ask the ear
                    x, y = (0, 0, 0, x[3]("w3 w4") or 0.0), (0, 0, 0, y[3]("w3 w4") or 0.0)
                checked += 1
                self.assertAlmostEqual(x[3], y[3], delta=0.01)
        self.assertGreater(checked, 20)

    def test_a_pass_nobody_asked_about_is_gone_at_once(self):
        model = network(1)
        writer = self._writer(model)
        gc.disable()                                     # (as while the microphone is on)
        self.addCleanup(gc.enable)
        for ask in (False, True):
            found = flow._tdt_greedy_decode(model, sound(1), None, writer)[0][0]
            look = weakref.ref(found[0].look)
            if ask:
                self.assertIsInstance(found[0].look(), dict)
            self.assertIsNotNone(look())
            del found
            self.assertIsNone(look(), ask)

    def test_another_kind_of_network_stays_on_the_gpu(self):
        with self.assertRaises(ValueError):
            flow._Writer(network(1, activation="tanh"))
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine._mx, model = mx, network(1, activation="tanh")
        engine.model = type("ParakeetTDT", (), {})()
        vars(engine.model).update(vars(model), decode_greedy="the library's")
        engine._use_fast_decoder()
        self.assertIsNone(engine.writer)
        self.assertEqual(tokens(engine.model.decode_greedy(sound(1))), tokens(flow._tdt_greedy_decode(model, sound(1))))


@unittest.skipIf(mx is None, "needs parakeet-mlx")
class JoinedStepsTests(unittest.TestCase):
    def _encoder(self, kind=None):
        mx.random.seed(4)
        encoder = Conformer(ConformerArgs(
            feat_in=32, n_layers=2, d_model=64, n_heads=4, ff_expansion_factor=2, subsampling_factor=8,
            self_attention_model="rel_pos", subsampling="dw_striding", conv_kernel_size=9,
            subsampling_conv_channels=16, pos_emb_max_len=500, use_bias=False))
        for layer in encoder.layers:
            norm = layer.conv.batch_norm
            norm.running_mean, norm.running_var = mx.random.normal((64,)), mx.random.uniform(0.1, 3.0, (64,))
        encoder.eval()
        encoder.set_dtype(kind or mx.float16)
        mx.eval(encoder.parameters())
        return encoder

    def _kinds(self, encoder):
        return {(type(layer).__qualname__, type(layer.conv).__qualname__) for layer in encoder.layers}

    def test_the_same_to_the_bit(self):
        encoder = self._encoder()
        clips = [mx.random.normal((1, n, 32), key=mx.random.key(n)).astype(mx.float16) for n in (40, 133, 700)]
        want = [encoder(x)[0] for x in clips]
        mx.eval(want)
        self.assertTrue(flow._join_small_steps(encoder))
        self.assertNotEqual(self._kinds(encoder), {("ConformerBlock", "Convolution")})
        for a, x in zip(want, clips):
            self.assertTrue(mx.array_equal(a, encoder(x)[0]).item())

    def test_other_numbers_and_it_stays_as_it_was(self):
        real = mx.conv1d
        encoder = self._encoder()
        with mock.patch.object(mx, "conv1d", lambda *a, padding=0, **k: real(*a, padding=padding, **k)
                               * (1.001 if padding else 1.0)):
            self.assertFalse(flow._join_small_steps(encoder))
        self.assertEqual(self._kinds(encoder), {("ConformerBlock", "Convolution")})

    def test_another_kind_of_encoder_stays_as_it_was(self):
        encoder = self._encoder()
        encoder.layers[1].conv.batch_norm.train()
        self.assertFalse(flow._join_small_steps(encoder))
        self.assertEqual(self._kinds(encoder), {("ConformerBlock", "Convolution")})
        for odd in (None, object(), types.SimpleNamespace(layers=[]),
                    types.SimpleNamespace(layers=[types.SimpleNamespace(self_attn=1)])):
            self.assertFalse(flow._join_small_steps(odd))

    def test_the_gpu_need_not_count_the_batches(self):
        class Model(nn.Module):
            def __init__(self):
                super().__init__()
                self.up = nn.Linear(64, 128)
        model = Model()
        nn.quantize(model, group_size=64, bits=8)
        mx.eval(model.parameters())
        real, given = mx.gather_qmm, []
        ticks = iter([t for k in range(8) for t in (k, k + (0.001 if k % 2 else 0.01))])
        with mock.patch.object(mx, "gather_qmm", lambda x, *a, **k: given.append(k) or real(x, *a, **k)), \
                mock.patch.object(flow, "time", mock.Mock(perf_counter=lambda: next(ticks))):
            self.assertTrue(flow._use_neural_accelerators(model))
            model.up(mx.zeros((1, 50, 64)))
        for name in ("lhs_indices", "rhs_indices"):
            self.assertEqual(given[-1][name].tolist(), [0])
        self.assertEqual({k for k, _v in nn.utils.tree_flatten(model.parameters())},
                         {"up.weight", "up.bias", "up.scales", "up.biases"})     # nothing twice


class RemembersEverything:
    """A writer that only notes when it was told to remember, and to forget."""

    def __init__(self):
        self.told = []

    def remember(self, on):
        self.told.append(on)


class WhileYouTalkTests(pauses._WorkerCase):
    LONG = pauses.WorkAheadTests.LONG

    def _engine(self, **kw):
        engine = pauses.Engine(**kw)
        engine.writer = RemembersEverything()
        return engine

    def test_it_remembers_from_key_down_until_the_text_is_typed(self):
        app = self._app(self._engine())
        self._dictate(app, pauses.clip(0.6, pauses.voice(1.0), 0.5), pauses.room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone140"])
        self.assertEqual(app.transcriber.writer.told, [True, False])

    def test_the_end_of_a_long_one_is_tried_in_the_pause(self):
        app = self._app(self._engine())
        self._dictate(app, pauses.clip(*self.LONG), pauses.room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone100 tone200 tone140 tone240"])
        (_a, whole), (kind, tried), (_c, end) = app.transcriber.calls
        self.assertEqual(kind, "ahead")
        self.assertLess(tried, 6.1 * pauses.RATE)
        self.assertGreater(end, tried)                       # from the same moment on, to the very end
        self.assertEqual(end - tried, int(8.7 * pauses.RATE) + int(0.3 * pauses.RATE) - whole)

    def test_a_short_one_needs_no_such_try(self):
        app = self._app(self._engine())
        self._dictate(app, pauses.clip(0.6, pauses.voice(1.0), 0.5), pauses.room(0.3, seed=9))
        self.assertEqual(self._kinds(app.transcriber), ["ahead", "clip"])

    def test_the_key_does_not_wait_for_the_try(self):
        engine = self._engine()
        app, hear = self._app(engine), engine.transcribe

        def slow_from_the_second_on(audio, **kw):
            engine.seconds = 5.0 if len(engine.calls) == 1 else 0.0
            return hear(audio, **kw)
        engine.transcribe = slow_from_the_second_on
        began = time.monotonic()
        self._dictate(app, pauses.clip(*self.LONG), pauses.room(0.3, seed=9),
                      before_release=lambda: self.assertTrue(pauses._wait(lambda: len(engine.calls) == 2)))
        self.assertLess(time.monotonic() - began, 3.0)
        self.assertEqual(engine.given_up, 1)
        self.assertEqual(self.typed, ["tone100 tone200 tone140 tone240"])


if __name__ == "__main__":
    unittest.main()

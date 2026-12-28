"""The shortcut to the neural accelerators of an M5 and later (_use_neural_accelerators) is
only taken where it is faster AND gives the numbers MLX's own way gives. We can't try every
chip there is or will be, so the app finds out by itself when it starts."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

try:
    import mlx.core as mx
    import mlx.nn as nn
except ImportError:
    mx = nn = None


@unittest.skipIf(mx is None, "needs mlx")
class AChipWeNeverSaw(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mx.set_default_device, mx.default_device())
        mx.set_default_device(mx.cpu)

    def _model(self):
        class Model(nn.Module):
            def __init__(self):
                super().__init__()
                self.up, self.down = nn.Linear(64, 128), nn.Linear(128, 64, bias=False)
        model = Model()
        nn.quantize(model, group_size=64, bits=8)
        mx.eval(model.parameters())
        return model

    def _kinds(self, own_ms, shortcut_ms, gather=None):
        """Run it on a chip where the two ways take this long and gather_qmm is `gather`."""
        ticks, now = [], 0.0
        for ms in (own_ms, shortcut_ms) * 4:
            ticks += [now, now + ms / 1000]
            now += 1.0
        model, clock = self._model(), mock.Mock(perf_counter=mock.Mock(side_effect=ticks))
        real = mx.gather_qmm
        with mock.patch.object(flow, "time", clock), mock.patch("builtins.print") as said, \
                mock.patch.object(mx, "gather_qmm", (lambda x, *a, **k: gather(real(x, *a, **k)))
                                  if gather else real):
            used = flow._use_neural_accelerators(model)
        plain = [type(m) is nn.QuantizedLinear for m in (model.up, model.down)]
        self.assertEqual(plain, [not used] * 2)          # all of them or none
        return used, said.call_count, model

    def test_faster_and_the_same_numbers_is_used(self):
        used, said, model = self._kinds(1.0, 0.5)
        self.assertEqual((used, said), (True, 0))
        x = mx.random.normal((1, 50, 64), key=mx.random.key(1))
        with_it = model.up(x)
        model.up.__class__ = nn.QuantizedLinear
        self.assertLess(mx.abs(with_it - model.up(x)).max().item(), 1e-3)

    def test_not_faster_is_left_alone(self):
        for shortcut_ms in (0.9, 1.0, 3.0):
            self.assertEqual(self._kinds(1.0, shortcut_ms)[:2], (False, 0))

    def test_faster_but_wrong_is_left_alone(self):
        def wrong_at(rows, how):
            return lambda y: how(y) if y.shape[1] == rows else y
        for rows in (33, 77, 256):
            for how in (lambda y: y * 1.2, lambda y: y * mx.nan, lambda y: y[:, ::-1],
                        lambda y: mx.zeros_like(y)):
                self.assertEqual(self._kinds(1.0, 0.5, wrong_at(rows, how))[:2], (False, 1), rows)


if __name__ == "__main__":
    unittest.main()

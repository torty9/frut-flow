"""No number behind the end of the sound is ever read (flow._read_no_sound_behind_the_end)."""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402

try:
    import mlx.core as mx
    import numpy as np
    from parakeet_mlx import audio as sound
except Exception:  # noqa: BLE001  Windows
    mx = None


@unittest.skipIf(mx is None, "needs parakeet-mlx")
class EndOfTheSoundTests(unittest.TestCase):
    LENGTHS = (16100, 16159, 16399, 53056, 16000)      # only the last is a multiple of 160

    @classmethod
    def setUpClass(cls):
        importlib.reload(sound)
        cls.original = staticmethod(sound.stft)
        flow._read_no_sound_behind_the_end()
        cls.args = sound.PreprocessArgs(
            sample_rate=16000, normalize="per_feature", window_size=0.025, window_stride=0.01,
            window="hann", features=128, n_fft=512, dither=1e-5)

    @staticmethod
    def _litter(size):
        """Leave memory full of "not a number" behind, for whoever comes next."""
        old = [mx.array(np.full(n, np.nan, np.float32)) + 0          # (mx.full shares one number)
               for n in (size, size + 256, size + 512, size + 1000, size + 4096) for _ in range(5)]
        mx.eval(old)
        del old

    def test_what_lies_behind_the_end_does_not_matter(self):
        rng = np.random.default_rng(3)
        for size in self.LENGTHS:
            wave = (rng.standard_normal(size) * 0.05).astype(np.float32)
            for _ in range(4):
                self._litter(size)
                mel = sound.get_logmel(mx.array(wave), self.args)
                self.assertTrue(mx.isfinite(mel).all().item(), size)

    def test_the_library_does_read_it(self):
        # If this fails the library is put right, and all of this can go.
        ruined, fixed = 0, sound.stft
        sound.stft = self.original
        try:
            wave = mx.array((np.random.default_rng(3).standard_normal(16100) * 0.05).astype(np.float32))
            for _ in range(12):
                self._litter(16100)
                ruined += not mx.isfinite(sound.get_logmel(wave, self.args)).all().item()
        finally:
            sound.stft = fixed
        self.assertGreater(ruined, 0)

    def test_the_same_slices_as_before(self):
        mx.clear_cache()
        rng = np.random.default_rng(4)
        for size in self.LENGTHS:
            wave = mx.array((rng.standard_normal(size) * 0.05).astype(np.float32))
            window = sound.hanning(400).astype(mx.float32)
            old, new = (f(wave, 512, 160, 400, window) for f in (self.original, sound.stft))
            self.assertEqual(old.shape, new.shape)
            self.assertTrue(mx.allclose(mx.abs(old), mx.abs(new), atol=1e-5).item(), size)

    def test_it_is_put_in_once(self):
        first = sound.stft
        flow._read_no_sound_behind_the_end()
        self.assertIs(sound.stft, first)


class UnknownSignTests(unittest.TestCase):
    def test_unk_is_never_typed(self):
        self.assertEqual(flow.strip_asr_hallucinations("<unk>" * 400), "")
        self.assertEqual(flow.strip_asr_hallucinations("Send it to <unk> Anna."), "Send it to Anna.")
        self.assertEqual(str(flow.clean("<unk><unk>", {**flow.DEFAULT_CONFIG, "cleanup": "none"})), "")


if __name__ == "__main__":
    unittest.main()

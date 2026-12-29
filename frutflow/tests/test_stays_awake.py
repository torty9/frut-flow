"""Between the pass in a pause and the key the GPU is kept from resting (FlowApp._wait_awake)."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402
from tests import test_work_in_pauses as pauses  # noqa: E402


class StaysAwakeTests(pauses._WorkerCase):
    def _engine(self, how=None):
        engine = pauses.Engine()
        engine.jobs = []

        def stay_awake():
            engine.jobs.append(time.monotonic())
            time.sleep(0.001)
            return how is None or how()
        engine.stay_awake = stay_awake
        return engine

    def _hold(self, app, *parts, quiet=0.0):
        self._dictate(app, *parts, before_release=lambda: time.sleep(quiet))

    def test_from_the_pass_until_the_key(self):
        engine = self._engine()
        app = self._app(engine)
        self._hold(app, pauses.clip(0.6, pauses.voice(1.0), 0.5), quiet=0.2)
        self.assertEqual(self.typed, ["tone140"])
        self.assertGreater(len(engine.jobs), 50)
        gaps = [b - a for a, b in zip(engine.jobs, engine.jobs[1:])]
        self.assertLess(sorted(gaps)[len(gaps) * 9 // 10], 0.02)

    def test_not_for_longer_than_a_second(self):
        engine = self._engine()
        app = self._app(engine)
        app._AWAKE_SECONDS = 0.15
        self._hold(app, pauses.clip(0.6, pauses.voice(1.0), 0.5), quiet=0.6)
        self.assertGreater(len(engine.jobs), 10)
        self.assertLess(engine.jobs[-1] - engine.jobs[0], 0.25)

    def test_not_while_you_talk(self):
        engine = self._engine()
        app = self._app(engine)
        self._hold(app, pauses.clip(0.6, pauses.voice(1.0), 0.5), pauses.voice(0.5))
        before = len(engine.jobs)
        engine.jobs.clear()
        self._hold(app, pauses.clip(0.6, pauses.voice(1.0)), quiet=0.2)       # no pause at all
        self.assertGreater(before, 0)
        self.assertEqual(engine.jobs, [])

    def test_not_in_low_power_mode_or_with_another_engine(self):
        engine = self._engine(lambda: False)
        self._hold(self._app(engine), pauses.clip(0.6, pauses.voice(1.0), 0.5), quiet=0.1)
        self.assertLess(len(engine.jobs), 15)                # asked once in 20 ms, and it sleeps
        self._hold(self._app(pauses.Engine()), pauses.clip(0.6, pauses.voice(1.0), 0.5), quiet=0.1)
        self.assertEqual(self.typed, ["tone140"] * 2)

    def test_a_failure_costs_nothing_and_ends_it(self):
        def broken():
            raise RuntimeError("no such kernel")
        engine = self._engine(broken)
        app = self._app(engine)
        self._hold(app, pauses.clip(0.6, pauses.voice(1.0), 0.5), quiet=0.1)
        self.assertEqual(self.typed, ["tone140"])
        self.assertEqual(len(engine.jobs), 1)
        self.assertFalse(app._ahead_failed)

    @unittest.skipUnless(sys.platform == "darwin", "MLX")
    def test_the_real_job_is_a_short_one(self):
        import mlx.core as mx
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine._mx = mx
        if not engine.stay_awake():                          # (compiled)
            self.skipTest("Low Power Mode is on")
        with mock.patch.dict(sys.modules, {"Foundation": mock.MagicMock()}):
            self.assertFalse(engine.stay_awake())            # there Low Power Mode is on
        took = []
        for _ in range(20):
            began = time.perf_counter()
            engine.stay_awake()
            took.append(time.perf_counter() - began)
        self.assertLess(min(took), 0.01)


if __name__ == "__main__":
    unittest.main()

"""Regression tests for the 2026-12 lifecycle audit: microphone stop hangs,
status during a slow stop, the hands-free latch after a failed open, the lost
key-up backstop, synthetic keystrokes, log timestamps and the launcher.

Like test_lifecycle.py these build FlowApp / Recorder without __init__ and use
fakes for the stream, so no audio device, event tap or window is touched.
"""

from __future__ import annotations

import io
import queue
import re
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402


def _quiet():
    return redirect_stdout(io.StringIO())


def _app(recorder=None, *, mode="hold"):
    app = flow.FlowApp.__new__(flow.FlowApp)
    app.cfg = {"mode": mode, "min_seconds": 0.0, "play_sounds": False}
    app._state_lock = threading.RLock()
    app._capture_q = queue.SimpleQueue()
    app._capture_requested = False
    app._capture_generation = 0
    app._locked = False
    app._key_down = False
    app._last_toggle = 0.0
    app._record_started = 0.0
    app._warned_capture = False
    app._work_q = queue.Queue(maxsize=5)
    app._processing_started = None
    app._refresh_audio_if_pending = mock.Mock()
    app.statuses = []
    app._set_status = lambda glyph, label: app.statuses.append(glyph)
    app.recorder = recorder or types.SimpleNamespace(
        recording=False, wedged=False, closing=False)
    return app


def _queued(app):
    out = []
    while True:
        try:
            out.append(app._capture_q.get_nowait())
        except queue.Empty:
            return out


class FakeSd:
    class CallbackStop(Exception):
        pass

    def __init__(self):
        self.reinits = 0

    def _terminate(self):
        self.reinits += 1

    def _initialize(self):
        pass


def _recorder(stream=None):
    rec = flow.Recorder.__new__(flow.Recorder)
    rec._sd = FakeSd()
    rec.sample_rate = flow.SAMPLE_RATE
    rec._lock = threading.Lock()
    rec._frames_lock = threading.Lock()
    rec._audio_flowing = threading.Event()
    rec._audio_flowing.set()
    rec._frames = [flow.np.full((160, 1), 0.5, dtype=flow.np.float32)]
    rec._stream = stream
    rec._abandoned = []
    rec.recording = stream is not None
    rec.wedged = False
    return rec


# ---------------------------------------------------------------------------
# 3. Hands-free latch after a failed open
# ---------------------------------------------------------------------------

class LockLatchTests(unittest.TestCase):
    def _latched_failed_begin(self, recorder):
        app = _app(recorder)
        # Press: a capture is requested, and the backtick latches the lock
        # while the (slow) CoreAudio open is still pending.
        app._request_capture(True)
        (generation, begin), = _queued(app)
        with app._state_lock:
            app._locked = True
        with mock.patch.object(flow, "play"), _quiet():
            app._begin(generation=generation)
        return app

    def test_failed_open_clears_the_latch_so_the_next_hold_stops_on_release(self):
        rec = types.SimpleNamespace(recording=False, wedged=False, closing=False,
                                    start=mock.Mock(side_effect=OSError("no mic")))
        app = self._latched_failed_begin(rec)
        self.assertFalse(app._locked)
        self.assertFalse(app._capture_requested)

        # The next ordinary hold: press then release must queue BOTH edges.
        app._on_key_down()
        app._on_key_up()
        self.assertEqual([b for _g, b in _queued(app)], [True, False])

    def test_stuck_microphone_path_clears_the_latch_too(self):
        rec = types.SimpleNamespace(recording=False, wedged=True, closing=False,
                                    start=mock.Mock())
        app = self._latched_failed_begin(rec)
        rec.start.assert_not_called()
        self.assertFalse(app._locked)
        self.assertFalse(app._capture_requested)

    def test_a_newer_press_keeps_its_own_latch(self):
        rec = types.SimpleNamespace(recording=False, wedged=False, closing=False,
                                    start=mock.Mock(side_effect=OSError("no mic")))
        app = _app(rec)
        app._capture_generation = 5
        app._capture_requested = True
        app._locked = True
        with mock.patch.object(flow, "play"), _quiet():
            app._begin(generation=4)          # a stale, older transition
        self.assertTrue(app._locked)
        self.assertTrue(app._capture_requested)


# ---------------------------------------------------------------------------
# 2. Status during a slow stop; presses while the mic is closing
# ---------------------------------------------------------------------------

class SlowStopStatusTests(unittest.TestCase):
    def test_status_leaves_listening_before_the_stop_returns(self):
        release = threading.Event()
        seen_during_stop = []

        class SlowRecorder:
            recording = True
            wedged = False
            closing = False
            last_stop_ms = 3500.0
            last_stop_how = "callback"

            def stop(self):
                seen_during_stop.extend(app.statuses)
                # A worker finishing an older clip reflects the status meanwhile.
                app._reflect_pipeline_status()
                seen_during_stop.append(app.statuses[-1])
                release.wait(2.0)
                self.recording = False
                return flow.np.zeros(1600, dtype=flow.np.float32)

        app = _app(SlowRecorder())
        app._capture_requested = True
        release.set()
        with mock.patch.object(flow, "play"), _quiet() as out:
            app._end(generation=0)
        self.assertEqual(seen_during_stop, ["⏳", "⏳"])
        self.assertNotIn("🔴", app.statuses)
        self.assertFalse(app._mic_stopping)
        self.assertIn("mic stopped in 3500 ms (callback)", out.getvalue())

    def test_press_during_a_stop_is_ignored_quietly(self):
        app = _app(types.SimpleNamespace(recording=True, wedged=False,
                                         closing=False))
        app._mic_stopping = True
        with mock.patch.object(flow, "play") as play, _quiet() as out:
            app._on_key_down()
        self.assertEqual(_queued(app), [])
        play.assert_not_called()
        self.assertIn("hotkey ignored", out.getvalue())

    def test_press_while_a_timed_out_stop_is_still_closing_is_ignored(self):
        for mode in ("hold", "toggle"):
            app = _app(types.SimpleNamespace(recording=False, wedged=False,
                                             closing=True), mode=mode)
            with mock.patch.object(flow, "play") as play, _quiet():
                app._on_key_down()
            self.assertEqual(_queued(app), [], mode)
            play.assert_not_called()

    def test_press_during_restart_is_ignored(self):
        app = _app()
        app._wedge_restart_started = True
        with _quiet():
            app._on_key_down()
        self.assertEqual(_queued(app), [])

    def test_toggle_stop_press_still_works_while_recording(self):
        app = _app(types.SimpleNamespace(recording=True, wedged=False,
                                         closing=False), mode="toggle")
        app._capture_requested = True
        app._on_key_down()
        self.assertEqual([b for _g, b in _queued(app)], [False])

    def test_begin_queued_before_a_stop_timed_out_drops_quietly(self):
        rec = types.SimpleNamespace(recording=False, wedged=False, closing=True,
                                    start=mock.Mock())
        app = _app(rec)
        app._capture_generation = 1
        app._capture_requested = True
        app._locked = True
        with mock.patch.object(flow, "play") as play, _quiet():
            app._begin(generation=1)
        rec.start.assert_not_called()
        play.assert_not_called()
        self.assertFalse(app._capture_requested)
        self.assertFalse(app._locked)

    def test_late_wedge_schedules_the_restart_once(self):
        app = _app()
        app._max_processing = 0.0
        with mock.patch.object(flow.threading, "Thread") as thread, _quiet():
            app._restart_after_audio_wedge()
            app._restart_after_audio_wedge()
        self.assertEqual(thread.call_count, 1)

    def test_runaway_guard_can_force_a_desynced_recorder_closed(self):
        app = _app(types.SimpleNamespace(recording=True))
        app._capture_requested = False
        app._request_capture(False)
        self.assertEqual(_queued(app), [])
        app._request_capture(False, force=True)
        self.assertEqual([b for _g, b in _queued(app)], [False])


# ---------------------------------------------------------------------------
# 1. Recorder stop: callback stop, slow vs stuck, errors, leaks
# ---------------------------------------------------------------------------

class RecorderStopTests(unittest.TestCase):
    def test_stop_ends_the_stream_from_the_audio_thread_first(self):
        calls = []
        rec = _recorder()
        taken, finished = threading.Event(), threading.Event()
        rec._stream_events = (taken, finished)

        def audio_thread():
            # PortAudio keeps calling back until the callback asks to stop,
            # then reports the stream finished.
            block = flow.np.full((160, 1), 0.25, dtype=flow.np.float32)
            while True:
                try:
                    rec._callback(block, 160, None, 0)
                except FakeSd.CallbackStop:
                    calls.append("callback-stop")
                    finished.set()
                    return
                time.sleep(0.005)

        class Stream:
            def stop(self):
                calls.append(("stop", finished.is_set()))

            def close(self):
                calls.append("close")

        rec._stream = Stream()
        rec.recording = True
        t = threading.Thread(target=audio_thread, daemon=True)
        t.start()
        audio = rec.stop()
        t.join(1.0)
        self.assertEqual(calls, ["callback-stop", ("stop", True), "close"])
        self.assertEqual(rec.last_stop_how, "callback")
        self.assertIsNotNone(rec.last_stop_ms)
        self.assertGreaterEqual(len(audio), 160)   # captured frames are kept
        self.assertFalse(rec.wedged)
        self.assertFalse(rec.closing)

    def test_no_callback_withdraws_the_request_and_stops_directly(self):
        calls = []

        class Stream:
            def stop(self):
                calls.append(("stop", rec._cb_stop))

            def close(self):
                calls.append("close")

        rec = _recorder(Stream())
        rec._stream_events = (threading.Event(), threading.Event())
        rec.CALLBACK_STOP_WAIT = 0.02
        audio = rec.stop()
        # Never both: the callback request is withdrawn before the outside stop.
        self.assertEqual(calls, [("stop", False), "close"])
        self.assertEqual(rec.last_stop_how, "direct")
        self.assertEqual(len(audio), 160)

    def test_stop_error_keeps_the_clip_and_flags_reinit(self):
        class Stream:
            def stop(self):
                raise RuntimeError("device vanished")

            def close(self):
                pass

        rec = _recorder(Stream())
        with _quiet() as out:
            audio = rec.stop()
        self.assertEqual(len(audio), 160)
        self.assertFalse(rec.recording)
        self.assertIsNone(rec._stream)
        self.assertTrue(rec.needs_reinit)
        self.assertIn("stopping the microphone failed", out.getvalue())

        # The next start refreshes PortAudio before opening.
        rec._open_stream = mock.Mock(return_value=object())
        rec.start()
        self.assertEqual(rec._sd.reinits, 1)
        self.assertFalse(rec.needs_reinit)
        self.assertTrue(rec.recording)

    def test_slow_stop_that_returns_is_not_treated_as_stuck(self):
        release = threading.Event()

        class Stream:
            def stop(self):
                release.wait(2.0)

            def close(self):
                pass

        rec = _recorder(Stream())
        rec.STOP_TIMEOUT = 0.05
        rec.STOP_GIVE_UP = 2.0
        rec.on_stop_hang = mock.Mock()
        rec.on_wedged = mock.Mock()
        with _quiet() as out:
            audio = rec.stop()
            self.assertEqual(len(audio), 160)       # clip handed back at once
            self.assertTrue(rec.closing)
            rec.on_stop_hang.assert_called_once()
            with self.assertRaises(RuntimeError):
                rec.start()                          # no new stream meanwhile
            self.assertFalse(rec.refresh_after_wake())
            release.set()
            deadline = time.monotonic() + 2.0
            while rec.closing and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertFalse(rec.closing)
        self.assertFalse(rec.wedged)
        rec.on_wedged.assert_not_called()
        self.assertEqual(rec._abandoned, [])
        self.assertIn("returned after", out.getvalue())

    def test_stuck_stop_calls_the_wedge_handler(self):
        hang = threading.Event()

        class Stream:
            def stop(self):
                hang.wait(5.0)

            def close(self):
                pass

        rec = _recorder(Stream())
        rec.STOP_TIMEOUT = 0.03
        rec.STOP_GIVE_UP = 0.1
        wedged = threading.Event()
        rec.on_wedged = wedged.set
        try:
            with _quiet():
                rec.stop()
                self.assertTrue(wedged.wait(2.0))
        finally:
            hang.set()
        self.assertTrue(rec.wedged)
        self.assertFalse(rec.closing)
        self.assertFalse(rec.refresh_after_wake())

    def test_stream_that_fails_to_start_is_closed(self):
        closed = []

        class Stream:
            def start(self):
                raise OSError("start failed")

            def close(self):
                closed.append(True)

        rec = _recorder()
        rec._sd.InputStream = lambda **kw: Stream()
        with self.assertRaises(OSError):
            rec._open_stream()
        self.assertEqual(closed, [True])
        self.assertIsNone(rec._stream_events)

    def test_refresh_after_wake_refuses_with_an_abandoned_stream(self):
        rec = _recorder()
        rec._abandoned = [object()]
        self.assertFalse(rec.refresh_after_wake())
        self.assertEqual(rec._sd.reinits, 0)


# ---------------------------------------------------------------------------
# 6. Waveform level
# ---------------------------------------------------------------------------

class LevelTests(unittest.TestCase):
    def test_level_is_computed_on_demand_and_reset_by_start(self):
        rec = _recorder()
        rec.recording = True
        rec._callback(flow.np.full((160, 1), 0.5, dtype=flow.np.float32),
                      160, None, 0)
        self.assertAlmostEqual(rec.current_level(), 0.5, places=5)
        rec.recording = False
        self.assertEqual(rec.current_level(), 0.0)

        rec._open_stream = mock.Mock(return_value=object())
        rec.start()
        # A new clip never opens on the previous clip's loudness.
        self.assertEqual(rec.current_level(), 0.0)

    def test_callback_does_no_math_on_the_audio_thread(self):
        rec = _recorder()
        rec.recording = True
        with mock.patch.object(flow.np, "sqrt") as sqrt:
            rec._callback(flow.np.ones((160, 1), dtype=flow.np.float32),
                          160, None, 0)
        sqrt.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Lost key-up backstop + synthetic keystrokes
# ---------------------------------------------------------------------------

class LostKeyUpTests(unittest.TestCase):
    def _recording_app(self, readings):
        app = _app(types.SimpleNamespace(recording=True, wedged=False,
                                         closing=False))
        app._capture_requested = True
        app._capture_generation = 3
        app._record_started = time.monotonic() - 5.0
        app._key_down = True
        it = iter(readings)
        app._hotkey_physically_down = lambda: next(it)
        return app

    def test_stops_after_two_up_readings_once_seen_down(self):
        app = self._recording_app([True, False, False])
        with _quiet() as out:
            self.assertFalse(app._check_lost_key_up())
            self.assertFalse(app._check_lost_key_up())
            self.assertTrue(app._check_lost_key_up())
        self.assertEqual([b for _g, b in _queued(app)], [False])
        self.assertFalse(app._key_down)
        self.assertIn("never reached the event tap", out.getvalue())

    def test_a_key_never_seen_down_never_stops_the_capture(self):
        app = self._recording_app([False] * 5)
        for _ in range(5):
            self.assertFalse(app._check_lost_key_up())
        self.assertEqual(_queued(app), [])

    def test_a_single_up_reading_is_not_enough(self):
        app = self._recording_app([True, False, True, False])
        for _ in range(4):
            self.assertFalse(app._check_lost_key_up())
        self.assertEqual(_queued(app), [])

    def test_locked_and_toggle_captures_are_left_alone(self):
        app = self._recording_app([True, False, False])
        app._locked = True
        for _ in range(3):
            self.assertFalse(app._check_lost_key_up())
        app = self._recording_app([True, False, False])
        app.cfg["mode"] = "toggle"
        for _ in range(3):
            self.assertFalse(app._check_lost_key_up())
        self.assertEqual(_queued(app), [])


class SyntheticKeystrokeTests(unittest.TestCase):
    def _event(self, *, tagged, ours):
        import Quartz
        src = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)
        if tagged:
            Quartz.CGEventSourceSetUserData(src, flow.FLOW_SYNTHETIC_TAG)
        ev = Quartz.CGEventCreateKeyboardEvent(src, 9, True)
        if not ours:
            Quartz.CGEventSetIntegerValueField(
                ev, Quartz.kCGEventSourceUnixProcessID, 0)
        return Quartz.kCGEventKeyDown, ev

    def _app(self):
        app = _app()
        app.target_vks = {9}              # V bound as the hotkey
        app._tap = None
        app._handle_event = mock.Mock(return_value=False)
        return app

    def test_own_paste_keystroke_is_ignored(self):
        app = self._app()
        for tagged, ours in ((True, False), (False, True)):
            et, ev = self._event(tagged=tagged, ours=ours)
            self.assertIs(app._tap_callback(None, et, ev, None), ev)
        app._handle_event.assert_not_called()

    def test_users_keystroke_is_handled(self):
        app = self._app()
        et, ev = self._event(tagged=False, ours=False)
        app._tap_callback(None, et, ev, None)
        app._handle_event.assert_called_once()


# ---------------------------------------------------------------------------
# 1a/1b. Log timestamps and stop-hang diagnostics
# ---------------------------------------------------------------------------

class LogTimestampTests(unittest.TestCase):
    def test_only_line_starts_are_stamped(self):
        raw = io.StringIO()
        s = flow._TimestampedStream(raw)
        print("one", file=s)
        s.write("partial ")
        s.write("rest\nprogress\r")
        s.write("\n")
        lines = raw.getvalue().split("\n")
        stamp = r"\d\d:\d\d:\d\d\.\d{3} "
        self.assertRegex(lines[0], "^" + stamp + "one$")
        self.assertRegex(lines[1], "^" + stamp + "partial rest$")
        self.assertRegex(lines[2], "^" + stamp + "progress\r$")
        self.assertEqual(len(re.findall(stamp, raw.getvalue())), 3)

    def test_terminal_streams_stay_plain(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        tty = Tty()
        with mock.patch.object(sys, "stdout", tty), \
                mock.patch.object(sys, "stderr", tty):
            flow._timestamp_log_streams()
            self.assertIs(sys.stdout, tty)


class StopHangDiagnosticsTests(unittest.TestCase):
    def test_dumps_stacks_samples_and_keeps_three_files(self):
        with tempfile.TemporaryDirectory() as d, \
                tempfile.TemporaryFile("w+") as err:
            d = Path(d)
            for i in range(4):
                (d / f"stop-hang-2026010{i}-000000.txt").write_text("old")
            ran = []

            def fake_run(cmd, **_kw):
                ran.append(cmd)
                Path(cmd[-1]).write_text("sample")
                return types.SimpleNamespace(returncode=0)

            with mock.patch.object(flow, "CONFIG_DIR", d), \
                    mock.patch.object(flow.subprocess, "run", fake_run), \
                    mock.patch.object(sys, "stderr", err), _quiet():
                flow._stop_hang_diagnostics()
                deadline = time.monotonic() + 2.0
                while not ran and time.monotonic() < deadline:
                    time.sleep(0.01)
                time.sleep(0.05)
            err.seek(0)
            self.assertIn("most recent call first", err.read())   # faulthandler
            self.assertEqual(ran[0][:2], ["/usr/bin/sample", str(flow.os.getpid())])
            self.assertEqual(len(list(d.glob("stop-hang-*.txt"))), 3)
            self.assertFalse((d / "stop-hang-20260100-000000.txt").exists())


# ---------------------------------------------------------------------------
# 7. transcribe_file, launcher exit status
# ---------------------------------------------------------------------------

class TranscribeFileTests(unittest.TestCase):
    def test_engine_error_is_a_clear_message_and_exit_1(self):
        tb = types.SimpleNamespace(
            transcribe=mock.Mock(side_effect=RuntimeError("model exploded")))
        audio = flow.np.zeros(flow.SAMPLE_RATE, dtype=flow.np.float32)
        err = io.StringIO()
        with mock.patch.object(flow, "_load_audio_file", return_value=audio), \
                mock.patch.object(flow, "build_transcriber", return_value=tb), \
                redirect_stderr(err), _quiet():
            code = flow.transcribe_file({"learn_vocab": False}, "/x/memo.m4a")
        self.assertEqual(code, 1)
        self.assertIn("couldn't transcribe memo.m4a: model exploded",
                      err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


class LauncherTests(unittest.TestCase):
    def test_child_exit_status_follows_shell_convention(self):
        self.assertEqual(flow._child_exit_status(0), 0)
        self.assertEqual(flow._child_exit_status(1), 1)
        self.assertEqual(flow._child_exit_status(-15), 143)   # SIGTERM
        self.assertEqual(flow._child_exit_status(-9), 137)    # SIGKILL


if __name__ == "__main__":
    unittest.main()

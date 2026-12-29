"""Regression tests for the 2026-12 backend audit (speed, accuracy, reliability).

FlowApp and friends are built without __init__ and get fakes for the microphone,
the engines and the clipboard: nothing here loads a model, opens an audio device
or touches the real ~/.flowdictate.
"""

from __future__ import annotations

import io
import os
import queue
import re
import subprocess
import sys
import threading
import time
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


def _quiet():
    return redirect_stdout(io.StringIO())


class FakeRecorder:
    """A microphone whose stop() takes `stop_seconds` and hands back one clip."""

    def __init__(self, stop_seconds: float = 0.0):
        self.recording = self.wedged = self.closing = False
        self.stop_seconds = stop_seconds
        self._stream = None

    def start(self):
        self.recording = True

    def stop(self):
        time.sleep(self.stop_seconds)
        self.recording = False
        return np.ones(flow.SAMPLE_RATE, dtype=np.float32)


def _app(recorder=None, **cfg):
    app = flow.FlowApp.__new__(flow.FlowApp)
    app.cfg = {**flow.DEFAULT_CONFIG, "play_sounds": False, "mode": "hold",
               "learn_from_edits": False, "history_enabled": False, **cfg}
    app._state_lock = threading.RLock()
    app._transcribe_lock = threading.RLock()
    app._capture_q = queue.SimpleQueue()
    app._work_q = queue.Queue(maxsize=5)
    app._capture_requested = app._locked = app._key_down = False
    app._capture_generation = app._audio_refresh_generation = 0
    app._last_toggle = app._record_started = 0.0
    app._warned_capture = app._proc_warned = app._audio_refresh_pending = False
    app._processing_started = app._audio_refresh_timer = app._learn_timer = None
    app._capture_thread = app._transcription_thread = app._activity_token = None
    app._wake_observers = []
    app._wake_warm_event = threading.Event()
    app._wake_warm_token, app._repair_preload_token = object(), object()
    app._idle_warm_token = object()
    app._max_processing = 120.0
    app._refresh_audio_if_pending = mock.Mock(return_value=True)
    app._preload_pipeline = mock.Mock()
    app._teardown_tap, app._teardown_lock_tap = mock.Mock(), mock.Mock()
    app.statuses = []
    app._set_status = lambda glyph, label: app.statuses.append(glyph)
    app.recorder = recorder or FakeRecorder()
    return app


def _start_workers(test, app):
    app._capture_thread = threading.Thread(target=app._capture_worker, daemon=True)
    app._transcription_thread = threading.Thread(target=app._transcription_worker, daemon=True)
    app._capture_thread.start()
    app._transcription_thread.start()

    def stop():
        app._capture_q.put(None)
        try:
            app._work_q.put_nowait(None)
        except queue.Full:
            pass
    test.addCleanup(stop)


def _wait(condition, seconds: float = 2.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.005)
    return bool(condition())


class QuitTests(unittest.TestCase):
    """Quit, Restart and an update must not throw away words already spoken."""

    def _quit(self, app):
        started = time.monotonic()
        with _quiet():
            app._shutdown_runtime()
        return time.monotonic() - started

    def test_a_recording_in_progress_is_transcribed_and_delivered(self):
        app = _app(FakeRecorder(stop_seconds=0.1))
        done = []

        def process(audio, **_kw):
            time.sleep(0.15)
            done.append(len(audio))
        app._process = process
        with _quiet():
            _start_workers(self, app)
            app._request_capture(True)
            self.assertTrue(_wait(lambda: app.recorder.recording))
            self._quit(app)
        self.assertEqual(done, [flow.SAMPLE_RATE])

    def test_an_update_under_way_ends_too(self):
        app = _app()
        app._updates = mock.Mock()
        self._quit(app)
        app._updates.stop.assert_called_once_with()

    def test_clips_already_queued_are_delivered(self):
        app = _app()
        done = []
        app._process = lambda audio, **_kw: (time.sleep(0.05), done.append(len(audio)))
        with _quiet():
            for n in (100, 200, 300):
                app._work_q.put((np.zeros(n, np.float32), time.monotonic()))
            _start_workers(self, app)
            self._quit(app)
        self.assertEqual(done, [100, 200, 300])

    def test_the_keyboard_taps_are_gone_before_the_wait(self):
        # Both are active taps on the thread that waits: left in, they would hold
        # every keystroke back, including the Cmd-V that delivers the words.
        app = _app()
        order = []
        app._teardown_tap.side_effect = lambda: order.append("tap")
        app._teardown_lock_tap.side_effect = lambda: order.append("lock tap")
        app._process = lambda audio, **_kw: order.append("paste")
        with _quiet():
            _start_workers(self, app)
            app._request_capture(True)
            self.assertTrue(_wait(lambda: app.recorder.recording))
            self._quit(app)
        self.assertEqual(order, ["tap", "lock tap", "paste"])

    def test_a_stuck_transcription_cannot_hold_up_quitting(self):
        app = _app()
        app._QUIT_WAIT_SECONDS = 0.2
        release = threading.Event()
        self.addCleanup(release.set)
        app._process = lambda audio, **_kw: release.wait(5)
        with _quiet():
            _start_workers(self, app)
            app._work_q.put((np.zeros(10, np.float32), time.monotonic()))
            self.assertTrue(_wait(lambda: app._processing_started is not None))
            self.assertLess(self._quit(app), 1.0)

    def test_an_app_without_pending_words_quits_at_once(self):
        # e.g. right after launch, with the worker still loading the cleanup model
        app = _app()
        release = threading.Event()
        self.addCleanup(release.set)
        app._preload_pipeline = lambda: release.wait(5)
        with _quiet():
            _start_workers(self, app)
            self.assertLess(self._quit(app), 0.5)


@unittest.skipUnless(sys.platform == "darwin", "frutflow.app")
class RelaunchTests(unittest.TestCase):
    def _argv(self, as_child: bool):
        with (mock.patch.object(flow.subprocess, "Popen") as popen,
              mock.patch.object(flow, "_RUNNING_AS_APP_CHILD", as_child)):
            flow._relaunch_app_detached()
        return popen.call_args.args[0]

    def test_waits_for_this_process_and_its_launcher(self):
        self.assertEqual(self._argv(True)[-2:], [str(os.getpid()), str(os.getppid())])

    def test_a_terminal_that_started_us_is_not_waited_for(self):
        argv = self._argv(False)
        self.assertEqual(argv[-1], str(os.getpid()))
        self.assertNotIn(str(os.getppid()), argv)

    def test_the_helper_opens_the_app_only_after_the_exit(self):
        old = subprocess.Popen(["/bin/sleep", "30"])
        helper = subprocess.Popen(
            [sys.executable, "-c", flow._RELAUNCH_WAIT_CODE + "print('open')",
             "0", "app", "log", str(old.pid)], stdout=subprocess.PIPE, text=True)
        try:
            time.sleep(0.5)
            self.assertIsNone(helper.poll())     # the old instance is still there
            old.kill()
            old.wait()
            self.assertEqual(helper.communicate(timeout=5)[0], "open\n")
        finally:
            for p in (old, helper):
                if p.poll() is None:
                    p.kill()
                p.wait()



class FullDiskLogTests(unittest.TestCase):
    """flow.log that can't be written (disk full) must not stop dictation."""

    class Raw(io.StringIO):
        full = False

        def write(self, text):
            if self.full:
                raise OSError(28, "No space left on device")
            return super().write(text)

        def flush(self):
            if self.full:
                raise OSError(28, "No space left on device")

    def test_a_line_that_cannot_be_written_is_dropped(self):
        raw = self.Raw()
        log = flow._TimestampedStream(raw)
        raw.full = True
        print("lost", file=log, flush=True)
        raw.full = False
        print("kept", file=log, flush=True)
        self.assertRegex(raw.getvalue(), r"^[\d:.]+ kept\n$")

    def test_dictation_goes_on_while_the_disk_is_full(self):
        app, raw, done = _app(), self.Raw(), []
        app._process = lambda audio, **_kw: (print("[flow] transcribing..."), done.append(1))
        raw.full = True
        with redirect_stdout(flow._TimestampedStream(raw)):
            _start_workers(self, app)
            for n in (1, 2):
                app._request_capture(True)
                self.assertTrue(_wait(lambda: app.recorder.recording))
                app._request_capture(False)
                self.assertTrue(_wait(lambda n=n: len(done) == n), f"dictation {n}")
        self.assertTrue(app._capture_thread.is_alive())


class ProcessCase(unittest.TestCase):
    """FlowApp._process with a fake engine, target app, paste, sounds and files."""

    def setUp(self):
        self.app = _app(cleanup="basic", learn_vocab=False, context_awareness=False,
                        fuzzy_correct=False)
        self.app.transcriber = mock.Mock()
        self.app.transcriber.transcribe.return_value = "send the report on friday"
        self.app._undo_stack = []
        self.app._record_history = mock.Mock()
        self.app._record_usage_stats = mock.Mock()
        self.app._remember_insertion = mock.Mock()
        self.sounds = []
        for name, value in {
                "_focused_app_info": mock.Mock(return_value=("TextEdit", "com.apple.TextEdit", 4242)),
                "_focused_app_name": mock.Mock(return_value="TextEdit"),
                "insert_text": mock.Mock(return_value=True),
                "_clip_set": mock.Mock(), "_pbcopy": mock.Mock(),
                "_clear_mlx_cache": mock.Mock(return_value=0),
                "play": lambda sound, _cfg, **_kw: self.sounds.append(sound)}.items():
            patch = mock.patch.object(flow, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def process(self, audio=None, **kw) -> str:
        if audio is None:
            audio = np.full(flow.SAMPLE_RATE, 0.1, dtype=np.float32)
        out = io.StringIO()
        with redirect_stdout(out):
            self.app._process(audio, **kw)
        return out.getvalue()


class NoWordsInTheLogTests(ProcessCase):
    def test_never_mind_logs_a_count_not_the_words(self):
        self.app.transcriber.transcribe.return_value = (
            "Call the plumber tomorrow. Actually never mind. Book the dentist instead.")
        log = self.process()
        self.assertIn("never mind", log)
        self.assertRegex(log, r"keep \d+ words")
        for word in ("plumber", "dentist", "Book"):
            self.assertNotIn(word, log)

    def _save(self, terminal: bool) -> str:
        out = io.StringIO()
        out.isatty = lambda: terminal
        with (mock.patch.object(flow, "_read_json_for_update", side_effect=lambda *_a: ({}, True)),
              mock.patch.object(flow, "_write_private_json"), redirect_stdout(out)):
            flow.add_correction("superbase", "Supabase")
        return out.getvalue()

    def test_a_taught_word_is_shown_in_a_terminal_but_not_logged(self):
        self.assertIn("'superbase' -> 'Supabase'", self._save(terminal=True))
        logged = self._save(terminal=False)
        self.assertIn("correction saved", logged)
        self.assertNotIn("upabase", logged)


class TimingLineTests(ProcessCase):
    LINE = r"timing total=.* cache=\d+MiB system=\d+\.\d\ds$"

    def test_it_says_whether_the_dictation_waited_for_memory(self):
        with mock.patch.object(flow, "_kernel_seconds", side_effect=[1.0, 1.31]):
            self.assertIn("system=0.31s", self.process())
        self.assertRegex(self.process().rstrip(), self.LINE)       # the real figure

    def test_without_the_figure_the_line_is_as_before(self):
        with mock.patch.dict(sys.modules, {"resource": None}):     # Windows
            log = self.process()
        self.assertRegex(log.rstrip(), r"timing total=.* cache=\d+MiB$")


class FailedTranscriptionTests(ProcessCase):
    def test_a_failure_is_retried_once_and_the_words_arrive(self):
        self.app.transcriber.transcribe.side_effect = [RuntimeError("Metal"), "hello there"]
        self.process()
        flow.insert_text.assert_called_once()
        self.assertIn("Hello there", flow.insert_text.call_args.args[0])
        self.assertNotIn("Basso", self.sounds)

    def test_two_failures_are_audible(self):
        self.app.transcriber.transcribe.side_effect = RuntimeError("Metal")
        self.process()
        self.assertEqual(self.app.transcriber.transcribe.call_count, 2)
        flow.insert_text.assert_not_called()
        self.assertEqual(self.sounds, ["Basso"])


class NoSpeechTests(ProcessCase):
    def _empty(self, audio, heard=""):
        self.app.transcriber.transcribe.return_value = heard
        return self.process(audio)

    def test_an_empty_result_logs_how_loud_the_clip_was(self):
        log = self._empty(np.full(16000, 0.1, dtype=np.float32))
        self.assertIn("(no speech detected) — peak -20 dBFS, average -20 dBFS, "
                      "0 words before cleanup", log)
        self.assertEqual(self.sounds, [])

    def test_words_removed_by_cleanup_are_told_apart_from_none_heard(self):
        self.assertIn("1 words before cleanup", self._empty(None, heard="um"))

    def test_pure_digital_silence_is_audible(self):
        # macOS delivers zeros once the microphone permission is revoked.
        log = self._empty(np.zeros(16000, dtype=np.float32))
        self.assertIn("peak -inf dBFS", log)
        self.assertIn("Microphone", log)
        self.assertEqual(self.sounds, ["Basso"])


class EngineLanguageTests(ProcessCase):
    """Settings says Español at once; the English-only model keeps running until its
    own model is downloaded and früt Flow restarts."""

    def _typed(self, model_name, said="um how are you question mark"):
        self.app.cfg["language"] = "es"
        self.app.transcriber.model_name = model_name
        self.app.transcriber.transcribe.return_value = said
        self.process()
        return flow.insert_text.call_args[0][0].strip()

    def test_english_dictated_meanwhile_gets_english_cleanup(self):
        self.assertEqual(self._typed("mlx-community/parakeet-tdt-0.6b-v2"),
                         "How are you?")

    def test_the_multilingual_model_follows_settings(self):
        self.assertIn("question mark",
                      self._typed("mlx-community/parakeet-tdt-0.6b-v3"))


class QueueBeforeAudioResetTests(unittest.TestCase):
    def test_a_hanging_audio_reset_does_not_hold_the_clip_back(self):
        app = _app()
        queued = []
        app._refresh_audio_if_pending.side_effect = lambda: queued.append(app._work_q.qsize())
        app.recorder.start()
        with _quiet():
            app._end()
        self.assertEqual(queued, [1])      # already handed over when the reset starts


class ErrorAfterThePasteTests(ProcessCase):
    def test_delivered_words_are_not_put_on_the_clipboard_again(self):
        self.app._remember_insertion.side_effect = RuntimeError("Accessibility")
        log = self.process()
        self.assertIn("ERROR while processing", log)
        flow._clip_set.assert_not_called()                 # still holds the user's copy
        self.assertTrue(self.app._record_history.call_args.kwargs["delivered"])

    def test_undelivered_words_still_are(self):
        flow.insert_text.side_effect = RuntimeError("no event source")
        self.process()
        flow._clip_set.assert_called_once()
        self.assertFalse(self.app._record_history.call_args.kwargs["delivered"])


class UnansweredClipboardTests(unittest.TestCase):
    """Another app that promised clipboard data and never delivers it must not
    hold a dictation back (it did once, for 60 seconds)."""

    CFG = {"insert_method": "paste", "restore_clipboard": True}

    def setUp(self):
        self.written, self.scheduled = [], []
        flow._CLIP_PENDING = None
        for name, value in {
                "_ax_trusted": lambda: True, "_secure_input_active": lambda: False,
                "_send_paste": lambda: True, "_CLIP_SNAPSHOT_SECONDS": 0.15,
                "_clip_set": lambda text, **_kw: self.written.append(text) or 7,
                "_clip_schedule_restore": lambda *a: self.scheduled.append(a)}.items():
            patch = mock.patch.object(flow, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def _snapshot(self, function, *, mac=True):
        for name in ("_clip_snapshot", "_CLIP_SNAPSHOT_MAC")[:2 if mac else 1]:
            patch = mock.patch.object(flow, name, function)
            patch.start()
            self.addCleanup(patch.stop)

    def _insert(self):
        out, started = io.StringIO(), time.monotonic()
        with redirect_stdout(out):
            self.assertTrue(flow.insert_text("hello", self.CFG))
        return out.getvalue(), time.monotonic() - started

    def test_the_paste_goes_ahead_without_a_restore(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self._snapshot(lambda: release.wait(10) and ("text", "late"))
        log, took = self._insert()
        self.assertLess(took, 1.0)
        self.assertEqual(self.written, ["hello"])
        self.assertEqual(self.scheduled, [])
        self.assertIn("without restoring", log)

    def test_a_clipboard_that_answers_in_time_is_restored(self):
        def slow():
            time.sleep(0.05)
            return ("text", "ORIGINAL")
        self._snapshot(slow)
        self._insert()
        self.assertEqual(self.scheduled, [(7, ("text", "ORIGINAL"))])

    def test_the_windows_snapshot_stays_on_the_calling_thread(self):
        # It holds the clipboard open: left behind on a helper, it would block our write.
        threads = []
        self._snapshot(lambda: threads.append(threading.current_thread()) or ("text", "x"),
                       mac=False)
        self._insert()
        self.assertEqual(threads, [threading.current_thread()])


class CaptureReportTests(unittest.TestCase):
    """The log says whether a clip reached us complete."""

    class Stream:
        """Delivers `blocks` 10 ms blocks at once, then one per stop request."""

        def __init__(self, blocks=20, gap_after=None, status=None):
            self.blocks, self.gap_after, self.status = blocks, gap_after, status

        def __call__(self, *, callback, finished_callback, **_kw):
            self.callback, self.finished = callback, finished_callback
            return self

        def _block(self, now, status=None):
            with mock.patch.object(flow.time, "monotonic", return_value=now):
                self.callback(np.zeros((160, 1), np.float32), 160, None, status)

        def start(self):
            now = 1000.0
            self.recorder.recording = False
            self._block(now - 0.5)          # before start() returns: not kept, not "missing"
            self.recorder.recording = True
            for i in range(self.blocks):
                now += 0.01 + (0.25 if i == self.gap_after else 0.0)
                self._block(now, self.status if i == self.gap_after else None)
            self.now = now
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self):
            while True:
                time.sleep(0.005)
                self.now += 0.01
                try:
                    self._block(self.now)
                except CallbackStop:
                    self.finished()
                    return

        def stop(self):
            pass

        close = stop

    def _record(self, stream) -> flow.Recorder:
        rec = flow.Recorder.__new__(flow.Recorder)
        rec._sd = types.SimpleNamespace(InputStream=stream, CallbackStop=CallbackStop)
        rec._frames, rec._stream, rec.recording = [], None, False
        rec._lock, rec._frames_lock = threading.Lock(), threading.Lock()
        rec._audio_flowing = threading.Event()
        stream.recorder = rec
        with _quiet():
            rec.start()
            rec.stop()
        return rec

    def test_a_complete_clip(self):
        report = self._record(self.Stream()).last_capture
        self.assertRegex(report, r"^0\.\d\d s of audio, 0 ms missing, last block after \d+ ms$")

    def test_lost_blocks_and_overflows_are_counted(self):
        status = types.SimpleNamespace(input_overflow=True)
        report = self._record(self.Stream(gap_after=10, status=status)).last_capture
        self.assertRegex(report, r"25\d ms missing, 1 overflow\(s\)")

    def test_a_failing_report_never_costs_the_clip(self):
        with mock.patch.object(flow.Recorder, "_capture_report", side_effect=ZeroDivisionError):
            self.assertEqual(self._record(self.Stream()).last_capture, "")

    def test_the_log_line_keeps_its_start(self):
        app = _app()
        app.recorder.last_stop_ms, app.recorder.last_stop_how = 107.0, "callback"
        app.recorder.last_capture = "4.31 s of audio, 0 ms missing"
        app.recorder.start()
        out = io.StringIO()
        with redirect_stdout(out):
            app._end()
        self.assertIn("[flow] ■ mic stopped in 107 ms (callback); 4.31 s of audio, "
                      "0 ms missing.", out.getvalue())


class CallbackStop(Exception):
    """Stands in for sounddevice.CallbackStop."""


class SwitchIntervalTests(unittest.TestCase):
    def test_a_callback_next_to_busy_threads_is_not_kept_waiting(self):
        """What run() sets, measured: a 5 ms ticker beside a busy thread."""
        source = Path(flow.__file__).read_text(encoding="utf-8")
        interval = float(re.search(r"sys\.setswitchinterval\(([\d.]+)\)", source).group(1))

        def lateness(value) -> float:
            before, stop = sys.getswitchinterval(), threading.Event()

            def burn():
                n = 0
                while not stop.is_set():
                    for i in range(2000):
                        n += i
            busy = threading.Thread(target=burn, daemon=True)
            sys.setswitchinterval(value)
            try:
                busy.start()
                late = []
                for _ in range(40):
                    t0 = time.perf_counter()
                    time.sleep(0.005)
                    late.append(time.perf_counter() - t0 - 0.005)
            finally:
                stop.set()
                busy.join()
                sys.setswitchinterval(before)
            return sorted(late)[len(late) // 2]
        self.assertLess(lateness(interval), 0.7 * lateness(0.005))


class IdleWarmupTests(unittest.TestCase):
    """After a pause the models are paged back in while you speak."""

    class Model:
        repo_id = "fake"

        def __init__(self, name, log, during=None):
            self.name, self.log, self.during = name, log, during

        def page_in(self):
            self.log.append(self.name)
            if self.during is not None:
                self.during()

    def _app(self, *, idle, cleanup="local", engine_during=None):
        app = _app(cleanup=cleanup)
        app._transcribe_lock = flow._GpuLock()
        app._transcribe_lock.released_at = time.monotonic() - idle
        self.log = []
        app.transcriber = self.Model("speech", self.log, engine_during)
        app._process = lambda audio, **_kw: self.log.append("clip")
        patch = mock.patch.object(flow, "_LOCAL_REPAIRER", self.Model("cleanup", self.log))
        patch.start()
        self.addCleanup(patch.stop)
        return app

    def _dictate(self, app):
        """One dictation; the key stays down until the worker has nothing to do."""
        with _quiet():
            _start_workers(self, app)
            app._request_capture(True)
            self.assertTrue(_wait(lambda: app.recorder.recording))
            time.sleep(0.05)
            self.assertTrue(_wait(lambda: app._work_q.unfinished_tasks == 0))
            app._request_capture(False)
            self.assertTrue(_wait(lambda: "clip" in self.log))
        return self.log

    def test_both_models_are_touched_before_the_clip_arrives(self):
        self.assertEqual(self._dictate(self._app(idle=60)), ["speech", "cleanup", "clip"])

    def test_not_after_a_short_pause(self):
        self.assertEqual(self._dictate(self._app(idle=5)), ["clip"])

    def test_a_cleanup_model_that_is_switched_off_stays_out(self):
        self.assertEqual(self._dictate(self._app(idle=60, cleanup="basic")), ["speech", "clip"])

    def test_engines_that_are_not_mlx_are_left_alone(self):
        # Windows (ONNX, llama-server) and faster-whisper have no page_in.
        app = self._app(idle=60)
        app.transcriber, flow._LOCAL_REPAIRER = object(), object()
        app._request_idle_warmup()
        self.assertTrue(app._work_q.empty())

    def test_nothing_is_queued_in_front_of_or_beside_a_waiting_clip(self):
        app = self._app(idle=60)
        app._work_q.put("a clip")
        app._request_idle_warmup()
        self.assertEqual(app._work_q.qsize(), 1)

    def test_a_clip_that_arrives_meanwhile_ends_the_warmup(self):
        app = self._app(idle=60)
        app.transcriber.during = lambda: app._work_q.put("a clip")
        with _quiet():
            app._warm_idle_models()
        self.assertEqual(self.log, ["speech"])

    def test_skipped_when_the_gpu_was_used_while_waiting_for_it(self):
        app = self._app(idle=60)
        with app._transcribe_lock:
            pass                        # a file transcription let go just now
        with _quiet():
            app._warm_idle_models()
        self.assertEqual(self.log, [])

    def test_the_models_are_touched_under_the_gpu_lock(self):
        app = self._app(idle=60)
        held = []
        app.transcriber.during = lambda: held.append(app._transcribe_lock._lock.locked())
        with _quiet():
            app._warm_idle_models()
        self.assertEqual(held, [True])
        self.assertLess(app._gpu_idle_seconds(), 1.0)

    def test_a_failing_warmup_does_not_cost_the_dictation(self):
        def fail():
            raise RuntimeError("Metal")
        self.assertEqual(self._dictate(self._app(idle=60, engine_during=fail)),
                         ["speech", "clip"])


class PageInKeepsThePromptCacheTests(unittest.TestCase):
    """_LocalRepairer.page_in runs through the live prompt cache and must leave
    it exactly as long as it was, or gone if the pass failed."""

    def _repairer(self, model):
        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.model, rep._cache, rep._cache_tokens = model, list(range(650)), list(range(650))
        rep._cache_mod = types.SimpleNamespace(
            can_trim_prompt_cache=lambda c: True, cache_length=len,
            trim_prompt_cache=lambda c, n: c.__delitem__(slice(len(c) - n, None)))
        return rep

    def setUp(self):
        fake = types.SimpleNamespace(array=lambda x: x, eval=lambda *_a: None)
        patch = mock.patch.dict(sys.modules, {"mlx": types.SimpleNamespace(core=fake),
                                              "mlx.core": fake})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_cache_is_the_same_afterwards(self):
        def model(tokens, cache=None):
            cache.extend(tokens[0])
        rep = self._repairer(model)
        rep.page_in()
        self.assertEqual(rep._cache, list(range(650)))
        self.assertEqual(rep._cache_tokens, list(range(650)))

    def test_a_failed_pass_drops_the_cache(self):
        def model(tokens, cache=None):
            cache.append(tokens[0][0])
            raise RuntimeError("Metal")
        rep = self._repairer(model)
        with self.assertRaises(RuntimeError):
            rep.page_in()
        self.assertIsNone(rep._cache)
        self.assertEqual(rep._cache_tokens, [])

    def test_without_a_cache_the_weights_are_still_touched(self):
        calls = []
        rep = self._repairer(lambda tokens, cache=None: calls.append(cache))
        rep._cache = None
        rep.page_in()
        self.assertEqual(calls, [None])


class DetokenizerReuseTests(unittest.TestCase):
    class Detokenizer:
        built = 0

        def __init__(self, _tokenizer):
            type(self).built += 1
            self.text = "left over from an interrupted generation"

        def reset(self):
            self.text = ""

    def _repairer(self, tokenizer):
        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.tokenizer = tokenizer
        rep._keep_detokenizer()
        return rep

    def test_one_is_built_and_every_use_starts_empty(self):
        self.Detokenizer.built = 0
        tok = types.SimpleNamespace(_detokenizer_class=self.Detokenizer)
        self._repairer(tok)
        first = tok._detokenizer_class(tok)
        self.assertEqual(first.text, "")
        first.text = "half a wo"
        self.assertEqual(tok._detokenizer_class(tok).text, "")
        self.assertEqual(self.Detokenizer.built, 1)

    def test_an_mlx_lm_without_the_attribute_is_left_alone(self):
        self._repairer(types.SimpleNamespace())


class GenerationStreamTests(unittest.TestCase):
    """Cleanup turned on in Settings loads the model on a thread that then ends;
    dictations generate on another one."""

    def setUp(self):
        self.lm = types.SimpleNamespace(generation_stream="the loader thread's")
        streams = iter(range(100))
        core = types.SimpleNamespace(default_device=lambda: "gpu",
                                     new_stream=lambda _device: next(streams))
        patch = mock.patch.dict(sys.modules, {
            "mlx_lm.generate": self.lm, "mlx": types.SimpleNamespace(core=core),
            "mlx.core": core})
        patch.start()
        self.addCleanup(patch.stop)
        self.rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        self.rep.model = self.rep.tokenizer = None
        self.rep._make_sampler = lambda temp: None
        self.rep._generate = lambda *_a, **_k: self.lm.generation_stream

    def _on_a_thread(self, times=1):
        got = []
        t = threading.Thread(target=lambda: got.extend(
            self.rep.generate("x", max_tokens=1, temp=0.0) for _ in range(times)))
        t.start()
        t.join()
        return got

    def test_every_thread_generates_on_a_stream_of_its_own(self):
        a, b = self._on_a_thread(times=2), self._on_a_thread(times=2)
        self.assertEqual(a[0], a[1])           # one per thread, not one per call
        self.assertEqual(b[0], b[1])
        self.assertNotEqual(a[0], b[0])
        self.assertNotIn("the loader thread's", a + b)

    def test_an_mlx_lm_without_the_stream_is_left_alone(self):
        del self.lm.generation_stream
        flow._use_this_threads_mlx_stream()
        self.assertFalse(hasattr(self.lm, "generation_stream"))


try:
    import mlx.core as _mx
    import mlx.nn as _nn
    from parakeet_mlx.parakeet import DecodingConfig as _DecodingConfig
    from parakeet_mlx.parakeet import ParakeetTDT as _ParakeetTDT
except Exception:  # noqa: BLE001  Windows, or an Intel Mac
    _mx = None


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class FastDecoderTests(unittest.TestCase):
    """_tdt_greedy_decode against the library's loop, on small random networks."""

    @staticmethod
    def _model(seed, max_symbols=None):
        from parakeet_mlx.rnnt import (JointArgs, JointNetwork, JointNetworkArgs,
                                       PredictArgs, PredictNetwork, PredictNetworkArgs)
        _mx.random.seed(seed)
        words = [f"▁w{i}" for i in range(12)]
        model = types.SimpleNamespace(
            vocabulary=words, durations=[0, 1, 2, 3, 4], max_symbols=max_symbols,
            time_ratio=0.08,
            decoder=PredictNetwork(PredictArgs(True, len(words), PredictNetworkArgs(8, 1))),
            joint=JointNetwork(JointArgs(len(words), words, JointNetworkArgs(8, "relu", 8, 8), 5)))
        for net in (model.decoder, model.joint):      # livelier than the default weights
            net.update(_nn.utils.tree_map(lambda p: p * 4, net.parameters()))
        return model

    @staticmethod
    def _tokens(result):
        return [[(t.id, t.start, t.duration, t.text) for t in clip] for clip in result[0]]

    def test_the_same_tokens_at_the_same_times(self):
        found = 0
        for seed in range(12):
            model = self._model(seed, max_symbols=(None, 1, 3)[seed % 3] or 10)
            features = _mx.random.normal((2, 40, 8)) * 3
            lengths = _mx.array([40, 23])
            library = self._tokens(_ParakeetTDT.decode_greedy(
                model, features, lengths, config=_DecodingConfig()))
            self.assertEqual(self._tokens(flow._tdt_greedy_decode(model, features, lengths)),
                             library, f"seed {seed}")
            found += sum(map(len, library))
        self.assertGreater(found, 100)          # the networks did say something

    def test_it_does_not_wait_for_the_gpu_at_every_step(self):
        model, rounds = self._model(1, max_symbols=10), []
        features = _mx.random.normal((1, 200, 8), key=_mx.random.key(2)) * 3
        queue_ = _mx.async_eval
        with mock.patch.object(_mx, "async_eval",
                               lambda *a: rounds.append(1) or queue_(*a)):
            found = flow._tdt_greedy_decode(model, features)[0][0]
        self.assertGreater(len(found), 50)
        self.assertLess(len(rounds), (len(found) + 200) / 4 + 2)   # four steps in each

    def test_converting_the_predictor_once_changes_no_token(self):
        for seed in range(6):
            model = self._model(seed, max_symbols=10)
            for net in (model.decoder, model.joint):
                net.set_dtype(_mx.bfloat16)
            features = _mx.random.normal((1, 60, 8)) * 3
            before = self._tokens(_ParakeetTDT.decode_greedy(
                model, features, config=_DecodingConfig()))
            engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
            engine._mx, engine._DecodingConfig = _mx, _DecodingConfig
            engine.model = type("ParakeetTDT", (), {"decode_greedy": None})()
            model.decoder.prediction["dec_rnn"].lstm.append(_nn.LSTM(8, 8))
            engine.model.decoder, engine.model.decode_greedy = model.decoder, "library"
            engine._use_fast_decoder()
            rnn = model.decoder.prediction["dec_rnn"].lstm
            self.assertEqual(rnn[0].Wh.dtype, _mx.float32)
            rnn.pop()                         # the small networks have one layer
            self.assertEqual(self._tokens(flow._tdt_greedy_decode(model, features)), before)

    def _transcriber(self, library):
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine.model = type("ParakeetTDT", (), {})()
        engine.model.decode_greedy = library
        engine._DecodingConfig = lambda: "defaults"
        engine._use_fast_decoder()
        return engine

    def test_any_failure_falls_back_to_the_library_for_good(self):
        calls = []
        engine = self._transcriber(lambda *a, **k: calls.append((a, k)) or "library")
        with (mock.patch.object(flow, "_tdt_greedy_decode", side_effect=RuntimeError) as ours,
              _quiet()):
            self.assertEqual(engine.model.decode_greedy("features", "lengths"), "library")
            self.assertEqual(engine.model.decode_greedy("again"), "library")
        self.assertEqual(ours.call_count, 1)
        self.assertEqual(calls[0], (("features", "lengths", None, None), {"config": "defaults"}))

    def test_another_kind_of_model_keeps_its_own_decoder(self):
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine.model = types.SimpleNamespace(decode_greedy="its own")
        engine._use_fast_decoder()
        self.assertEqual(engine.model.decode_greedy, "its own")


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class FastAttentionTests(unittest.TestCase):
    """The encoder's attention reads its shifted scores in place, with the same result."""

    def _attention(self):
        from parakeet_mlx.attention import RelPositionMultiHeadAttention
        _mx.random.seed(3)
        net = RelPositionMultiHeadAttention(4, 32, bias=False)
        net.pos_bias_u = _mx.random.normal((4, 8))
        net.pos_bias_v = _mx.random.normal((4, 8))
        return net

    def test_the_shifted_scores_are_the_librarys(self):
        for frames in (1, 2, 3, 16, 31, 64, 65):
            x = _mx.random.normal((1, 4, frames, 2 * frames - 1))
            self.assertTrue(np.array_equal(
                np.array(flow._shift_in_place(x)),
                np.array(self._attention().rel_shift(x)[..., :frames])), frames)

    def test_attention_answers_the_same_with_and_without_a_cache(self):
        from parakeet_mlx.cache import ConformerCache
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        ours, library = self._attention(), self._attention()
        engine.model = types.SimpleNamespace(encoder=types.SimpleNamespace(
            layers=[types.SimpleNamespace(self_attn=ours)]))
        engine._use_fast_attention()
        x, wide = _mx.random.normal((1, 20, 32)), _mx.random.normal((1, 79, 32))
        self.assertTrue(np.array_equal(np.array(ours(x, x, x, pos_emb=wide[:, :39])),
                                       np.array(library(x, x, x, pos_emb=wide[:, :39]))))
        caches = ConformerCache(), ConformerCache()       # streaming: other shapes
        for part in (x, x):
            a, b = (np.array(net(part, part, part, cache=cache, pos_emb=wide[
                :, :2 * (20 + cache.offset) - 1])) for net, cache in zip((ours, library), caches))
            self.assertTrue(np.array_equal(a, b))

    def test_an_unknown_model_is_left_alone(self):
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine.model = object()
        engine._use_fast_attention()


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class ScratchMemoryTests(unittest.TestCase):
    """The speech pass runs under a memory limit, and the usual one comes back."""

    def _engine(self, run):
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine._mx, engine._encoder_type = _mx, _mx.float32
        engine._get_logmel = lambda audio, _config: audio
        engine._toks_to_sents = engine._sents_to_result = lambda x: x
        self.limits = []

        def spy(*args, **_kwargs):
            now = _mx.set_memory_limit(2 ** 40)
            _mx.set_memory_limit(now)
            self.limits.append(now)
            return run(*args)
        engine.model = types.SimpleNamespace(
            preprocessor_config=None, generate=spy, encoder=spy, decode=lambda *a: (["text"], None))
        return engine

    def _limit(self):
        now = _mx.set_memory_limit(2 ** 40)
        _mx.set_memory_limit(now)
        return now

    def test_limited_during_the_pass_and_back_to_normal_after_it(self):
        usual = self._limit()
        engine = self._engine(lambda x: (x, None))
        engine._decode(np.zeros(16, np.float32))
        self.assertLess(self.limits[0], usual)
        self.assertGreaterEqual(self.limits[0], engine._SCRATCH_BYTES)
        self.assertEqual(self._limit(), usual)

    def test_overlapping_passes_never_leave_the_low_limit_behind(self):
        usual, low = self._limit(), 2 ** 30
        self._engine(lambda x: (x, None))._decode(np.zeros(16, np.float32))
        _mx.set_memory_limit(low)             # another pass is under way
        self._engine(lambda x: (x, None))._decode(np.zeros(16, np.float32))
        self.assertEqual(self._limit(), usual)

    def test_what_is_too_big_for_16_bits_is_worked_out_in_32(self):
        engine = self._engine(None)
        engine._encoder_type, types_ = _mx.float16, []

        def encoder(mel):
            types_.append(mel.dtype)
            return mel * 60000 * 2, None
        engine.model.encoder = encoder
        engine.model.decode = lambda features, _lengths: ([features], None)
        for loud, want in ((1.0, [_mx.float16, _mx.float32]), (0.1, [_mx.float16])):
            types_.clear()
            found = engine._decode(np.full(16, loud, np.float32))
            self.assertEqual(types_, want)
            self.assertTrue(np.isfinite(np.array(found)).all())

    def test_back_to_normal_after_a_failure_too(self):
        usual = self._limit()

        def fail(_x):
            raise RuntimeError("no")
        with self.assertRaises(RuntimeError):
            self._engine(fail)._decode(np.zeros(16, np.float32))
        self.assertEqual(self._limit(), usual)


class _EngineCase(unittest.TestCase):
    """ParakeetTranscriber.transcribe with scripted decodes and synthetic sound."""

    HOT, QUIET = 0.1, 0.0003             # about -23 and -73 dBFS

    def _clip(self, *parts):
        """(seconds, amplitude) pairs -> noise at those levels. HOT parts get the
        short breaks between words that real speech has."""
        rng = np.random.default_rng(1)
        clip = np.concatenate([
            (rng.standard_normal(int(s * flow.SAMPLE_RATE)) * level).astype(np.float32)
            for s, level in parts])
        word_breaks = np.arange(len(clip)) / flow.SAMPLE_RATE % 1.0 > 0.8
        clip[word_breaks] *= np.minimum(1.0, self.QUIET / np.repeat(
            [level for _s, level in parts],
            [int(s * flow.SAMPLE_RATE) for s, _l in parts])[word_breaks]).astype(np.float32)
        return clip

    def _engine(self, *results):
        """Each result is [(word, start, end), ...]; decodes are handed out in turn."""
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine.normalize, engine.normalize_method = True, "rms"
        engine.normalize_peak, engine.normalize_rms_dbfs = 0.95, -20.0
        self.decoded, queue_ = [], list(results)

        def decode(audio):
            self.decoded.append(len(audio) / flow.SAMPLE_RATE)
            words = queue_.pop(0)
            tokens = [types.SimpleNamespace(text=" " + w, start=a, end=b, duration=b - a)
                      for w, a, b in words]
            return result([types.SimpleNamespace(tokens=tokens)])

        def result(sentences):
            text = "".join(t.text for s in sentences for t in s.tokens).strip()
            return types.SimpleNamespace(text=text, sentences=sentences)
        engine._decode, engine._sents_to_result = decode, result
        engine._toks_to_sents = lambda tokens: [types.SimpleNamespace(tokens=tokens)]
        return engine


class LostSpeechTests(_EngineCase):
    """Parakeet can go blank over clear speech, up to the end of the clip: hear that place again,
    with a second of what is known on both sides, and put the words where they belong."""

    @staticmethod
    def _spoken(start, end, step=0.5, word="word", at=0.0):
        """A word every `step` seconds, called after its place in the clip ("wordbc" is number
        12); every fourth ends a sentence. `at`: where in the clip the piece begins that they
        are heard in."""
        def name(n):
            return word + "".join(chr(97 + int(d)) for d in str(n)) + "." * (n % 4 == 3)
        return [(name(round(t / step)), t - at, t - at + step) for t in np.arange(start, end, step)]

    def _hears(self, *blank, only_first=True, other=None):
        """An engine that hears the words of self.speech in whatever piece it gets, except (in
        its first pass) those that begin in one of the `blank` stretches. `other`: what it says
        about a later pass instead, given its words."""
        engine = self._engine()
        result = engine._sents_to_result
        clip = self.speech
        engine.normalize = False

        def decode(audio):
            first = not self.decoded
            self.decoded.append(len(audio) / flow.SAMPLE_RATE)
            k = int(np.flatnonzero(audio)[0])
            at = next(int(i) for i in np.flatnonzero(clip == audio[k])
                      if np.array_equal(clip[i:i + 9], audio[k:k + 9])) - k
            self.pieces.append((at / flow.SAMPLE_RATE, (at + len(audio)) / flow.SAMPLE_RATE))
            words = [w for w in self._spoken(self.begins, len(clip) / flow.SAMPLE_RATE)
                     if at <= (w[1] + 0.1) * flow.SAMPLE_RATE and (w[2] - 0.1) * flow.SAMPLE_RATE
                     <= at + len(audio)
                     and not ((first or not only_first) and any(a <= w[1] < b for a, b in blank))]
            words = [(w, max(0.0, s - at / flow.SAMPLE_RATE), e - at / flow.SAMPLE_RATE) for w, s, e in words]
            if other and not first:
                words = other(words)
            return result([types.SimpleNamespace(tokens=[types.SimpleNamespace(
                text=" " + w, start=s, end=e, duration=e - s) for w, s, e in words])])
        engine._decode, self.pieces = decode, []
        return engine

    def _transcribe(self, engine, clip):
        with _quiet():
            return len(engine.transcribe(clip).split())

    def setUp(self):
        self.speech, self.begins = self._clip((1.0, self.QUIET), (19.0, self.HOT)), 1.0
        self.all = " ".join(w for w, _a, _b in self._spoken(1, 20))

    def test_the_words_of_a_blank_stretch_come_back_where_they_belong(self):
        for blank in ((8.0, 14.0), (4.0, 6.0), (16.0, 18.0)):
            with _quiet():
                heard = self._hears(blank).transcribe(self.speech)
            self.assertEqual(heard, self.all)
            self.assertEqual(len(self.decoded), 2)             # that stretch, no more
            self.assertAlmostEqual(self.decoded[1], blank[1] - blank[0] + 2.4, delta=0.7)
            self.assertFalse(heard.hole)
            self.assertAlmostEqual(heard.mended, blank[0], delta=0.01)
            for (word, at), (same, true, _end) in zip(heard.words, self._spoken(1, 20)):
                self.assertEqual(word, same)
                self.assertAlmostEqual(at, true, delta=0.02)   # in the time of the clip

    def test_a_stumble_in_a_sentence_that_goes_on_stays_out(self):
        # "Advice from people who, ac, actually, who have not done it": the model had passed
        # over it. Few words in the middle of a sentence are left out, and so is a restart.
        with _quiet():
            heard = self._hears((5.0, 7.0)).transcribe(self.speech)
        self.assertEqual(len(heard.split()), 34)
        self.assertFalse(heard.hole)                       # nothing to wait or to try again for
        self.assertEqual(len(self.decoded), 2)

        def restart(words):          # what was missing begins like what comes behind it
            at = self.pieces[-1][0]
            n = next(n for n, w in enumerate(words) if w[1] + at > 4.9)
            return words[:n] + [(again[0], *w[1:]) for again, w in zip(words[n + 6:], words[n:n + 2])] \
                + words[n + 2:]
        with _quiet():
            heard = self._hears((5.0, 8.0), other=restart).transcribe(self.speech)
        self.assertEqual(len(heard.split()), 32)

    def test_many_words_in_the_middle_of_a_sentence_are_no_stumble(self):
        with _quiet():
            self.assertEqual(self._hears((5.0, 8.0)).transcribe(self.speech), self.all)

    def test_the_start_and_the_end_count_too(self):
        for blank in ((1.0, 6.0), (15.0, 20.0)):
            with _quiet():
                self.assertEqual(self._hears(blank).transcribe(self.speech), self.all)
            self.assertAlmostEqual(self.decoded[1], 6.3, delta=0.7)

    def test_several_places_each_get_their_words(self):
        with _quiet():
            self.assertEqual(self._hears((4.0, 8.0), (11.0, 16.0)).transcribe(self.speech), self.all)
        self.assertEqual(len(self.decoded), 3)

    def test_blank_once_more_further_on_is_heard_once_more(self):
        # 23 s came out empty. Heard again there were 8 words, and then nothing for 12 s.
        def blank_again(words):
            return [w for w in words if len(self.decoded) > 2 or not 8.0 <= w[1] + self.pieces[-1][0] < 14.0]
        with _quiet():
            heard = self._hears((1.0, 16.0), other=blank_again).transcribe(self.speech)
        self.assertEqual(heard, self.all)
        self.assertEqual(len(self.decoded), 3)
        self.assertLess(self.decoded[2], self.decoded[1] - 5.0)      # only what was still missing
        self.assertAlmostEqual(heard.mended, 0.0, delta=1.01)        # nothing behind that is settled

    def test_often_the_silence_in_front_was_to_blame(self):
        # Heard on its own the place gave nothing; the whole clip without its lead-in does.
        engine = self._engine(self._spoken(1, 8) + self._spoken(14, 20), [],
                              self._spoken(1, 20, at=0.85))
        with _quiet():
            heard = engine.transcribe(self.speech)
        self.assertEqual(heard, self.all)
        self.assertEqual(len(self.decoded), 3)
        self.assertAlmostEqual(self.decoded[2], 19.15, delta=0.05)    # 150 ms of silence kept
        self.assertAlmostEqual(heard.words[0][1], 1.0, delta=0.02)

    def test_the_last_words_are_missed_sooner(self):
        # "See you there.", 1.2 s long, was gone. In the middle a stretch like that is a
        # breath or a cough more often than words.
        self.speech, self.begins = self._clip((0.2, self.QUIET), (10.0, self.HOT)), 0.2
        with _quiet():
            heard = self._hears((8.6, 10.2)).transcribe(self.speech)
        self.assertEqual(len(heard.split()), 20)
        self.assertEqual(self._transcribe(self._hears((5.0, 6.1)), self.speech), 18)
        self.assertEqual(len(self.decoded), 1)

    def test_a_softer_voice_behind_you_is_not_listened_to(self):
        # The radio went on while you were thinking: 20 dB softer, but plainly words.
        for softer, passes in ((0.1, 1), (0.7, 2)):
            self.speech = self._clip((1.0, self.QUIET), (7.0, self.HOT), (5.0, self.HOT * softer),
                                     (7.0, self.HOT))
            self._transcribe(self._hears((8.0, 13.0)), self.speech)
            self.assertEqual(len(self.decoded), passes)

    def test_a_missing_sentence_is_no_softer_for_its_pauses(self):
        # Whispered, with a breath after every word or two: its loud moments are as loud as the
        # others, but they are few, and over all of the gap it seemed to be somebody else.
        sentence = [(0.2, self.HOT * 0.8), (0.4, self.HOT * 0.2), (0.65, self.QUIET)] * 4
        self.speech = self._clip((1.0, self.QUIET), (7.0, self.HOT), *sentence, (7.0, self.HOT))
        self._transcribe(self._hears((8.0, 13.0)), self.speech)
        self.assertEqual(len(self.decoded), 2)

    def test_words_are_never_glued_together_at_a_seam(self):
        # "at most four timeswait 2 seconds": behind the gap the model went on as if it
        # were in the middle of a word.
        engine = self._hears((8.0, 14.0))
        decode = engine._decode

        def without_a_space(audio):
            out = decode(audio)
            if len(self.decoded) == 1:
                out.sentences[0].tokens[14].text = out.sentences[0].tokens[14].text.strip()
            return out
        engine._decode = without_a_space
        with _quiet():
            self.assertEqual(engine.transcribe(self.speech), self.all)

    def test_laughter_and_noise_are_not_written_down(self):
        for said in (lambda _w: [("ha", x, x + 0.5) for x in np.arange(0.1, 6, 0.5)],
                     lambda _w: [("hm", 2.0, 2.4), ("hm.", 3.0, 3.4)], lambda _w: []):
            engine = self._hears((8.0, 14.0), other=said)
            self.assertEqual(self._transcribe(engine, self.speech), 26)
            self.assertEqual(len(self.decoded), 3)

    def test_a_number_said_alone_is_no_noise(self):
        engine = self._hears((8.0, 14.0), other=lambda words: [
            w for w in words if w[1] < 1.4] + [("555-213-8807.", 3.0, 5.0)])
        with _quiet():
            self.assertIn("555-213-8807.", engine.transcribe(self.speech))

    def test_a_second_decode_without_clearly_more_words_is_not_used(self):
        holed = self._spoken(1, 8) + self._spoken(14, 20)
        for again in (holed[2:], holed + holed[:2]):
            engine = self._engine(holed, [], again)
            self.assertEqual(self._transcribe(engine, self.speech), len(holed))
            self.assertEqual(len(self.decoded), 3)

    def test_complete_transcripts_pauses_and_short_clips_are_decoded_once(self):
        pause = self._clip((1.0, self.QUIET), (8.0, self.HOT), (5.0, self.QUIET), (6.0, self.HOT))
        short = self._clip((0.5, self.QUIET), (2.4, self.HOT))
        for clip, heard in ((self.speech, self._spoken(1, 20)),
                            (pause, self._spoken(1, 9) + self._spoken(14, 20)),
                            (short, self._spoken(0.5, 1))):
            self.assertEqual(self._transcribe(self._engine(heard), clip), len(heard))
            self.assertEqual(len(self.decoded), 1)

    def test_a_clip_of_a_few_seconds_that_comes_back_empty_is_decoded_again(self):
        # Two recordings of strangers, 6 and 11 s of clear speech, gave no word at all. The
        # silence in front was to blame, so the second try is without it.
        for seconds in (5.0, 10.0):
            clip = self._clip((1.0, self.QUIET), (seconds, self.HOT))
            engine = self._engine([], self._spoken(1, seconds + 1, at=0.75))
            self.assertEqual(self._transcribe(engine, clip), 2 * seconds)
            self.assertAlmostEqual(self.decoded[1], seconds + 0.45, delta=0.05)

    def test_the_zeros_a_recording_starts_with_are_not_the_room(self):
        # As one tenth of the clip they would drag "quiet" down to -180 dBFS, and
        # then the room itself would count as sound.
        room = self._clip((2.0, self.QUIET), (13.0, self.HOT), (5.0, self.QUIET))
        room[:int(1.9 * flow.SAMPLE_RATE)] = 0
        self._transcribe(self._engine(self._spoken(2, 15)), room)
        self.assertEqual(len(self.decoded), 1)

    def test_a_failing_second_decode_keeps_the_first(self):
        holed = self._spoken(1, 8) + self._spoken(14, 20)
        self.assertEqual(self._transcribe(self._engine(holed), self.speech), len(holed))


class _TokenCase(unittest.TestCase):
    @staticmethod
    def _tokens(text, at=0.0, step=0.4):
        """A token for each word and each mark; a word every 0.4 s."""
        out = []
        for piece in re.findall(r" ?[^\s.,?!]+|[.,?!]", text and " " + text):
            word = piece.startswith(" ")
            start = at if word else (out[-1].end if out else at)
            out.append(types.SimpleNamespace(text=piece, start=start, end=start + (0.24 if word else 0.0)))
            at += step * word
        return out


class SeamTests(_TokenCase):
    """What was heard on its own has to fit into its sentence."""

    def _joined(self, left, new, right, **kw) -> str:
        left, new, right = map(self._tokens, (left, new, right))
        return "".join(t.text for t in [*left, *flow._seam(left, new, right, **kw), *right]).strip()

    def test_a_sentence_goes_on_with_a_small_letter(self):
        self.assertEqual(self._joined("we call the ledger API", "And write a test.", ""),
                         "we call the ledger API and write a test.")
        self.assertEqual(self._joined("we call", "The bank first.", "and then the office"),
                         "we call the bank first and then the office")

    def test_a_new_sentence_and_a_name_keep_their_capital(self):
        self.assertEqual(self._joined("It starts this week.", "Her new manager is Jordan.", ""),
                         "It starts this week. Her new manager is Jordan.")
        self.assertEqual(self._joined("and then", "Austin called us", ""), "and then Austin called us")
        self.assertEqual(self._joined("and then", "I'm leaving", ""), "and then I'm leaving")
        self.assertEqual(self._joined("", "The first words were gone.", "Then it went on."),
                         "The first words were gone. Then it went on.")
        self.assertEqual(self._joined("I am Dana.", "looking forward to it.", ""),
                         "I am Dana. Looking forward to it.")

    def test_a_word_heard_on_both_sides_is_written_once(self):
        self.assertEqual(self._joined("in the shop", "Shop we saw the", "the new one"),
                         "in the shop we saw the new one")
        self.assertEqual(self._joined("yes", "Yes.", "no"), "yes no")

    def test_german_nouns_keep_their_capital(self):
        self.assertEqual(self._joined("Er gab mir die", "Hand und ging.", "", english=False),
                         "Er gab mir die Hand und ging.")


class MendTests(_TokenCase):
    """The place is heard with the words around it: only what lies between them is new."""

    def _mended(self, left, again, right, gap, begins) -> str:
        """`gap`: how many words are missing. `begins`: the word of `left` that `again` starts at."""
        known, n = self._tokens(left), len(left.split())
        behind = self._tokens(right, at=(n + gap) * 0.4)
        end, start = known[-1].end if known else 0.0, behind[0].start if behind else 99.0
        out = flow._mend(known, self._tokens(again, at=begins * 0.4 + 0.07), behind, end, start)
        return "".join(t.text for part in out for t in part).strip()

    def test_only_what_lies_between_the_known_words_is_added(self):
        self.assertEqual(self._mended("so we are over by seven", "over by seven thousand wait no the budget",
                                      "the budget was higher", 3, 3),
                         "so we are over by seven thousand wait no the budget was higher")

    def test_a_word_truly_said_twice_stays(self):
        self.assertEqual(self._mended("the code is five", "is five five one two and then", "and then nine", 3, 2),
                         "the code is five five one two and then nine")

    def test_the_marks_and_capitals_around_it_are_heard_again(self):
        # The first pass had closed the sentence there, or gone on in the middle of one.
        self.assertEqual(self._mended("Yeah I don't know.", "I don't know, let us see. What kind", "what kind of snack", 3, 1),
                         "Yeah I don't know, let us see. What kind of snack")
        self.assertEqual(self._mended("Try it at most", "at most four times. Wait two", "wait two seconds", 2, 2),
                         "Try it at most four times. Wait two seconds")

    def test_a_known_word_heard_differently_is_cut_by_the_clock(self):
        self.assertEqual(self._mended("we changed the role", "the roll of the new hire is", "is open", 4, 2),
                         "we changed the role of the new hire is open")

    def test_at_the_end_nothing_follows(self):
        self.assertEqual(self._mended("call the ledger API", "ledger API. And write a test.", "", 0, 2),
                         "call the ledger API. And write a test.")

    def test_nothing_new_changes_nothing(self):
        self.assertEqual(self._mended("one two three", "two three. Four five", "four five", 0, 1),
                         "one two three four five")


class SilentPressTests(_EngineCase):
    """A press without speech made the engine answer "Yeah."."""

    def _said(self, text, clip) -> str:
        engine = self._engine([(text, 0.0, 0.4)])
        with _quiet():
            return engine.transcribe(clip)

    ROOM = 0.0006                        # -64 dBFS

    def test_a_one_word_guess_on_room_noise_is_dropped(self):
        for word in ("Yeah.", "Okay.", "okay", "Uh", "Mm-hmm.", "Right."):
            self.assertEqual(self._said(word, self._clip((0.6, self.ROOM))), "", word)

    def test_a_key_click_does_not_make_it_speech(self):
        clip = self._clip((0.6, self.ROOM))
        clip[3000:3320] = 0.2            # 20 ms
        self.assertEqual(self._said("Yeah.", clip), "")

    def test_a_spoken_reply_is_kept_however_short(self):
        for level in (0.03, 0.006):      # -30 dBFS, and a whisper at -44
            clip = self._clip((0.2, self.ROOM), (0.3, level), (0.2, self.ROOM))
            self.assertEqual(self._said("Yeah.", clip), "Yeah.")

    def test_any_other_text_is_never_touched(self):
        for text in ("Yes.", "Yeah, right.", "No.", "Stop"):
            self.assertEqual(self._said(text, self._clip((0.6, self.ROOM))), text)


class VoiceUndoTests(unittest.TestCase):
    def _undo(self, text):
        return flow.apply_undo(text, flow.DEFAULT_CONFIG)

    def test_ordinary_sentences_that_end_like_a_command_are_typed(self):
        for text in ("Please don't delete that.",
                     "I want you to delete that. Then run the tests again.",
                     "If the build fails, undo that.",
                     "Why would you cancel that?",
                     "There are two copies. Please delete that.",
                     "No quiero borrar eso.",
                     "Si falla, deshaz eso.",
                     "\"Never mind,\" she said, and left.",
                     "He said, \"Never mind.\"",
                     "I never mind waiting."):
            self.assertEqual(self._undo(text), (text, 0), text)

    def test_commands_retract_the_sentence_before_them(self):
        for text, kept in (
                ("Send it on Friday. Scratch that. Send it on Monday.", "Send it on Monday."),
                ("Send it on Friday. Actually, scratch that. Send it on Monday.",
                 "Send it on Monday."),
                ("Buy milk. Call Ann. No wait, delete that.", "Buy milk."),
                ("Tuesday, scratch that, Wednesday.", "Wednesday."),
                ("I'll be there at five — never mind.", ""),
                ("Compra leche. Llama a Ana. Bueno, borra eso.", "Compra leche."),
                ("Nos vemos el lunes, olvídalo.", ""),
                ("Nos vemos el lunes. ¡Olvídalo! Mejor el martes.", "Mejor el martes.")):
            self.assertEqual(self._undo(text), (kept, 0), text)

    def test_alone_they_retract_the_previous_dictation(self):
        for text in ("Never mind.", "Actually, never mind.", "Delete that!", "¡Olvídalo!",
                     "“Scratch that.”", "Okay, scratch that."):
            self.assertEqual(self._undo(text), ("", 1), text)


class InflectedWordsAreNotNamesTests(unittest.TestCase):
    WORDS = frozenset("fail file payment plan meet deploy the to of new call for".split())

    def _fix(self, text, terms, lang="en"):
        with mock.patch.object(flow, "_english_words", return_value=self.WORDS):
            return flow.fuzzy_correct_text(text, terms, lang=lang)

    def test_an_inflected_word_is_left_alone(self):
        for text, terms in (("the payment fails again", ["Files"]),
                            ("we call for new meetings", ["Metings"]),
                            ("Planning the deploys", ["Plannin", "Deploy"])):
            self.assertEqual(self._fix(text, terms), text)

    def test_misheard_names_are_still_repaired(self):
        self.assertEqual(self._fix("deploy to versel", ["Vercel"]), "deploy to Vercel")
        self.assertEqual(self._fix("call Jenkens for the plan", ["Jenkins"]),
                         "call Jenkins for the plan")


class CorrectedAwaySpellingsTests(unittest.TestCase):
    def _terms(self, corrections, vocab):
        store = {w.lower(): {"form": w, "count": n, "last": 0} for w, n in vocab.items()}
        with (mock.patch.object(flow, "load_corrections", return_value=corrections),
              mock.patch.object(flow, "_read_json", return_value=store)):
            return flow.distinctive_terms()

    def test_a_spelling_you_corrected_away_is_not_a_target(self):
        terms = self._terms({"superbase": "Supabase"}, {"Superbase": 9, "Vercel": 3})
        self.assertEqual(terms, ["Supabase", "Vercel"])

    def test_a_word_that_is_both_heard_and_correct_stays(self):
        self.assertIn("Klaus", self._terms({"Claus": "Klaus", "Klaus": "Claus"}, {}))


class AccentedWordsTests(unittest.TestCase):
    """Outside English a learned accented word must not rewrite its neighbours."""

    TERMS = ["habló", "trabajó", "Andrés", "Bogotá"]

    def _fix(self, text, taught=(), lang="es"):
        with mock.patch.object(flow, "load_corrections",
                               return_value={f"x{i}": t for i, t in enumerate(taught)}):
            return flow.fuzzy_correct_text(text, self.TERMS, lang=lang)

    def test_other_forms_of_the_verb_stay(self):
        for text in ("Yo hablo con el banco cada lunes.", "Ahora trabajo desde casa.",
                     "Hablo con ella mañana."):
            self.assertEqual(self._fix(text), text)

    def test_a_capitalised_name_is_still_repaired(self):
        self.assertEqual(self._fix("Hoy vi a Andres en Bogota."), "Hoy vi a Andrés en Bogotá.")

    def test_a_taught_word_applies_everywhere(self):
        self.assertEqual(self._fix("ayer vi a andres", taught=["Andrés"]), "ayer vi a Andrés")


class LearnOnlyMishearingsTests(unittest.TestCase):
    WORDS = frozenset("part full time first second class high low level".split())

    def _learned(self, heard, fixed):
        saved = []
        with (mock.patch.object(flow, "_english_words", return_value=self.WORDS),
              mock.patch.object(flow, "_ax_read_value",
                                return_value=f"Please tell {fixed} about it today"),
              mock.patch.object(flow, "add_correction",
                                side_effect=lambda a, b, **_k: saved.append((a, b))), _quiet()):
            flow.learn_from_edit(object(), f"Please tell {heard} about it today")
        return saved

    def test_ordinary_edits_are_not_learned(self):
        for pair in ("part-time full-time", "first-class second-class", "v1 v2",
                     "GPT-4 GPT-5", "PDF PNG", "Android Androids", "Google Googled",
                     "Swift Swiftly", "Monday Tuesday"):
            self.assertEqual(self._learned(*pair.split()), [], pair)

    def test_misheard_names_are(self):
        for pair in ("Versal Vercel", "Superbase Supabase", "Shawn Sean", "Katherine Kathryn",
                     "Marcuss Marcus", "Hugging HuggingFace", "Olama Ollama"):
            self.assertEqual(self._learned(*pair.split()), [tuple(pair.split())], pair)


class VariableNamesTests(unittest.TestCase):
    def test_x_y_and_z_are_kept(self):
        for text in ("Set x to five and y to ten.", "Solve for x in this equation.",
                     "Rotate it around z by ten degrees.", "Call function f with it."):
            self.assertEqual(flow._drop_stray_letters(text), text)

    def test_cut_off_word_starts_still_go(self):
        for text, kept in (("So s deploy the agents.", "So deploy the agents."),
                           ("We need to n dial the client.", "We need to dial the client.")):
            self.assertEqual(flow._drop_stray_letters(text).split(), kept.split())


class SplitDecimalTests(unittest.TestCase):
    def test_a_decimal_that_came_apart_is_refused(self):
        self.assertFalse(flow._repair_output_ok("it weighs 3.5 kilos in total",
                                                "It weighs 3. 5 kilos in total."))

    def test_other_ways_to_write_the_number_pass(self):
        for src, out in (("we sold 1,200 units last week", "We sold 1200 units last week."),
                         ("meet me at 3.30 pm today", "Meet me at 3:30 pm today."),
                         ("it was 3, 4 or 5 people", "It was 3, 4 or 5 people.")):
            self.assertTrue(flow._repair_output_ok(src, out), out)


@unittest.skipIf(_mx is None, "needs mlx")
class DraftedCleanupTests(unittest.TestCase):
    """_generate_from_draft must write what plain greedy decoding writes. The
    fake model answers right only for a context that is exactly prompt + answer so
    far, so a cache left one token too long or too short shows at once."""

    END, LOST, VOCAB = 0, 1, 64
    PROMPT = [60, 61, 62]

    def _repairer(self, answer):
        test = self

        class Model:
            passes = 0

            def __call__(self, tokens, cache=None):
                type(self).passes += 1
                rows = []
                for t in tokens[0].tolist():
                    cache.append(t)
                    done = cache[len(test.PROMPT):]
                    right = cache[:len(test.PROMPT)] == test.PROMPT and done == answer[:len(done)]
                    nxt = (answer + [test.END])[len(done)] if right and len(done) <= len(answer) \
                        else test.LOST
                    rows.append([float(i == nxt) for i in range(test.VOCAB)])
                return _mx.array([rows])

        class Detokenizer:
            def reset(self):
                self.text = ""

            def add_token(self, t):
                self.text += f"{t} "

            def finalize(self):
                self.text = self.text.strip()

        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.model, rep._cache = Model(), []
        rep._cache_mod = types.SimpleNamespace(
            trim_prompt_cache=lambda c, n: c.__delitem__(slice(len(c) - n, None)))
        rep.tokenizer = types.SimpleNamespace(
            eos_token_ids={self.END}, eos_token_id=self.END, detokenizer=Detokenizer(),
            encode=lambda text, add_special_tokens: [int(t) for t in text.split()])
        return rep

    def _write(self, answer, draft, max_tokens=500):
        rep = self._repairer(answer)
        got = rep._generate_from_draft(self.PROMPT, " ".join(map(str, draft)), max_tokens)
        return [int(t) for t in got.split()], type(rep.model).passes

    def test_the_same_words_as_plain_decoding(self):
        rng = np.random.default_rng(3)
        for _ in range(150):
            draft = rng.integers(2, 50, rng.integers(1, 180)).tolist()
            answer = list(draft)
            for _ in range(rng.integers(0, 6)):          # swap, drop, insert, repeat
                i = int(rng.integers(0, len(answer) + 1))
                answer[i:i + int(rng.integers(0, 3))] = \
                    rng.integers(2, 50, rng.integers(0, 4)).tolist()
            self.assertEqual(self._write(answer, draft)[0], answer)

    def test_an_answer_unlike_the_draft_or_empty(self):
        for answer in ([], [5], list(range(2, 40))):
            self.assertEqual(self._write(answer, [50, 51, 52])[0], answer)

    def test_the_length_limit_holds(self):
        text = list(range(2, 50))
        for limit in (1, 7, 48):
            self.assertEqual(self._write(text, text, max_tokens=limit)[0], text[:limit])

    def test_an_unchanged_text_takes_a_handful_of_passes(self):
        text = np.random.default_rng(1).integers(2, 50, 180).tolist()
        got, passes = self._write(text, text)
        self.assertEqual(got, text)
        self.assertLessEqual(passes, 4)

    def test_only_an_engine_that_takes_a_draft_gets_one(self):
        class Engine:
            def generate_chat(self, messages, *, max_tokens, temp, **extra):
                self.extra = extra
                return messages[-1]["content"]
        cfg = {**flow.DEFAULT_CONFIG, "local_repair_strength": "light"}
        for takes in (True, False):
            engine = Engine()
            engine.takes_draft = takes
            with mock.patch.object(flow, "_get_local_repairer", return_value=engine):
                flow.local_repair("we went home", cfg, {})
            self.assertEqual(engine.extra, {"draft": "we went home", "keep": (None,)}
                             if takes else {})


class TargetAppTests(ProcessCase):
    """A clip belongs to the app you spoke it into, however long it waited."""

    MAIL, NOTES = ("Mail", "com.apple.mail", 11), ("Notes", "com.apple.Notes", 22)

    def test_a_clip_that_waited_is_not_typed_into_another_app(self):
        flow._focused_app_info.return_value = self.NOTES     # in front by now
        log = self.process(target=self.MAIL)
        flow.insert_text.assert_not_called()
        flow._pbcopy.assert_called_once()
        self.assertIn("left on clipboard", log)
        self.assertEqual(self.app._record_history.call_args.kwargs["app"], "Mail")

    def test_the_app_is_noted_at_key_up(self):
        seen = []
        self.app._process = lambda audio, **kw: seen.append(kw["target"])
        flow._focused_app_info.return_value = self.MAIL
        self.app.recorder.start()
        with _quiet():
            self.app._end()
            flow._focused_app_info.return_value = self.NOTES
            self.app._work_q.put(None)
            self.app._transcription_worker()
        self.assertEqual(seen, [self.MAIL])

    def test_an_unknown_app_is_looked_up_again(self):
        flow._focused_app_info.return_value = self.NOTES
        self.process(target=(None, None, None))
        flow.insert_text.assert_called_once()


class PressWhileTheMicClosesTests(unittest.TestCase):
    """Release, then press again within ~0.1 s: the second press must count."""

    def _app(self, stop_seconds=0.1, **cfg):
        app = _app(FakeRecorder(stop_seconds=stop_seconds), **cfg)
        self.clips = []
        app._process = lambda audio, **_kw: self.clips.append(len(audio))
        _start_workers(self, app)
        return app

    def _down(self, app):
        app._key_down = True
        app._on_key_down()

    def _up(self, app):
        app._key_down = False
        app._on_key_up()

    def _first_dictation_then_press(self, app):
        self._down(app)
        self.assertTrue(_wait(lambda: app.recorder.recording))
        self._up(app)
        self.assertTrue(_wait(lambda: app._mic_stopping))
        self._down(app)                                   # while the mic is closing

    def setUp(self):
        for name in ("_focused_app_info", "play"):
            patch = mock.patch.object(flow, name, return_value=(None, None, None))
            patch.start()
            self.addCleanup(patch.stop)
        # no idle warm-up in the queue
        patch = mock.patch.object(flow.FlowApp, "_request_idle_warmup")
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_key_still_held_is_recorded(self):
        with _quiet():
            app = self._app()
            self._first_dictation_then_press(app)
            self.assertTrue(_wait(lambda: app.recorder.recording and not app._mic_stopping))
            self._up(app)
            self.assertTrue(_wait(lambda: len(self.clips) == 2))
        self.assertFalse(app.recorder.recording)

    def test_a_double_tap_leaves_the_mic_closed(self):
        with _quiet():
            app = self._app()
            self._first_dictation_then_press(app)
            self._up(app)
            self.assertTrue(_wait(lambda: len(self.clips) == 1))
            time.sleep(0.05)
        self.assertFalse(app.recorder.recording or app._capture_requested)

    def test_a_release_during_the_restart_does_not_leave_the_mic_open(self):
        app = _app()
        app._press_during_stop = app._key_down = True
        request = app._request_capture

        def release_first(begin):
            if begin:
                self._up(app)              # a no-op: nothing is recording yet
            request(begin)
        app._request_capture = release_first
        app._start_the_press_that_waited()
        self.assertFalse(app._capture_requested)

    def test_a_stuck_mic_still_ignores_the_press(self):
        app = _app()
        app._press_during_stop = app._key_down = True
        app.recorder.closing = True
        app._start_the_press_that_waited()
        self.assertFalse(app._capture_requested)

    def test_toggle_mode_ignores_it_as_before(self):
        app = _app(mode="toggle")
        app._mic_stopping = True
        with _quiet():
            self._down(app)
        self.assertFalse(app._capture_requested or app._press_during_stop)


class EarlyHandOverTests(unittest.TestCase):
    """The clip is complete when the audio thread takes its last block; CoreAudio
    needs ~0.1 s more to close. Transcription must not wait for that."""

    class Stream:
        """10 ms blocks numbered 1, 2, 3...; a close that takes `wind_down` s."""

        def __init__(self, wind_down=0.1, answers=True, late_blocks=0):
            self.wind_down, self.answers, self.late = wind_down, answers, late_blocks
            self.block = 0

        def __call__(self, *, callback, finished_callback, **_kw):
            self.callback, self.finished = callback, finished_callback
            return self

        def _one(self):
            self.block += 1
            self.callback(np.full((160, 1), self.block, np.float32), 160, None, None)

        def start(self):
            self.live = True
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self):
            while self.live:
                time.sleep(0.005)
                try:
                    if self.answers or self.block < 5:
                        self._one()
                except CallbackStop:
                    for _ in range(self.late):         # a driver that doesn't stop at once
                        try:
                            self._one()
                        except CallbackStop:
                            pass
                    time.sleep(self.wind_down)
                    self.finished()
                    return

        def stop(self):
            self.live = False

        def close(self):
            pass

    def _recorder(self, stream, on_clip="queue") -> flow.Recorder:
        rec = flow.Recorder.__new__(flow.Recorder)
        rec._sd = types.SimpleNamespace(InputStream=stream, CallbackStop=CallbackStop)
        rec._frames, rec._stream, rec._abandoned, rec.recording = [], None, [], False
        rec._lock, rec._frames_lock = threading.Lock(), threading.Lock()
        rec._audio_flowing = threading.Event()
        self.handed = []
        rec.on_clip = ((lambda clip: self.handed.append((time.monotonic(), clip)))
                       if on_clip == "queue" else on_clip)
        rec.start()
        self.assertTrue(_wait(lambda: stream.block >= 5))
        return rec

    def _whole(self, clip):
        """Consecutive block numbers, i.e. nothing lost, repeated or reordered."""
        numbers = clip[::160]
        self.assertTrue(np.array_equal(numbers, np.arange(numbers[0], numbers[-1] + 1)))
        return len(numbers)

    def test_the_whole_clip_arrives_before_the_mic_has_closed(self):
        for late in (0, 2):
            rec = self._recorder(self.Stream(wind_down=0.15, late_blocks=late))
            t0 = time.monotonic()
            returned = rec.stop()
            closed = time.monotonic()
            self.assertEqual(len(self.handed), 1)
            at, clip = self.handed[0]
            self.assertLess(at - t0, 0.1)
            self.assertGreater(closed - t0, 0.14)
            self.assertGreaterEqual(self._whole(clip), 4)
            self.assertIs(returned, clip)
            self.assertTrue(rec.handed_over)
            self.assertIsNone(rec._taken)            # no recording is kept around
            self.assertIn("0 ms missing", rec.last_capture.replace("1 ms", "0 ms"))

    def test_without_a_callback_the_clip_comes_back_the_old_way(self):
        rec = self._recorder(self.Stream(answers=False))
        rec.CALLBACK_STOP_WAIT = 0.05
        clip = rec.stop()
        self.assertEqual((len(self.handed), rec.handed_over), (0, False))
        self.assertEqual(self._whole(clip), 5 if clip[0] == 1 else 4)

    def test_a_failing_hand_over_neither_loses_the_clip_nor_skips_the_close(self):
        def fail(_clip):
            raise RuntimeError("queue")
        rec = self._recorder(self.Stream(wind_down=0.1), on_clip=fail)
        t0 = time.monotonic()
        with _quiet():
            clip = rec.stop()
        self.assertGreater(time.monotonic() - t0, 0.09)
        self.assertFalse(rec.handed_over)
        self.assertGreaterEqual(self._whole(clip), 4)

    def _dictate(self, stream, **recorder):
        app = _app(self._recorder(stream), min_seconds=0.0)
        for name, value in recorder.items():
            setattr(app.recorder, name, value)
        app.recorder.on_clip = app._queue_clip
        app._restart_after_audio_wedge = mock.Mock()
        sounds = []
        with (mock.patch.object(flow, "play", lambda s, *_a, **_k: sounds.append(
                  (s, app._work_q.qsize(), app._mic_stopping))),
              mock.patch.object(flow, "_focused_app_info", return_value=(None, None, None)),
              _quiet()):
            app._end()
        return app, sounds

    def test_the_app_queues_one_clip_and_pops_once_the_mic_is_closed(self):
        app, sounds = self._dictate(self.Stream())
        self.assertEqual(app._work_q.qsize(), 1)
        self.assertEqual(sounds, [("Pop", 1, False)])

    def test_a_stuck_close_still_delivers_one_clip_and_restarts(self):
        app, _sounds = self._dictate(self.Stream(wind_down=0.6), STOP_TIMEOUT=0.1,
                                     STOP_GIVE_UP=0.3, wedged=True)
        self.assertEqual(app._work_q.qsize(), 1)
        app._restart_after_audio_wedge.assert_called_once()

    def test_a_recording_that_is_too_short_is_still_ignored(self):
        app = _app(self._recorder(self.Stream()), min_seconds=60)
        app.recorder.on_clip = app._queue_clip
        with (mock.patch.object(flow, "_focused_app_info", return_value=(None, None, None)),
              _quiet()):
            app._end()
        self.assertTrue(app._work_q.empty())
        self.assertEqual(app.statuses[-1], "🎙️")


class StatusAfterAWarmupTests(IdleWarmupTests):
    def test_the_pill_does_not_stay_on_transcribing(self):
        # A long clip is in the works when the key is brushed: its warm-up token
        # is still queued when that clip ends.
        app = self._app(idle=60)
        app._work_q.put((np.zeros(10, np.float32), time.monotonic()))
        app._process = lambda audio, **_kw: app._work_q.put(app._idle_warm_token)
        with _quiet():
            _start_workers(self, app)
            self.assertTrue(_wait(lambda: self.log == ["speech", "cleanup"]))
            self.assertTrue(_wait(lambda: app._work_q.unfinished_tasks == 0))
            self.assertTrue(_wait(lambda: app.statuses[-1:] == ["🎙️"]), app.statuses)


class NumberListsTests(unittest.TestCase):
    def test_a_list_that_gets_its_commas_is_accepted(self):
        for src, out in (("we sold 40 50 and 60 boxes this week", "We sold 40, 50, and 60 boxes this week."),
                         ("call me at 9 10 or 11 tomorrow", "Call me at 9, 10, or 11 tomorrow.")):
            self.assertTrue(flow._repair_output_ok(src, out), out)

    def test_split_numbers_are_still_refused(self):
        for src, out in (("it weighs 3.5 kilos in total", "It weighs 3. 5 kilos in total."),
                         ("we sold 1,200 units last week", "We sold 1, 200 units last week."),
                         ("meet me at 3:30 pm today", "Meet me at 3: 30 pm today.")):
            self.assertFalse(flow._repair_output_ok(src, out), out)


class SwappedPrefixTests(LearnOnlyMishearingsTests):
    def test_a_swapped_prefix_is_a_change_of_mind(self):
        for pair in ("pre-production post-production", "pre-sales post-sales",
                     "intra-company inter-company", "pre-launch post-launch"):
            self.assertEqual(self._learned(*pair.split()), [], pair)


class SoftenedUndoTests(VoiceUndoTests):
    def test_going_on_talking_spares_the_previous_dictation(self):
        for text, kept in (("Sorry, never mind, I found it.", "I found it."),
                           ("Oh wait, never mind. It works now.", "It works now."),
                           ("Ay, olvídalo. Ya lo encontré.", "Ya lo encontré.")):
            self.assertEqual(self._undo(text), (kept, 0), text)

    def test_the_bare_command_still_reaches_back(self):
        self.assertEqual(self._undo("Never mind. Book the dentist."), ("Book the dentist.", 1))
        self.assertEqual(self._undo("Actually, never mind."), ("", 1))
        self.assertEqual(self._undo("Okay, scratch that."), ("", 1))


class StuckKeyTests(unittest.TestCase):
    def test_a_held_key_that_repeats_does_not_restart_after_the_cap(self):
        app = _app()
        app._press_during_stop = app._key_down = app._ran_to_cap = True
        app._start_the_press_that_waited()
        self.assertFalse(app._capture_requested)

    def test_the_next_recording_clears_it(self):
        app = _app()
        app._ran_to_cap = True
        with mock.patch.object(flow.FlowApp, "_request_idle_warmup"), _quiet():
            app._begin()
        self.assertFalse(app._ran_to_cap)


class TwoPastesInARowTests(unittest.TestCase):
    def test_the_second_leaves_the_app_time_to_read_the_first(self):
        app, when = _app(), []
        with (mock.patch.object(flow, "insert_text", lambda *_a: when.append(time.monotonic()) or True),
              mock.patch.object(flow, "_focused_app_info", return_value=("Notes", "x", 7))):
            for text in ("first", "second"):
                self.assertEqual(app._insert_where_spoken(text, {}, 7), (True, False))
            self.assertGreater(when[1] - when[0], 0.2)
            time.sleep(0.25)
            started = time.monotonic()
            app._insert_where_spoken("later", {}, 7)
        self.assertLess(when[2] - started, 0.05)


class ClipboardOnQuitTests(unittest.TestCase):
    def test_quitting_after_a_paste_brings_the_clipboard_back_first(self):
        restored = []
        real = threading.Timer
        with (mock.patch.object(flow.threading, "Timer", lambda _s, fn: real(0.15, fn)),
              mock.patch.object(flow, "_clip_change_count", return_value=7),
              mock.patch.object(flow, "_clip_restore", side_effect=restored.append), _quiet()):
            flow._clip_schedule_restore(7, ("text", "ORIGINAL"))
            _app()._shutdown_runtime()
        self.assertEqual(restored, [("text", "ORIGINAL")])

    def test_nothing_pending_nothing_to_wait_for(self):
        flow._CLIP_PENDING = None
        started = time.monotonic()
        flow._clip_wait_for_restore()
        self.assertLess(time.monotonic() - started, 0.1)


class SoundOrderTests(EarlyHandOverTests):
    """Early hand-over must not change what you hear: "Pop" comes first."""

    def _sounds(self, waiting=0, full=False, token=False):
        app = _app(self._recorder(self.Stream()), min_seconds=0.0)
        app.recorder.on_clip = app._queue_clip
        for _ in range(app._work_q.maxsize if full else waiting):
            app._work_q.put(("an earlier clip",))
        if token:
            app._work_q.put(app._idle_warm_token)
        heard = []
        with (mock.patch.object(flow, "play", lambda s, *_a, **_k: heard.append(s)),
              mock.patch.object(flow, "_focused_app_info", return_value=(None, None, None)),
              _quiet()):
            app._end()
        self.assertFalse(app._pop_due)
        return heard

    def test_queue_cues_follow_the_pop(self):
        self.assertEqual(self._sounds(waiting=1), ["Pop", "Morse"])
        self.assertEqual(self._sounds(full=True), ["Pop", "Basso"])
        self.assertEqual(self._sounds(), ["Pop"])
        self.assertEqual(self._sounds(token=True), ["Pop"])      # nobody waits but a warm-up

    def test_a_result_that_beats_the_closing_mic_waits_for_the_pop(self):
        app = _app()
        app._pop_due = True
        threading.Timer(0.08, setattr, (app, "_pop_due", False)).start()
        started = time.monotonic()
        app._wait_for_pop()
        self.assertTrue(0.06 < time.monotonic() - started < 0.3)


class SmallReviewPointsTests(_EngineCase, ProcessCase):
    def setUp(self):
        ProcessCase.setUp(self)

    def test_a_tap_of_pure_zeros_is_no_reason_for_an_error_sound(self):
        self.app.transcriber.transcribe.return_value = ""
        self.process(np.zeros(4800, np.float32))
        self.assertEqual(self.sounds, [])

    def test_no_second_decode_for_a_lead_in_too_short_to_matter(self):
        clip = self._clip((0.2, self.QUIET), (19.8, self.HOT))
        engine = self._engine([("word", t, t + 0.5) for t in np.arange(5, 20, 0.5)], [])
        with _quiet():
            engine.transcribe(clip)
        self.assertEqual(len(self.decoded), 2)           # the first seconds on their own
        self.assertLess(self.decoded[1], 7.0)


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class EightBitSpeechModelTests(unittest.TestCase):
    """The v2 checkpoint is kept in 8 bits; its file and every other model aren't touched."""

    V2 = "mlx-community/parakeet-tdt-0.6b-v2"
    V3 = "mlx-community/parakeet-tdt-0.6b-v3"

    def _load(self, name=V2, **options):
        """The real __init__ around a small network; returns (engine, loads)."""
        loads = []

        def from_pretrained(path):
            _mx.random.seed(0)
            block = _nn.Module()
            block.linear, block.norm = _nn.Linear(64, 64), _nn.LayerNorm(64)
            block.conv = _nn.Module()
            block.conv.pointwise_conv1 = _nn.Conv1d(64, 128, 1, bias=False)
            block.conv.pointwise_conv2 = _nn.Conv1d(128, 64, 1, bias=False)
            block.conv.depthwise_conv = _nn.Conv1d(64, 64, 9, groups=64, bias=False)
            net = _nn.Module()
            net.encoder, net.joint = _nn.Module(), _nn.Linear(64, 64)
            net.encoder.layers = [block]
            net.set_dtype(_mx.bfloat16)
            loads.append(path)
            return net
        with (mock.patch("parakeet_mlx.from_pretrained", from_pretrained),
              mock.patch.object(flow, "_hf_cached_snapshot", return_value=Path("/cached")),
              mock.patch.object(flow.ParakeetTranscriber, "warm_up", return_value=0.0),
              mock.patch("sys.stderr", new_callable=io.StringIO)):
            return flow.ParakeetTranscriber(name, "en", **options), loads

    @staticmethod
    def _answer(engine):
        x = _mx.random.normal((1, 5, 64), key=_mx.random.key(1)).astype(engine._encoder_type)
        block = engine.model.encoder.layers[0]
        x = block.conv.pointwise_conv1(block.norm(block.linear(x)))
        return np.array(block.conv.pointwise_conv2(x).astype(_mx.float32))

    def test_v2_is_stored_in_8_bits_and_still_answers_the_same(self):
        engine, loads = self._load()
        block = engine.model.encoder.layers[0]
        for matrix in (block.linear, block.conv.pointwise_conv1, block.conv.pointwise_conv2,
                       engine.model.joint):
            self.assertIsInstance(matrix, _nn.QuantizedLinear)
            self.assertEqual((matrix.bits, matrix.group_size), (8, 64))
        self.assertIs(type(block.conv.depthwise_conv), _nn.Conv1d)
        self.assertIs(type(block.norm), _nn.LayerNorm)
        self.assertEqual(engine._encoder_type, _mx.float16)      # the encoder's own type...
        self.assertEqual(block.norm.weight.dtype, _mx.float16)
        self.assertEqual(engine.model.joint.scales.dtype, _mx.bfloat16)     # ...only its
        self.assertEqual(len(loads), 1)
        published, _ = self._load(eight_bit=False)
        np.testing.assert_allclose(self._answer(engine), self._answer(published), atol=0.06)

    def test_v3_and_unknown_checkpoints_stay_as_published(self):
        for name in (self.V3, "someone/else"):
            engine = self._load(name)[0]
            self.assertIs(type(engine.model.encoder.layers[0].linear), _nn.Linear, name)
            self.assertEqual(engine._encoder_type, _mx.float32, name)

    def test_the_setting_turns_it_off(self):
        self.assertIs(type(self._load(eight_bit=False)[0].model.encoder.layers[0].linear),
                      _nn.Linear)
        for value in (True, False):
            with (mock.patch.object(flow, "ParakeetTranscriber") as made,
                  mock.patch.object(flow, "_ACTIVE_ASR_BACKEND", None), _quiet()):
                flow.build_transcriber({**flow.DEFAULT_CONFIG, "parakeet_8bit": value})
            self.assertIs(made.call_args.kwargs["eight_bit"], value)

    def test_a_failed_conversion_loads_the_published_weights_again(self):
        def halfway(model, **_k):
            model.encoder.layers[0].linear = None
            raise RuntimeError("no memory")
        with mock.patch("mlx.nn.quantize", halfway):
            engine, loads = self._load()
        self.assertEqual(len(loads), 2)
        block = engine.model.encoder.layers[0]
        self.assertIs(type(block.linear), _nn.Linear)
        self.assertIs(type(block.conv.pointwise_conv1), _nn.Conv1d)
        self.assertEqual(engine._encoder_type, _mx.float32)       # published = in full


if __name__ == "__main__":
    unittest.main()

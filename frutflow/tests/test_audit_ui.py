"""Regression tests for the audited UI defects: Settings, History, Transcribe,
Onboarding and FlowApp._transcribe_path.

Every on-disk path flow.py writes is pointed at a temp dir first, so the real
~/.flowdictate is never touched. Nothing here writes the general pasteboard
(Copy is exercised only through its "Copied" feedback), runs a modal alert, or
opens System Settings: those calls are patched out. The AppKit tests build
real controllers offscreen and are skipped where Cocoa is unavailable.
"""

from __future__ import annotations

import io
import json
import queue
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    from Cocoa import NSApplication, NSDate, NSPasteboard, NSRunLoop
    HAVE_COCOA = True
except Exception:  # noqa: BLE001
    HAVE_COCOA = False

SR = flow.SAMPLE_RATE


def _spin(seconds=0.05):
    """Let queued main-queue blocks and timers run."""
    NSRunLoop.currentRunLoop().runUntilDate_(
        NSDate.dateWithTimeIntervalSinceNow_(seconds))


class _TempHome:
    """Point every path flow.py persists to at a temp dir."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self._stack = ExitStack()

    def __enter__(self):
        for name in ("CONFIG_DIR",):
            self._stack.enter_context(mock.patch.object(flow, name, self.dir))
        for name, fname in (("CONFIG_PATH", "config.json"),
                            ("HISTORY_PATH", "history.json"),
                            ("STATS_PATH", "stats.json"),
                            ("CORRECTIONS_PATH", "corrections.json"),
                            ("CORRECTION_EXAMPLES_PATH", "correction_examples.json"),
                            ("VOCAB_PATH", "vocab.json")):
            self._stack.enter_context(
                mock.patch.object(flow, name, self.dir / fname))
        return self

    def __exit__(self, *exc):
        self._stack.close()
        self._tmp.cleanup()


# ---------------------------------------------------------------------------
# FlowApp._transcribe_path: pieces, lock released between them, cancel
# ---------------------------------------------------------------------------
class FilePiecesTests(unittest.TestCase):
    def test_short_file_is_one_piece(self):
        audio = np.ones(SR * 30, dtype=np.float32)
        pieces = flow.FlowApp._file_pieces(audio)
        self.assertEqual(len(pieces), 1)
        self.assertEqual(len(pieces[0]), len(audio))

    def test_long_file_is_cut_at_the_quiet_moment_and_covers_everything(self):
        rng = np.random.default_rng(1)
        audio = (rng.standard_normal(SR * 300) * 0.3).astype(np.float32)
        quiet = int(86.0 * SR)
        audio[quiet:quiet + SR // 2] = 0.0          # a pause 86 s in
        pieces = flow.FlowApp._file_pieces(audio)
        self.assertGreater(len(pieces), 2)
        self.assertEqual(sum(len(p) for p in pieces), len(audio))
        first = len(pieces[0]) / SR
        self.assertTrue(86.0 <= first <= 86.5, first)
        for p in pieces:
            self.assertLessEqual(len(p) / SR, 100.0 + 1e-6)


class TranscribePathTests(unittest.TestCase):
    def _app(self, calls):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = {**flow.DEFAULT_CONFIG, "learn_vocab": False}
        app._transcribe_lock = threading.Lock()
        app._work_q, app._processing_started = queue.Queue(), None
        test = self

        class _Tr:
            def transcribe(self, audio, prompt=None, hotwords=None):
                # The lock is held for exactly one piece at a time.
                test.assertTrue(app._transcribe_lock.locked())
                calls.append(len(audio))
                return f"part{len(calls)}"
        app.transcriber = _Tr()
        return app

    def _run(self, app, seconds, sleep=None, **kw):
        audio = np.ones(int(SR * seconds), dtype=np.float32) * 0.1
        with mock.patch.object(flow, "_load_audio_file", return_value=audio), \
                mock.patch.object(flow, "clean", side_effect=lambda t, c, **k: t), \
                mock.patch.object(flow.time, "sleep", side_effect=sleep):
            return app._transcribe_path("/x/a.m4a", **kw)

    def test_long_file_releases_the_lock_between_pieces(self):
        calls, seen = [], []
        app = self._app(calls)

        def progress(i, n):
            # Between pieces nothing holds the GPU lock: a dictation can run.
            seen.append((i, n, app._transcribe_lock.locked()))
        text, err = self._run(app, 400, progress=progress)
        self.assertIsNone(err)
        self.assertGreater(len(calls), 3)
        self.assertEqual(text, " ".join(f"part{i + 1}" for i in range(len(calls))))
        self.assertEqual([s[0] for s in seen], list(range(1, len(calls) + 1)))
        self.assertFalse(any(s[2] for s in seen))

    def test_a_dictation_goes_first_until_it_is_typed(self):
        calls, parts = [], []
        app = self._app(calls)
        app._work_q.put(("a clip",))

        def sleep(_seconds):
            parts.append(len(calls))
            if len(parts) == 3:
                app._processing_started = app._work_q.get() and 1.0
            elif len(parts) == 6:
                app._processing_started = None
        text, _err = self._run(app, 200, sleep=sleep)
        self.assertEqual(parts, [1] * 6 + [2])             # nothing between the two
        self.assertEqual(text, "part1 part2 part3")

    def test_cancel_stops_between_pieces(self):
        calls = []
        app = self._app(calls)
        cancel = threading.Event()

        def progress(i, n):
            if i == 2:
                cancel.set()
        text, err = self._run(app, 400, cancel=cancel, progress=progress)
        self.assertIsNone(text)
        self.assertEqual(err, "Cancelled.")
        self.assertEqual(len(calls), 1)

    def test_short_file_is_one_call_without_progress(self):
        calls, seen = [], []
        app = self._app(calls)
        text, err = self._run(app, 20, progress=lambda i, n: seen.append(i))
        self.assertEqual((text, err), ("part1", None))
        self.assertEqual(seen, [])


# ---------------------------------------------------------------------------
# AppKit controllers
# ---------------------------------------------------------------------------
@unittest.skipUnless(HAVE_COCOA, "needs AppKit")
class _CocoaCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        NSApplication.sharedApplication().setActivationPolicy_(2)  # no Dock icon

    def setUp(self):
        self.home = _TempHome().__enter__()
        self.addCleanup(self.home.__exit__, None, None, None)
        # Never open System Settings / Finder from a test.
        p = mock.patch.object(flow.subprocess, "Popen")
        self.popen = p.start()
        self.addCleanup(p.stop)


class _FakeApp:
    def __init__(self, **cfg):
        self.cfg = {**flow.DEFAULT_CONFIG, **cfg}
        self.hotkey_name = self.cfg["hotkey"]
        self.transcriber = None
        self._transcribe_lock = threading.Lock()
        self.preloads = 0
        self.hotkeys = []
        self._history_ctrl = None

    def request_repair_preload(self):
        self.preloads += 1

    def apply_hotkey(self, name):
        self.hotkeys.append(name)
        self.hotkey_name = name
        return True

    def _invalidate_popover(self):
        pass


def _parakeet(language="en", model="mlx-community/parakeet-tdt-0.6b-v2"):
    tr = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
    tr.language, tr.model_name = language, model
    return tr


def _whisper(language=None):
    tr = flow.LocalTranscriber.__new__(flow.LocalTranscriber)
    tr.language = language
    return tr


class SettingsTests(_CocoaCase):
    def setUp(self):
        super().setUp()
        # A confirmation still queued when its test ends must never open a real
        # (blocking) alert; the tests that need an answer patch this themselves.
        p = mock.patch.object(flow._settings_controller_class(),
                              "_confirm_modifier_hotkey", return_value=False)
        p.start()
        self.addCleanup(p.stop)
        # Every speech model counts as downloaded; nothing may really be fetched.
        for p in (mock.patch.object(flow, "_hf_cached_snapshot",
                                    return_value=Path("/cached")),
                  mock.patch.object(flow, "_download_speech_model",
                                    side_effect=AssertionError("no downloads"))):
            p.start()
            self.addCleanup(p.stop)

    def _ctrl(self, app=None):
        app = app or _FakeApp()
        with redirect_stdout(io.StringIO()):
            ctrl = flow._settings_controller_class().alloc().initWithApp_(app)
        self.addCleanup(ctrl._win.close)
        return ctrl, app

    @staticmethod
    def _choice(ctrl, title):
        """(shown value, line under the title) of a named setting's row."""
        for tag, row in ctrl._choice_rows.items():
            if str(row.title.stringValue()) == title:
                ctl = ctrl._doc.viewWithTag_(tag)
                shown = (ctl.titleOfSelectedItem()
                         if hasattr(ctl, "titleOfSelectedItem")
                         else ctl.labelForSegment_(ctl.selectedSegment()))
                return str(shown), str(row.sub.stringValue())
        raise AssertionError(f"no row {title!r}")

    @staticmethod
    def _banner(ctrl):
        """The restart banner's title, or None while there is no banner."""
        if ctrl._banner is None:
            return None
        return next(str(v.stringValue())
                    for v in ctrl._banner.contentView().subviews()
                    if hasattr(v, "stringValue") and str(v.stringValue()))

    # -- 1. config.json that can't be read ------------------------------------
    def test_failed_save_warns_once_and_reset_backs_up_and_writes(self):
        flow.CONFIG_PATH.write_text('{"mode": "hold",}')        # trailing comma
        ctrl, app = self._ctrl()
        cls = type(ctrl)
        with mock.patch.object(cls, "_config_not_saved") as warn, \
                redirect_stdout(io.StringIO()):
            ctrl._save("play_sounds", False)
        warn.assert_called_once_with()
        self.assertFalse(app.cfg["play_sounds"])              # live this session
        reason, can_reset = ctrl._config_problem()
        self.assertTrue(can_reset)
        self.assertIn("line 1", reason)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(ctrl._reset_config_file())
        backups = list(flow.CONFIG_DIR.glob("config.json.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), '{"mode": "hold",}')
        saved = json.loads(flow.CONFIG_PATH.read_text())
        self.assertIs(saved["play_sounds"], False)
        self.assertEqual(set(saved), set(flow.DEFAULT_CONFIG))
        # …and from now on changes are kept.
        with mock.patch.object(cls, "_config_not_saved") as warn:
            ctrl._save("show_hud", True)
        warn.assert_not_called()
        self.assertIs(json.loads(flow.CONFIG_PATH.read_text())["show_hud"], True)

    def test_unreadable_config_alert_is_shown_once(self):
        flow.CONFIG_PATH.write_text("{oops")
        ctrl, _app = self._ctrl()
        shown = []

        class _Alert:
            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

            def setMessageText_(self, t):
                shown.append(t)

            def setInformativeText_(self, t):
                pass

            def addButtonWithTitle_(self, t):
                pass

            def runModal(self):
                return 1002                                    # Not Now

        # NSAlert is bound in the factory's closure; swap it through the
        # function's closure cell for the duration of the test.
        fn = type(ctrl).__dict__["_config_not_saved"]
        fn = getattr(fn, "__wrapped__", None) or getattr(fn, "callable", fn)
        cell = dict(zip(fn.__code__.co_freevars, fn.__closure__))["NSAlert"]
        old = cell.cell_contents
        cell.cell_contents = _Alert
        try:
            with redirect_stdout(io.StringIO()):
                ctrl._save("play_sounds", False)
                ctrl._save("show_hud", True)
        finally:
            cell.cell_contents = old
        self.assertEqual(shown, ["Your settings file can’t be read, so changes won’t be kept"])

    # -- 2. hotkey capture ------------------------------------------------------
    CMD_L_DOWN = (1 << 20) | 0x08
    SHIFT_L_DOWN = (1 << 17) | 0x02
    ALT_R_DOWN = (1 << 19) | 0x40

    def test_cmd_w_while_listening_binds_nothing(self):
        ctrl, app = self._ctrl()
        ctrl._start_hotkey_capture()
        ctrl._hotkey_capture_step(12, 55, self.CMD_L_DOWN)     # ⌘ down
        ctrl._hotkey_capture_step(10, 13, self.CMD_L_DOWN)     # W
        _spin()
        self.assertEqual(app.hotkeys, [])
        self.assertIsNone(ctrl._hotkey_capture_monitor)
        self.assertEqual(str(ctrl._hotkey_row.sub.stringValue()),
                         ctrl.KEY_SHORTCUT)
        self.assertIn("Right Option", str(ctrl._hotkey_value_label.stringValue()))

    def test_two_modifiers_together_are_a_shortcut(self):
        ctrl, app = self._ctrl()
        ctrl._start_hotkey_capture()
        ctrl._hotkey_capture_step(12, 55, self.CMD_L_DOWN)
        ctrl._hotkey_capture_step(12, 56, self.CMD_L_DOWN | self.SHIFT_L_DOWN)
        _spin()
        self.assertEqual(app.hotkeys, [])

    def test_right_option_binds_on_release_without_asking(self):
        ctrl, app = self._ctrl()
        cls = type(ctrl)
        with mock.patch.object(cls, "_confirm_modifier_hotkey") as ask, \
                redirect_stdout(io.StringIO()):
            ctrl._start_hotkey_capture()
            ctrl._hotkey_capture_step(12, 61, self.ALT_R_DOWN)
            self.assertEqual(app.hotkeys, [])                   # not on press
            ctrl._hotkey_capture_step(12, 61, 0)
            _spin()
        ask.assert_not_called()
        self.assertEqual(app.hotkeys, ["alt_r"])

    def test_plain_command_needs_confirmation(self):
        ctrl, app = self._ctrl()
        cls = type(ctrl)
        for answer, expected in ((False, []), (True, ["cmd_l"])):
            with mock.patch.object(cls, "_confirm_modifier_hotkey",
                                   return_value=answer) as ask, \
                    redirect_stdout(io.StringIO()):
                ctrl._start_hotkey_capture()
                ctrl._hotkey_capture_step(12, 55, self.CMD_L_DOWN)
                ctrl._hotkey_capture_step(12, 55, 0)
                for _ in range(100):            # it asks on a later loop turn
                    if ask.called:
                        break
                    _spin(0.02)
            ask.assert_called_once_with("cmd_l")
            self.assertEqual(app.hotkeys, expected)

    def test_typing_key_still_refused_and_function_key_binds(self):
        ctrl, app = self._ctrl()
        with redirect_stdout(io.StringIO()):
            ctrl._start_hotkey_capture()
            ctrl._hotkey_capture_step(10, 0, 0)                 # "A"
            self.assertIsNotNone(ctrl._hotkey_capture_monitor)  # still listening
            self.assertEqual(str(ctrl._hotkey_row.sub.stringValue()),
                             ctrl.KEY_TYPING)
            ctrl._hotkey_capture_step(10, 105, 1 << 23)         # F13
        self.assertEqual(app.hotkeys, ["vk:105"])

    # -- 3. Grant asks macOS first ----------------------------------------------
    def test_grant_prompts_before_opening_the_pane(self):
        ctrl, _app = self._ctrl()
        ctrl.show_pane("Privacy")
        order = []
        with mock.patch.object(flow, "_prompt_permission",
                               side_effect=lambda k: order.append(("prompt", k))):
            self.popen.side_effect = lambda argv: order.append(("open", argv[-1]))
            for key in ("ax", "input"):
                btn = ctrl._perm_rows[key]["button"]
                ctrl.permClicked_(btn)
        self.assertEqual([o[0] for o in order], ["prompt", "open", "prompt", "open"])
        self.assertEqual([o[1] for o in order if o[0] == "prompt"], ["ax", "input"])

    # -- 9. The panes show what runs --------------------------------------------------
    def test_fallback_engine_and_a_language_from_the_file_are_shown(self):
        app = _FakeApp(transcribe_backend="parakeet", language="de")
        app.transcriber = _whisper("de")
        ctrl, app = self._ctrl(app)
        self.assertEqual(self._choice(ctrl, "Language")[0], "Deutsch")
        ctrl.show_pane("Advanced")
        engine, why = self._choice(ctrl, "Speech engine")
        self.assertEqual(engine, "Whisper")                     # Whisper runs
        self.assertIn("Parakeet couldn’t start", why)
        # German needs the multilingual model, whatever the file says.
        self.assertEqual(self._choice(ctrl, "Speech model")[0], "25 Languages")
        self.assertEqual(app.cfg["language"], "de")             # untouched
        self.assertEqual(app.cfg["transcribe_backend"], "parakeet")
        self.assertIsNone(self._banner(ctrl))

    # -- 10. the restart banner follows the value -----------------------------------
    def test_restart_banner_goes_when_value_is_back_to_running(self):
        app = _FakeApp(transcribe_backend="parakeet", language="en")
        app.transcriber = _parakeet("en")
        ctrl, app = self._ctrl(app)
        with redirect_stdout(io.StringIO()):
            ctrl.apply_backend("local")
            self.assertIn("Restart", self._banner(ctrl))
            ctrl.apply_backend("parakeet")
            self.assertIsNone(self._banner(ctrl))
            ctrl.apply_language("auto")                         # needs v3
            self.assertIn("Restart", self._banner(ctrl))
            ctrl.apply_pkmodel("v2")                            # back to v2 + en
            self.assertIsNone(self._banner(ctrl))
            self.assertEqual(app.cfg["language"], "en")

    def test_language_change_on_running_v3_needs_no_restart(self):
        app = _FakeApp(language="en",
                       parakeet_model="mlx-community/parakeet-tdt-0.6b-v3")
        app.transcriber = _parakeet("en", "mlx-community/parakeet-tdt-0.6b-v3")
        ctrl, app = self._ctrl(app)
        with redirect_stdout(io.StringIO()):
            ctrl.apply_language("es")
        self.assertIsNone(self._banner(ctrl))

    # -- 10. tag tables do not grow on rebuild ----------------------------------------
    def test_rebuilding_panes_does_not_grow_tables(self):
        ctrl, _app = self._ctrl(_FakeApp(app_profiles=[
            {"app": "Mail", "bundle_id": "com.apple.mail", "style": "email"}]))
        ctrl.show_pane("Writing")
        sizes = lambda: (len(ctrl._switch_meta), len(ctrl._choice_meta),  # noqa: E731
                         len(ctrl._profile_rows), len(ctrl._perm_rows),
                         len(ctrl._doc.subviews()))
        before = sizes()
        for _ in range(3):
            for name in ctrl.PANES:
                ctrl.show_pane(name)
            ctrl.show_pane("Writing")
        self.assertEqual(sizes(), before)

    # -- 10. cleanup model status -----------------------------------------------------
    def _wait_prep(self, ctrl):
        for _ in range(100):
            t = ctrl._cleanup_thread
            if t is None:
                return
            t.join(0.05)
            _spin(0.02)
        self.fail("cleanup model preparation did not finish")

    def test_cleanup_model_download_failure_is_shown_with_retry(self):
        ctrl, app = self._ctrl()
        ctrl.show_pane("Writing")

        def row():
            """What the pane says about the writing model, and its button."""
            text = button = None
            for card in ctrl._body.subviews():
                inner = hasattr(card, "contentView") and card.contentView()
                for v in (inner.subviews() if inner else ()):
                    s = str(v.stringValue()) if hasattr(v, "stringValue") else ""
                    if s.startswith(("Downloading", "Getting ready", "Couldn’t")):
                        text = s
                    if hasattr(v, "title") and str(v.title()) == "Try Again":
                        button = v
            return text, button
        self.assertEqual(row(), (None, None))
        fake_utils = types.SimpleNamespace(
            _download=mock.Mock(side_effect=OSError("network is down")))
        with mock.patch.object(flow, "needs_local_model", return_value=True), \
                mock.patch.object(flow, "_LOCAL_REPAIRER", None), \
                mock.patch.object(flow, "_hf_cached_snapshot", return_value=None), \
                mock.patch.dict(sys.modules, {"mlx_lm.utils": fake_utils}), \
                redirect_stdout(io.StringIO()):
            ctrl.apply_cleanup("light")
            self.assertIn("Downloading", row()[0])
            self._wait_prep(ctrl)
        text, retry = row()
        self.assertEqual(text, "Couldn’t download. Check your internet connection, "
                               "then try again.")
        self.assertIsNotNone(retry)
        self.assertEqual(app.preloads, 0)

        loaded = types.SimpleNamespace(repo_id="x")
        fake_utils = types.SimpleNamespace(_download=mock.Mock())
        with mock.patch.object(flow, "needs_local_model", return_value=True), \
                mock.patch.object(flow, "_LOCAL_REPAIRER", None), \
                mock.patch.object(flow, "_hf_cached_snapshot", return_value=None), \
                mock.patch.object(flow, "_get_local_repairer",
                                  return_value=loaded) as get, \
                mock.patch.dict(sys.modules, {"mlx_lm.utils": fake_utils}), \
                redirect_stdout(io.StringIO()):
            ctrl.retryCleanupModel_(retry)
            self._wait_prep(ctrl)
        get.assert_called_once()
        self.assertEqual(row(), (None, None))
        self.assertEqual(app.preloads, 1)


class OnboardingTests(_CocoaCase):
    def _ctrl(self, **cfg):
        app = _FakeApp(**cfg)
        ctrl = flow._onboarding_controller_class().alloc().initWithApp_(app)
        self.addCleanup(ctrl._win.close)
        return ctrl, app

    def test_done_copy_by_mode_and_accessibility(self):
        ctrl, _app = self._ctrl()
        ready, do, note = ctrl._done_copy("hold", "⌥ Right Option", True)
        self.assertTrue(do.startswith("Hold ⌥ Right Option"))
        self.assertEqual(note, "")
        head, do, note = ctrl._done_copy("toggle", "⌥ Right Option", True)
        self.assertEqual(head, ready)
        self.assertIn("tap it again", do)
        # Without Accessibility the text only reaches the clipboard: the step
        # must say so, and not under the headline that means "ready".
        for mode in ("hold", "toggle"):
            head, _do, note = ctrl._done_copy(mode, "⌥ Right Option", False)
            self.assertNotEqual(head, ready)
            self.assertIn(flow._typing_permission(), note)
            self.assertIn("⌘V", note)

    def test_last_step_is_reworded_when_shown(self):
        ctrl, app = self._ctrl(mode="hold")
        app.cfg["mode"] = "toggle"
        app.hotkey_name = "f13"
        with mock.patch("AVFoundation.AVCaptureDevice") as mic:
            mic.authorizationStatusForMediaType_.return_value = 3
            ctrl._step = 2
            ctrl._apply_step()
        self.addCleanup(ctrl._run_timer, None)
        para = str(ctrl._done_para.stringValue())
        self.assertTrue(para.startswith("Tap "), para)
        self.assertIn(flow._hotkey_display_name("f13"), para)


class HistoryTests(_CocoaCase):
    def _write(self, entries):
        flow.HISTORY_PATH.write_text(json.dumps(entries))

    def _ctrl(self):
        ctrl = flow._history_controller_class().alloc().initWithApp_(_FakeApp())
        self.addCleanup(ctrl._win.close)
        return ctrl

    def test_search_ignores_hidden_as_spoken_words(self):
        now = time.time()
        self._write([
            {"text": "Lunch at noon.", "ts": now - 60, "original": "zebra lunch"},
            {"text": "The zebra crossing.", "ts": now - 30},
        ])
        ctrl = self._ctrl()
        ctrl._reload(keep_place=False)
        ctrl._search.setStringValue_("zebra")
        ctrl._rebuild()
        self.assertEqual([text for _ts, text in ctrl._entry_keys()],
                         ["The zebra crossing."])

    def test_new_dictation_keeps_scroll_position(self):
        now = time.time() - 3600
        entries = [{"text": f"Dictation number {i}. " * (12 + 20 * (i % 3)),
                    "ts": now + i} for i in range(9)]
        self._write(entries)
        ctrl = self._ctrl()
        ctrl._reload(keep_place=False)
        key = ctrl._entry_keys()[2]
        ctrl._scroll_to((key, 5.0))
        entries.append({"text": "A brand new one. " * 12, "ts": now + 100})
        self._write(entries)
        ctrl._reload()
        self.assertEqual(ctrl._entry_keys()[0][1], entries[-1]["text"])
        top = ctrl._table.rectOfRow_(ctrl._row_of(key)).origin.y
        self.assertAlmostEqual(ctrl._top(), top + 5, delta=1.0)

    def test_reload_at_top_stays_at_top(self):
        now = time.time() - 3600
        entries = [{"text": f"Entry {i}. " * 12, "ts": now + i} for i in range(6)]
        self._write(entries)
        ctrl = self._ctrl()
        ctrl._reload(keep_place=False)
        entries.append({"text": "Newest.", "ts": now + 50})
        self._write(entries)
        ctrl._reload()
        self.assertEqual(ctrl._top(), 0.0)


class TranscribeWindowTests(_CocoaCase):
    def _ctrl(self, app):
        ctrl = flow._transcribe_controller_class().alloc().initWithApp_(app)
        self.addCleanup(ctrl._win.close)
        return ctrl

    def _wait(self, cond, what):
        for _ in range(200):
            if cond():
                return
            _spin(0.02)
        self.fail(what)

    def test_cancel_returns_to_the_drop_zone(self):
        started = threading.Event()

        class _App:
            def _transcribe_path(self, path, cancel=None, progress=None):
                started.set()
                progress(1, 3)
                cancel.wait(5)
                return None, "Cancelled."
        ctrl = self._ctrl(_App())
        ctrl._begin("/tmp/memo.m4a")
        self.assertEqual(ctrl._state, "loading")
        self.assertIn("Dictation keeps working",
                      str(ctrl._loading_sub.stringValue()))
        started.wait(2)
        ctrl.cancelTranscribe_(None)
        self._wait(lambda: not ctrl._busy, "transcription never stopped")
        self.assertEqual(ctrl._state, "empty")
        self.assertEqual(str(ctrl._empty_title.stringValue()),
                         ctrl._EMPTY_TITLE_DEFAULT)

    def test_closing_the_window_cancels(self):
        class _App:
            def _transcribe_path(self, path, cancel=None, progress=None):
                cancel.wait(5)
                return None, "Cancelled."
        ctrl = self._ctrl(_App())
        ctrl._begin("/tmp/memo.m4a")
        ctrl.windowWillClose_(None)
        self.assertTrue(ctrl._cancel.is_set())
        self._wait(lambda: not ctrl._busy, "close did not cancel")

    def test_transcript_refuses_file_drops(self):
        ctrl = self._ctrl(types.SimpleNamespace())
        pb = NSPasteboard.pasteboardWithUniqueName()     # never the general one
        self.addCleanup(pb.releaseGlobally)
        pb.declareTypes_owner_(["public.file-url"], None)
        pb.setString_forType_("file:///tmp/memo.m4a", "public.file-url")
        sender = types.SimpleNamespace(draggingPasteboard=lambda: pb)
        self.assertEqual(ctrl._tv.draggingEntered_(sender), 0)
        self.assertFalse(ctrl._tv.performDragOperation_(sender))
        self.assertNotIn("public.file-url",
                         [str(t) for t in ctrl._tv.acceptableDragTypes()])

    def test_drop_zone_accepts_file_promises(self):
        ctrl = self._ctrl(types.SimpleNamespace())
        from Cocoa import NSFilePromiseReceiver
        types_ = [str(t) for t in ctrl._drag_types()]
        for t in NSFilePromiseReceiver.readableDraggedTypes():
            self.assertIn(str(t), types_)

    def test_copied_feedback_on_the_button(self):
        ctrl = self._ctrl(types.SimpleNamespace())
        ctrl._flash_copied()                 # the feedback only; no clipboard
        self.assertEqual(str(ctrl._copy_btn.title()), "Copied")
        self._wait(lambda: str(ctrl._copy_btn.title()) == "Copy",
                   "Copy button never restored")
        self.assertEqual(str(ctrl._copy_btn.keyEquivalent()), "\r")

    def test_progress_bar_is_measured_once_the_parts_are_known(self):
        ctrl = self._ctrl(types.SimpleNamespace())
        ctrl._busy = True
        ctrl._set_loading("Transcribing…")
        self.assertTrue(ctrl._spinner.isIndeterminate())
        ctrl._show_progress(2, 5, ctrl._cancel)
        self._wait(lambda: not ctrl._spinner.isIndeterminate(),
                   "bar never became measured")
        self.assertEqual((ctrl._spinner.doubleValue(),
                          ctrl._spinner.maxValue()), (1.0, 5.0))
        self.assertIn("Part 2 of 5", str(ctrl._loading_sub.stringValue()))

    def test_long_error_reason_wraps_to_three_lines(self):
        ctrl = self._ctrl(types.SimpleNamespace())
        ctrl._win.setContentSize_((440, 360))
        with redirect_stdout(io.StringIO()):
            ctrl._flash_error("Couldn't read that audio file (" + "why " * 60 + ")")
        ctrl._win.contentView().layoutSubtreeIfNeeded()
        sub = ctrl._empty_sub
        self.assertEqual(sub.maximumNumberOfLines(), 3)
        self.assertGreater(sub.frame().size.height, 40)
        # nothing is pushed out of the smallest window
        col, zone = ctrl._empty_col.frame(), ctrl._empty.bounds()
        self.assertGreaterEqual(col.origin.y, 0)
        self.assertLessEqual(col.origin.y + col.size.height, zone.size.height)
        self.assertFalse(ctrl._empty_hint.isHidden())
        ctrl._reset_empty_copy()
        self.assertTrue(ctrl._empty_hint.isHidden())

    def test_an_unreadable_file_is_explained_in_plain_words(self):
        bad = self.home.dir / "memo.m4a"
        bad.write_bytes(b"not audio at all")
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = dict(flow.DEFAULT_CONFIG)
        log = io.StringIO()
        with redirect_stdout(log):
            text, err = app._transcribe_path(str(bad))
        self.assertIsNone(text)
        self.assertEqual(err, "The file may be damaged, or in a format früt "
                              "Flow can’t open.")
        self.assertIn("could not", log.getvalue())      # the detail is kept
        with redirect_stdout(io.StringIO()):
            _text, err = app._transcribe_path(str(self.home.dir / "gone.m4a"))
        self.assertIn("iCloud", err)

    def test_return_in_the_transcript_is_a_new_line_not_copy(self):
        from Cocoa import NSEvent
        ctrl = self._ctrl(types.SimpleNamespace())
        ctrl._tv.setString_("one two")
        ctrl._show_state("done")
        ctrl._win.makeFirstResponder_(ctrl._tv)
        ctrl._tv.setSelectedRange_((3, 0))
        event = NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(  # noqa: E501
            10, (0, 0), 0, 0, 0, None, "\r", "\r", False, 36)
        with mock.patch.object(flow, "_clip_set") as clip:
            self.assertTrue(ctrl._win.performKeyEquivalent_(event))
        clip.assert_not_called()
        self.assertEqual(str(ctrl._tv.string()), "one\n two")


if __name__ == "__main__":
    unittest.main()

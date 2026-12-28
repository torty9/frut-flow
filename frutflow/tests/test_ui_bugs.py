"""Things the new Mac windows did wrong (bug hunt of 2026-12-27). Same rules as the
other UI tests: every path is a temp dir, nothing is shown, no clipboard, no model."""

from __future__ import annotations

import io
import json
import sys
import threading
import time
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import flow  # noqa: E402
from test_audit_ui import _CocoaCase, _FakeApp, _spin  # noqa: E402
from test_ui_settings import _SettingsCase  # noqa: E402
from test_ui_teach import _TempLearningDir  # noqa: E402

try:
    from Cocoa import NSEvent, NSURL
    HAVE_COCOA = True
except Exception:  # noqa: BLE001
    HAVE_COCOA = False


def _wait(cond, what="nothing happened", seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return
        _spin(0.02)
    raise AssertionError(what)


class WritingModelDownloadTests(unittest.TestCase):
    """MODEL-1: the 0.9 GB writing model isn't on this Mac yet."""

    CFG = {**flow.DEFAULT_CONFIG, "cleanup": "local"}
    REPO = flow.DEFAULT_CONFIG["local_repair_model"]

    def setUp(self):
        for p in (mock.patch.object(flow, "_LOCAL_REPAIRER", None),
                  mock.patch.object(flow, "_hf_cached_snapshot", return_value=None),
                  mock.patch.object(flow, "load_corrections", return_value={}),
                  mock.patch.object(flow, "distinctive_terms", return_value=[])):
            p.start()
            self.addCleanup(p.stop)

    def _clean(self, **cfg):
        lock = threading.Lock()
        with redirect_stdout(io.StringIO()):
            text = flow.clean("um we should ship it on friday", {**self.CFG, **cfg},
                              gpu_lock=lock)
        self.assertFalse(lock.locked())
        return str(text)

    def test_a_dictation_does_not_wait_for_the_download(self):
        load = mock.Mock(side_effect=AssertionError("downloaded in a dictation"))
        with mock.patch.dict(sys.modules, {"mlx_lm": types.SimpleNamespace(
                load=load, generate=None)}), \
                mock.patch.object(flow, "_model_fetcher") as fetch:
            self.assertEqual(self._clean(), "We should ship it on friday")
            self.assertEqual(self._clean(style="email", cleanup="basic"),
                             "We should ship it on friday")
        self.assertEqual(fetch.mock_calls, [mock.call(self.REPO)] * 2)
        load.assert_not_called()

    def test_it_is_fetched_once_in_the_background_then_loaded(self):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.request_repair_preload = mock.Mock()
        go, fetched = threading.Event(), []

        def download(repo):
            go.wait(5)
            fetched.append(repo)
            flow._hf_cached_snapshot.return_value = Path("/cached")
        with mock.patch.object(flow, "_download_writing_model", download):
            for _ in range(3):                       # three dictations ask for it
                app._fetch_writing_model(self.REPO)
            app.request_repair_preload.assert_not_called()
            go.set()
            app._model_fetch.join(5)
        self.assertEqual(fetched, [self.REPO])
        app.request_repair_preload.assert_called_once_with()

    def test_offline_the_next_dictation_asks_again(self):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.request_repair_preload = mock.Mock()
        with mock.patch.object(flow, "_download_writing_model",
                               side_effect=OSError("offline")) as download, \
                redirect_stdout(io.StringIO()):
            for _ in range(2):
                app._fetch_writing_model(self.REPO)
                app._model_fetch.join(5)
        self.assertEqual(download.call_count, 2)
        app.request_repair_preload.assert_not_called()


class ReplaceTests(_TempLearningDir):
    """TEACH-1: “Saving replaces that” has to be true."""

    def test_the_same_word_in_other_capitals_is_replaced(self):
        flow.add_correction("versal", "Versailles", app="Mail", silent=True)
        flow.add_correction("Versal", "Vercel", silent=True)
        self.assertEqual(flow.load_corrections(), {"Versal": "Vercel"})
        self.assertEqual(list(flow.load_correction_examples()), ["Versal"])

    def test_what_was_taught_last_is_what_is_written(self):
        # Both spellings in the file already, the other one saved later.
        flow.CORRECTIONS_PATH.write_text(
            json.dumps({"Versal": "Versailles", "versal": "Vercell", "pria": "Priya"}))
        flow.add_correction("Versal", "Vercel", silent=True)
        self.assertEqual(flow.apply_corrections("Versal, then versal. Ask pria."),
                         "Vercel, then Vercel. Ask Priya.")


class DictionaryKeyTests(_SettingsCase):
    def test_holding_the_delete_key_deletes_one_word(self):              # WORDS-1
        for i in range(6):
            flow.add_correction(f"heard{i}", f"Right{i}", silent=True)
        c, _app = self.ctrl("Dictionary")
        c._select_word(0)
        for held in (False, True, True, True):
            c._word_table.keyDown_(
                NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(  # noqa: E501
                    10, (0, 0), 0, 0, c._win.windowNumber(), None, "\x7f", "\x7f",
                    held, 51))
        self.assertEqual(len(flow.load_corrections()), 5)


    def test_the_word_list_can_be_searched_by_voice(self):              # HISTORY-3
        for i in range(9):
            flow.add_correction(f"heard{i}", f"Right{i}", silent=True)
        c, _app = self.ctrl("Dictionary")
        c._word_search.setStringValue_(" Right3.")
        c.searchWords_(None)
        self.assertEqual([r["correct"] for r in c._words], ["Right3"])


class HotkeyCaptureTests(_SettingsCase):
    FN = 1 << 23

    def _press(self, *steps):
        c, app = self.ctrl()
        c._start_hotkey_capture()
        for step in steps:
            c._hotkey_capture_step(*step)
        return c, app

    def test_a_function_key_typed_with_fn_is_that_key(self):             # KEY-1
        c, app = self._press((12, 63, self.FN), (10, 96, self.FN))       # a MacBook's F5
        self.assertEqual(app.hotkey_name, "vk:96")
        self.assertEqual(self.saved()["hotkey"], "vk:96")
        self.assertIn("F5", str(c._hotkey_value_label.stringValue()))

    def test_fn_with_a_letter_is_still_a_shortcut_and_fn_alone_a_key(self):
        c, app = self._press((12, 63, self.FN), (10, 14, self.FN))       # Fn-E: emoji
        self.assertEqual(app.hotkey_name, "alt_r")
        self.assertEqual(str(c._hotkey_row.sub.stringValue()), c.KEY_SHORTCUT)
        _c, app = self._press((12, 63, self.FN), (12, 63, 0))
        self.assertEqual(app.hotkey_name, "vk:63")


class WritingModelRowTests(_SettingsCase):
    def test_a_failure_that_no_longer_matters_goes_away(self):           # WRITING-1
        c, app = self.ctrl("Writing", cleanup="local")
        failed = ("Couldn’t download. Check your internet connection, then try again.",
                  True)
        for change in (lambda: self.choose(c, "Clean up", "Basic"),
                       lambda: self.choose(c, "Writing style", "As Spoken"),
                       lambda: flow._set_default_style(app, "verbatim"),
                       lambda: c.retryCleanupModel_(None)):
            c._set_cleanup_state(failed)
            self.assertIn("Writing model", self.texts(c))
            app._settings_ctrl = c
            change()                         # (nothing needs the model in these tests)
            self.assertNotIn("Writing model", self.texts(c))

    def test_a_model_that_arrived_since_is_not_called_missing(self):
        c, _app = self.ctrl("Writing", cleanup="local")
        c._set_cleanup_state(("Couldn’t download.", True))
        here = types.SimpleNamespace(repo_id=flow.DEFAULT_CONFIG["local_repair_model"])
        with mock.patch.object(flow, "needs_local_model", return_value=True), \
                mock.patch.object(flow, "_LOCAL_REPAIRER", here):
            c._open_at("Writing")                               # Settings opened again
        self.assertNotIn("Writing model", self.texts(c))


class StaleFactsTests(_SettingsCase):                                    # SETTINGS-1
    def test_saved_dictations_are_counted_again_when_the_window_is_back(self):
        c, _app = self.ctrl("Privacy")
        self.assertFalse(self.control(c, "Saved dictations").isEnabled())
        flow.record_history("Said into another app.", app="Notes")
        c.windowDidBecomeKey_(None)
        self.assertIn("1 dictation", self.texts(c))
        self.assertTrue(self.control(c, "Saved dictations").isEnabled())
        body = c._body
        c.windowDidBecomeKey_(None)                             # nothing new: left alone
        self.assertIs(c._body, body)

    def test_open_at_login_follows_system_settings(self):
        cls = flow._settings_controller_class()
        with mock.patch.object(cls, "_agent_loaded", return_value=True) as loaded:
            c, _app = self.ctrl()
            self.assertIn("On", self.texts(c))
            loaded.return_value = False                         # switched off there
            c.windowDidBecomeKey_(None)
            self.assertIn("Off", self.texts(c))

    def test_the_restart_banner_goes_when_the_key_works_again(self):
        c, app = self.ctrl("Privacy")
        app._tap_ok = False
        with mock.patch.object(type(c), "_input_granted", return_value=True):
            c._tick()
            self.assertIsNotNone(c._banner)
            app._tap_ok = True                                  # the watchdog's retry
            c._tick()
        self.assertIsNone(c._banner)

    def test_a_settings_file_in_another_encoding_is_explained(self):     # CONFIG-1
        flow.CONFIG_PATH.write_bytes(b'{"initial_prompt": "fr\xfct"}')
        c, _app = self.ctrl()
        self.assertFalse(flow._settings_config_save("show_hud", True))
        reason, can_reset = c._config_problem()
        self.assertIn("UTF-8", reason)
        self.assertTrue(can_reset)


@unittest.skipUnless(HAVE_COCOA, "needs AppKit")
class TeachAgainTests(_TempLearningDir):
    def test_asked_for_again_it_keeps_what_is_typed(self):               # TEACH-2
        c = flow._teach_controller_class().alloc().initWithApp_(None)
        self.addCleanup(c._win.close)
        fronted = []
        c._bring_forward = lambda: fronted.append(1)
        c.show()
        c._heard.setStringValue_("pria")
        real, c._win = c._win, types.SimpleNamespace(isVisible=lambda: True)
        done = mock.Mock()
        c.show(on_done=done)                                    # still open
        self.assertEqual(str(c._heard.stringValue()), "pria")
        self.assertEqual((len(fronted), c._on_done), (2, done))
        c._win = real
        c.show(sentence="Ask pria.")                            # from History: a new start
        self.assertEqual(str(c._heard.stringValue()), "")


class HistoryWordsTests(_CocoaCase):
    def _ctrl(self):
        ctrl = flow._history_controller_class().alloc().initWithApp_(_FakeApp())
        self.addCleanup(ctrl._win.close)
        ctrl._reload(keep_place=False)
        return ctrl

    def test_a_dictated_search_finds_something(self):                    # HISTORY-3
        flow.record_history("We should have lunch near the station.", app="Notes")
        ctrl = self._ctrl()
        for typed in (" Lunch.", "lunch", "Lunch near?"):
            ctrl._search.setStringValue_(typed)
            ctrl._rebuild()
            self.assertEqual(len(ctrl._entry_keys()), 1, typed)
        ctrl._search.setStringValue_(".")                       # only that: as typed
        ctrl._rebuild()
        self.assertEqual(len(ctrl._entry_keys()), 1)


class HistoryCheckmarkTests(_CocoaCase):
    def test_closing_soon_after_copy_leaves_no_checkmark(self):          # HISTORY-1
        flow.record_history("Copy me.", app="Notes")
        ctrl = flow._history_controller_class().alloc().initWithApp_(_FakeApp())
        self.addCleanup(ctrl._win.close)
        ctrl._reload(keep_place=False)
        cell = ctrl._table.viewAtColumn_row_makeIfNecessary_(0, 1, True)
        with mock.patch.object(flow, "_clip_set"):
            ctrl._copy(ctrl._entry_keys()[0])
        self.assertTrue(cell._copied)
        ctrl.windowWillClose_(None)
        ctrl._reload()                                          # opened again
        self.assertFalse(cell._copied)
        self.assertTrue(cell._copy.isHidden())


class TranscribeTests(_CocoaCase):
    def _ctrl(self, app):
        ctrl = flow._transcribe_controller_class().alloc().initWithApp_(app)
        self.addCleanup(ctrl._win.close)
        return ctrl

    class _Receiver:
        """The app a recording is dragged from, before it hands the file over."""

        def receivePromisedFilesAtDestination_options_operationQueue_reader_(
                self, url, _options, _queue, reader):
            self.folder, self.reader = Path(str(url.path())), reader

        def deliver(self, name):
            (self.folder / name).write_bytes(b"x")
            self.reader(NSURL.fileURLWithPath_(str(self.folder / name)), None)

    def test_cancel_does_not_wait_for_a_recording_to_arrive(self):       # FILE-2
        ctrl = self._ctrl(types.SimpleNamespace(
            _transcribe_path=lambda path, **_k: (f"Heard {Path(path).name}.", None)))
        slow = self._Receiver()
        self.assertTrue(ctrl._receive_promise(slow))
        ctrl.cancelTranscribe_(None)
        self.assertEqual((ctrl._state, ctrl._busy), ("empty", False))
        ctrl._begin("/tmp/other.wav")                           # usable at once
        _wait(lambda: ctrl._state == "done")
        slow.deliver("late.m4a")
        _wait(lambda: not slow.folder.exists())                 # dropped quietly
        self.assertEqual(ctrl._state, "done")
        self.assertEqual(str(ctrl._tv.string()), "Heard other.wav.")
        ctrl.resetToEmpty_(None)
        good = self._Receiver()                                 # and the normal way
        ctrl._receive_promise(good)
        good.deliver("memo.m4a")
        _wait(lambda: ctrl._state == "done")
        self.assertEqual(str(ctrl._tv.string()), "Heard memo.m4a.")

    def test_reopened_while_it_stops_it_says_so(self):
        go = threading.Event()
        self.addCleanup(go.set)
        ctrl = self._ctrl(types.SimpleNamespace(
            _transcribe_path=lambda _p, **_k: (go.wait(5), (None, "Cancelled."))[1]))
        ctrl._begin("/tmp/long.wav")
        ctrl.windowWillClose_(None)
        self.assertEqual(str(ctrl._loading_title.stringValue()), "Cancelling…")
        self.assertFalse(ctrl._cancel_btn.isEnabled())
        go.set()
        _wait(lambda: not ctrl._busy)

    def test_voice_memos_newer_format_is_taken(self):                    # FILE-1
        from Cocoa import NSPasteboard
        ctrl = self._ctrl(types.SimpleNamespace())
        pb = NSPasteboard.pasteboardWithUniqueName()            # never the general one
        self.addCleanup(pb.releaseGlobally)
        pb.clearContents()
        memo = self.home.dir / "New Recording 12.qta"
        memo.write_bytes(b"x")
        pb.writeObjects_([NSURL.fileURLWithPath_(str(memo))])
        drag = types.SimpleNamespace(draggingPasteboard=lambda: pb)
        self.assertTrue(ctrl._can_accept_drop(drag))


if __name__ == "__main__":
    unittest.main()

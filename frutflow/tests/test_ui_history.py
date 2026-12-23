"""The History window: its commands, keyboard, search, undo and empty states, and
the data helpers behind Delete. Same rules as test_audit_ui.py: every path is a
temp dir, no window is ever shown, nothing touches the real clipboard."""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import flow  # noqa: E402
from test_audit_ui import _CocoaCase, _FakeApp, _spin, _TempHome  # noqa: E402

NOW = time.time()


def _entry(text, ago=60.0, **more):
    return {"text": text, "ts": NOW - ago, "app": "Mail", "delivered": True,
            "words": len(text.split()), **more}


def _write(*entries):
    flow.HISTORY_PATH.write_text(json.dumps(list(entries)))


def _disk():
    return [e["text"] for e in json.loads(flow.HISTORY_PATH.read_text())]


class HistoryDataTests(unittest.TestCase):
    def setUp(self):
        home = _TempHome().__enter__()
        self.addCleanup(home.__exit__, None, None, None)

    def test_delete_finds_the_entry_after_another_dictation_landed(self):
        _write(_entry("one", 30), _entry("two", 20), _entry("two", 10))
        flow.record_history("three")
        gone = flow.delete_history_entry(NOW - 20, "two")
        self.assertEqual(gone["ts"], NOW - 20)
        self.assertEqual(_disk(), ["one", "two", "three"])
        self.assertIsNone(flow.delete_history_entry(NOW - 20, "two"))

    def test_restore_goes_back_in_its_place_with_everything_it_had(self):
        middle = _entry("two", 20, original="uh two")
        _write(_entry("one", 30), middle, _entry("three", 10))
        gone = flow.delete_history_entry(middle["ts"], "two")
        flow.record_history("four")
        self.assertTrue(flow.restore_history_entry(gone))
        self.assertEqual(_disk(), ["one", "two", "three", "four"])
        self.assertEqual(flow.load_history()[2]["original"], "uh two")
        self.assertTrue(flow.restore_history_entry(gone))        # not twice
        self.assertEqual(len(_disk()), 4)

    def test_restore_respects_the_cap(self):
        _write(*(_entry(str(i), 100 - i) for i in range(flow.HISTORY_CAP)))
        gone = flow.delete_history_entry(NOW - 100, "0")
        flow.record_history("newer")
        self.assertFalse(flow.restore_history_entry(gone))
        self.assertEqual(len(_disk()), flow.HISTORY_CAP)
        self.assertEqual(_disk()[-1], "newer")

    def test_a_failed_write_deletes_nothing(self):
        _write(_entry("one", 30))
        with mock.patch.object(flow, "_atomic_write_json", side_effect=OSError):
            self.assertIsNone(flow.delete_history_entry(NOW - 30, "one"))
        self.assertEqual(_disk(), ["one"])


class HistoryWindowTests(_CocoaCase):
    def setUp(self):
        super().setUp()
        from Cocoa import NSWindow
        self.addCleanup(NSWindow.removeFrameUsingName_, "frut.history")
        self.clip = []
        p = mock.patch.object(flow, "_clip_set", self.clip.append)
        p.start()
        self.addCleanup(p.stop)

    def _ctrl(self, *entries, **cfg):
        _write(*entries)
        self.app = _FakeApp(**cfg)
        self.app._show_teach_window = mock.Mock()
        self.app._show_settings_window = mock.Mock()
        self.app._settings_ctrl = mock.Mock()
        ctrl = flow._history_controller_class().alloc().initWithApp_(self.app)
        self.addCleanup(ctrl._win.close)
        ctrl._reload(keep_place=False)
        return ctrl

    def _texts(self, ctrl):
        return [text for _ts, text in ctrl._entry_keys()]

    @staticmethod
    def _select(ctrl, i):
        ctrl._select(ctrl._entry_keys()[i])

    @staticmethod
    def _enabled(ctrl, action):
        from Cocoa import NSMenuItem
        return ctrl.validateMenuItem_(
            NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("", action, ""))

    @staticmethod
    def _type(ctrl, text):
        ctrl._search.setStringValue_(text)
        ctrl._rebuild()

    def test_sections_by_calendar_day(self):
        noon = time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))
        ctrl = self._ctrl(*({"text": f"{d}", "ts": noon - d * 86400}
                            for d in (9, 2, 1, 0)))
        self.assertEqual([p if kind == "group" else p["text"]
                          for _k, kind, p in ctrl._rows],
                         ["Today", "0", "Yesterday", "1", "Earlier", "2", "9"])

    def test_copy_and_copy_as_spoken(self):
        ctrl = self._ctrl(_entry("Plain.", 90),
                          _entry("Hello Jordan.", 30, original="um hello jordan"))
        self.assertFalse(self._enabled(ctrl, "copy:"))           # nothing selected
        self._select(ctrl, 0)
        self.assertTrue(self._enabled(ctrl, "copy:"))
        self.assertTrue(self._enabled(ctrl, "copyAsSpoken:"))
        self.assertTrue(ctrl.handle_key("\r"))
        ctrl.copyAsSpoken_(None)
        self.assertEqual(self.clip, ["Hello Jordan.", "um hello jordan"])
        self.assertEqual(ctrl._copied, ctrl._entry_keys()[0])    # the checkmark
        self._select(ctrl, 1)
        self.assertFalse(self._enabled(ctrl, "copyAsSpoken:"))

    def test_context_menu_acts_on_its_own_row(self):
        from Cocoa import NSMenu
        ctrl = self._ctrl(_entry("older", 90, original="uh older"), _entry("newer"))
        self._select(ctrl, 0)
        menus = []
        for key in ctrl._entry_keys():
            menus.append(NSMenu.alloc().init())
            ctrl._fill_menu(menus[-1], key)
        titles = [[str(i.title()) for i in m.itemArray()] for m in menus]
        self.assertEqual(titles[0], ["Copy", "Teach a Word…", "", "Delete"])
        self.assertEqual(titles[1], ["Copy", "Copy as Spoken", "Teach a Word…", "",
                                     "Delete"])
        menus[1].performActionForItemAtIndex_(1)
        self.assertEqual(self.clip, ["uh older"])
        menus[1].performActionForItemAtIndex_(2)
        self.app._show_teach_window.assert_called_once_with(
            sentence="older", app="Mail")
        menus[1].performActionForItemAtIndex_(4)
        self.assertEqual(_disk(), ["newer"])
        self.assertEqual(ctrl._selected_key()[1], "newer")

    def test_delete_undo_redo_with_a_dictation_in_between(self):
        ctrl = self._ctrl(_entry("one", 30), _entry("two", 20), _entry("three", 10))
        undo = ctrl._win.undoManager()
        self._select(ctrl, 1)
        flow.record_history("four", app="Notes")         # not on screen yet
        self.assertTrue(ctrl.handle_key("\x7f"))
        self.assertEqual(_disk(), ["one", "three", "four"])
        self.assertEqual(ctrl._selected_key()[1], "one")         # on to the next
        _spin()
        self.assertEqual(undo.undoActionName(), "Delete Dictation")
        undo.undo()
        self.assertEqual(_disk(), ["one", "two", "three", "four"])
        self.assertEqual(self._texts(ctrl), ["four", "three", "two", "one"])
        self.assertEqual(ctrl._selected_key()[1], "two")
        _spin()
        undo.redo()
        self.assertEqual(_disk(), ["one", "three", "four"])

    def test_holding_the_delete_key_deletes_one(self):
        ctrl = self._ctrl(_entry("one", 30), _entry("two", 20), _entry("three", 10))
        self._select(ctrl, 0)
        ctrl.handle_key("\x7f")
        self.assertTrue(ctrl.handle_key("\x7f", held=True))
        self.assertEqual(_disk(), ["one", "two"])

    def test_clearing_history_ends_undo(self):
        ctrl = self._ctrl(_entry("private words"), _entry("more", 30))
        self._select(ctrl, 0)
        ctrl.delete_(None)
        _spin()
        flow.clear_history()
        gone = {"text": "private words", "ts": NOW - 60}
        ctrl.putBack_(gone)                      # even before the window noticed
        self.assertEqual(_disk(), [])
        self.assertFalse(ctrl._win.undoManager().canUndo())

    def test_live_refresh_keeps_selection_search_and_selected_words(self):
        ctrl = self._ctrl(_entry("alpha note", 30), _entry("beta", 20),
                          _entry("gamma note", 10))
        self._select(ctrl, 2)
        flow.record_history("delta note")
        ctrl._reload()
        self.assertEqual(ctrl._selected_key()[1], "alpha note")
        self._type(ctrl, "NOTE")
        flow.record_history("epsilon note")
        flow.record_history("zeta")
        ctrl._reload()
        self.assertEqual(self._texts(ctrl),
                         ["epsilon note", "delta note", "gamma note", "alpha note"])
        self.assertEqual(ctrl._selected_key()[1], "alpha note")
        ctrl._mark_text((ctrl._entry_keys()[3], (2, 3)))
        flow.record_history("eta note")
        ctrl._reload()
        key, chars = ctrl._marked_text()
        self.assertEqual((key[1], tuple(chars)), ("alpha note", (2, 3)))
        # Selected words are copied without this window's font and colour.
        self.assertEqual(list(ctrl._editor.writablePasteboardTypes()),
                         ["NSStringPboardType"])

    def test_search_keys(self):
        ctrl = self._ctrl(_entry("apple", 30), _entry("pear", 20))
        self._type(ctrl, "apple")
        self.assertTrue(ctrl.control_textView_doCommandBySelector_(
            ctrl._search, None, "insertNewline:"))
        self.assertEqual(ctrl._selected_key()[1], "apple")       # ready for Return
        self.assertTrue(ctrl.handle_key("\x1b"))                 # Esc, in the list
        self.assertEqual(str(ctrl._search.stringValue()), "")
        self.assertEqual(self._texts(ctrl), ["pear", "apple"])
        self.assertFalse(ctrl.handle_key("\x1b"))
        ctrl._search.setStringValue_("pear")
        ctrl.controlTextDidChange_(None)
        self.assertEqual(len(ctrl._entry_keys()), 2)             # not on each key
        _spin(0.3)
        self.assertEqual(self._texts(ctrl), ["pear"])

    def test_empty_states_say_what_to_do(self):
        ctrl = self._ctrl()
        said = lambda: (str(ctrl._empty_title.stringValue()),        # noqa: E731
                        str(ctrl._empty_body.stringValue()))
        key = flow._hotkey_display_name(self.app.hotkey_name)
        self.assertEqual(said()[0], "No Dictations Yet")
        self.assertIn(f"Hold {key} and speak.", said()[1])
        self.app.cfg["mode"] = "toggle"
        ctrl._reload()
        self.assertIn(f"Tap {key}", said()[1])
        self.app.cfg["history_enabled"] = False
        ctrl._reload()
        self.assertEqual(said()[0], "History Is Off")
        ctrl._empty_button.performClick_(None)
        self.app._show_settings_window.assert_called_with("Privacy")
        _write(_entry("kept from before"))
        ctrl._reload()
        self.assertEqual(ctrl._rows[0][1], "notice")             # above what is left
        self.assertTrue(ctrl._empty.isHidden())
        self._type(ctrl, "zeppelin")
        self.assertEqual(said()[0], "No Results for “zeppelin”")
        ctrl._empty_button.performClick_(None)                   # Clear Search
        self.assertEqual(self._texts(ctrl), ["kept from before"])

    def test_empty_list_after_lifetime_use_does_not_say_yet(self):
        flow.STATS_PATH.write_text(json.dumps(
            {"dictations": 1284, "words": 9000, "saved_seconds": 44640.0}))
        ctrl = self._ctrl()
        ctrl._update_subtitle()
        self.assertEqual(str(ctrl._empty_title.stringValue()),
                         "No Saved Dictations")
        self.assertEqual(str(ctrl._win.subtitle()),
                         "12.4 hours saved in 1,284 dictations")

    def test_a_frame_from_a_missing_display_comes_back(self):
        from Cocoa import NSIntersectionRect, NSScreen
        if not NSScreen.screens():
            self.skipTest("no display")
        ctrl = self._ctrl(_entry("one"))
        ctrl._win.setFrameOrigin_((-30000.0, 4000.0))
        ctrl._keep_on_screen()
        f = ctrl._win.frame()
        self.assertTrue(any(
            NSIntersectionRect(f, s.visibleFrame()).size.width >= 120
            for s in NSScreen.screens()))
        ctrl._keep_on_screen()                                   # and stays put
        self.assertEqual(ctrl._win.frame(), f)

    def test_app_icons_come_from_the_app_name(self):
        self.assertIsNotNone(flow._app_icon_named("Finder"))
        self.assertIsNone(flow._app_icon_named("No Such App 9000"))
        self.assertIsNone(flow._app_icon_named(None))

    def test_main_menu_reaches_the_window(self):
        """Copy, Teach a Word… and the rest go to whoever has the focus, so the
        History window can answer for its selected dictation."""
        from Cocoa import NSObject
        bar = flow._build_main_menu(NSObject.alloc().init())
        items = {str(i.action()): i for m in bar.itemArray()
                 for i in m.submenu().itemArray() if i.action()}
        ctrl = self._ctrl(_entry("one"))
        for action in ("copy:", "copyAsSpoken:", "delete:", "teachWord:",
                       "findInWindow:"):
            self.assertIsNone(items[action].target(), action)
            self.assertTrue(ctrl.respondsToSelector_(action), action)


if __name__ == "__main__":
    unittest.main()

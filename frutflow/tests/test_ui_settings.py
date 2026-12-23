"""The Settings window: five panes on a native sidebar, one line that explains the
current choice, the restart banner, per-app styles and the word list.

Real controllers, built off screen against a temp home. Nothing is ordered in,
no alert runs, no app or System Settings is opened and the clipboard is not used.
"""

from __future__ import annotations

import io
import json
import plistlib
import sys
import tempfile
import threading
import types
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    from Cocoa import (NSApplication, NSBox, NSButton, NSControl, NSDate, NSEvent,
                       NSMenu, NSMenuItem, NSOperationQueue, NSPopUpButton,
                       NSRunLoop, NSSwitch, NSTextField)
    HAVE_COCOA = True
except Exception:  # noqa: BLE001
    HAVE_COCOA = False

V2 = "mlx-community/parakeet-tdt-0.6b-v2"
V3 = "mlx-community/parakeet-tdt-0.6b-v3"


class _TempHome:
    """Point every path flow.py persists to at a temp dir."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self._stack = ExitStack()

    def __enter__(self):
        self._stack.enter_context(mock.patch.object(flow, "CONFIG_DIR", self.dir))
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


class CorrectionDeleteTests(unittest.TestCase):
    def setUp(self):
        self.home = _TempHome().__enter__()
        self.addCleanup(self.home.__exit__, None, None, None)

    def test_delete_returns_what_restore_puts_back_unchanged(self):
        flow.add_correction("pria", "Priya", context="ask Priya", app="Slack",
                            silent=True)
        flow.add_correction("jason", "JSON", silent=True)
        words, examples = flow.load_corrections(), flow.load_correction_examples()
        gone = flow.delete_correction("pria")
        self.assertEqual(flow.load_corrections(), {"jason": "JSON"})
        self.assertNotIn("pria", flow.load_correction_examples())
        flow.restore_correction(gone)
        self.assertEqual(flow.load_corrections(), words)
        self.assertEqual(flow.load_correction_examples(), examples)

    def test_deleting_an_unknown_word_changes_nothing(self):
        flow.add_correction("jason", "JSON", silent=True)
        self.assertIsNone(flow.delete_correction("pria"))
        self.assertEqual(flow.load_corrections(), {"jason": "JSON"})

    def test_restore_does_not_replace_a_newer_correction(self):
        flow.add_correction("pria", "Priya", silent=True)
        gone = flow.delete_correction("pria")
        flow.add_correction("Pria", "Pria Shah", silent=True)
        flow.restore_correction(gone)
        self.assertEqual(flow.load_corrections(), {"Pria": "Pria Shah"})

    def test_a_damaged_file_is_never_overwritten(self):
        flow.CORRECTIONS_PATH.write_text("{oops")
        with self.assertRaises(flow.PersonalizationFileError):
            flow.delete_correction("pria")
        self.assertEqual(flow.CORRECTIONS_PATH.read_text(), "{oops")


class _FakeApp:
    def __init__(self, **cfg):
        self.cfg = {**flow.DEFAULT_CONFIG, **cfg}
        self.hotkey_name = self.cfg["hotkey"]
        self.transcriber = None
        self._transcribe_lock = threading.Lock()
        self._tap_ok = True
        self._history_ctrl = None
        self._MAX_RECORD_SECONDS, self._warn_before = 120.0, 60.0
        self.taught = []
        self.asked = []
        self._menu_target = types.SimpleNamespace(
            restart_=lambda _s: self.asked.append("restart"),
            openLog_=lambda _s: self.asked.append("log"))

    def _show_teach_window(self, **kw):
        self.taught.append(kw)

    def _show_onboarding_window(self):
        self.asked.append("setup")

    def request_repair_preload(self):
        pass

    def apply_hotkey(self, name):
        self.hotkey_name = name
        return True

    def _invalidate_popover(self):
        pass


def _parakeet(language="en", model=V2):
    tr = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
    tr.language, tr.model_name = language, model
    return tr


def _walk(view):
    yield view
    for sub in view.subviews():
        yield from _walk(sub)


@unittest.skipUnless(HAVE_COCOA, "needs AppKit")
class _SettingsCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        NSApplication.sharedApplication().setActivationPolicy_(2)  # no Dock icon

    def setUp(self):
        self.home = _TempHome().__enter__()
        self.addCleanup(self.home.__exit__, None, None, None)
        for p in (mock.patch.object(flow.subprocess, "Popen"),
                  # No model is ever fetched or loaded here.
                  mock.patch.object(flow, "needs_local_model", return_value=False),
                  mock.patch.object(flow, "_hf_cached_snapshot",
                                    return_value=Path("/cached"))):
            p.start()
            self.addCleanup(p.stop)
        out = redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)

    def ctrl(self, pane=None, app=None, **cfg):
        app = app or _FakeApp(**cfg)
        c = flow._settings_controller_class().alloc().initWithApp_(app)
        self.addCleanup(c._win.close)
        self.addCleanup(c._stop_perm_timer)
        if pane:
            c.show_pane(pane)
        return c, app

    @staticmethod
    def control(c, title):
        """The control of the row called `title` (its identifier starts with it)."""
        return next(v for v in _walk(c._doc) if isinstance(v, NSControl)
                    and str(v.identifier() or "").startswith(title + "."))

    @staticmethod
    def texts(c):
        return [str(v.stringValue()) for v in _walk(c._doc)
                if isinstance(v, NSTextField) and not v.isHiddenOrHasHiddenAncestor()]

    def line(self, c, control):
        return str(c._choice_rows[int(control.tag())].sub.stringValue())

    def choose(self, c, title, shown):
        """Pick `shown` in a pop-up the way a click does."""
        pop = self.control(c, title)
        pop.selectItemWithTitle_(shown)
        c.choiceChanged_(pop)
        return pop

    def saved(self):
        return json.loads(flow.CONFIG_PATH.read_text())


class PaneTests(_SettingsCase):
    def test_title_follows_the_sidebar_and_the_pane_is_remembered(self):
        c, _app = self.ctrl()
        self.assertEqual(c.PANES, ("General", "Writing", "Dictionary", "Privacy",
                                   "Advanced"))
        for i, name in enumerate(c.PANES):
            c.show_pane(name)
            self.assertEqual(str(c._win.title()), name)
            self.assertEqual(int(c._side.selectedRow()), i)
        c.show_pane("Help")                                     # no such pane
        self.assertEqual(str(c._win.title()), "Advanced")
        c._open_at(None)                                        # shown again
        self.assertEqual(str(c._win.title()), "Advanced")
        c._open_at("Privacy")
        self.assertEqual(str(c._win.title()), "Privacy")

    def test_arrow_keys_move_through_the_sidebar(self):
        c, _app = self.ctrl()
        down = NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
            10, (0, 0), 1 << 21, 0, c._win.windowNumber(), None, "\uf701", "\uf701",
            False, 125)
        c._side.keyDown_(down)
        self.assertEqual(str(c._win.title()), "Writing")

    def test_everything_has_a_name_and_every_info_button_has_a_text(self):
        flow.add_correction("pria", "Priya", silent=True)
        c, _app = self.ctrl(app_profiles=[
            {"app": "Mail", "bundle_id": "com.apple.mail", "style": "email"}])
        infos = 0
        for name in c.PANES:
            c.show_pane(name)
            for v in _walk(c._doc):
                if isinstance(v, NSTextField) and not v.isEditable():
                    continue
                if isinstance(v, (NSButton, NSPopUpButton, NSSwitch)):
                    self.assertTrue(str(v.accessibilityLabel() or ""), (name, v))
                key = str(v.identifier() or "")
                if key.startswith("info."):
                    infos += 1
                    self.assertGreater(
                        c._info_view(key[5:]).frame().size.height, 40, key)
        self.assertGreater(infos, 12)

    def test_no_text_is_cut_off(self):
        """Every explanation is shown whole, also at its longest."""
        c, app = self.ctrl(app_profiles=[
            {"app": "Mail", "bundle_id": "com.apple.mail", "history_enabled": False}])
        app.transcriber = _parakeet()
        c._running = c._running_engine()
        c.apply_language("es")
        c._cleanup_state = ("Couldn't download the writing model: " + "x y " * 22, True)

        def check(where):
            for v in _walk(c._doc):
                if not isinstance(v, NSTextField) or v.isEditable():
                    continue
                f = v.frame().size
                if v.cell().wraps():
                    need = v.cell().cellSizeForBounds_(((0, 0), (f.width, 1e5))).height
                    self.assertLessEqual(need, f.height + 0.5,
                                         (where, str(v.stringValue())))
        for name in c.PANES:
            c.show_pane(name)
            check(name)
            for tag, (choices, _key, _fn) in c._choice_meta.items():
                for ch in choices:
                    c._set_sub(c._choice_rows[tag], ch[2])
                    check((name, ch[1]))
                    row = c._choice_rows[tag]
                    if ch[2]:                                    # one line each
                        self.assertLess(row.sub.frame().size.height, 20, ch)

    def test_switch_handler_takes_a_switch_without_a_config_key(self):
        # How "Open at login" becomes a switch in the downloadable app.
        c, app = self.ctrl()
        got = []
        sw = c._switch(None, False, apply_name="apply_normalize")
        with mock.patch.object(type(c), "apply_normalize",
                               lambda _self, on: got.append(on)):
            sw.setState_(1)
            c.switchToggled_(sw)
        self.assertEqual(got, [True])
        self.assertFalse(flow.CONFIG_PATH.exists())

    def test_focus_and_scroll_survive_a_rebuild(self):
        c, _app = self.ctrl("Advanced")
        c._win.makeFirstResponder_(self.control(c, "Speech engine"))
        c._scroll_to(40.0)
        y = c._scroll.contentView().bounds().origin.y
        c._refresh()
        self.assertEqual(c._scroll.contentView().bounds().origin.y, y)
        self.assertEqual(str(c._win.firstResponder().identifier()),
                         "Speech engine.")


class ChoiceTests(_SettingsCase):
    def test_the_line_explains_the_current_choice_and_follows_it(self):
        c, app = self.ctrl("Writing", cleanup="basic")
        pop = self.control(c, "Clean up")
        self.assertIn("um", self.line(c, pop))
        for shown, words, cleanup, strength in (
                ("Light", "keeps your wording", "local", "light"),
                ("Full", "may reword", "local", "full"),
                ("Off", "exactly as it was heard", "none", "full")):
            self.choose(c, "Clean up", shown)
            self.assertIn(words, self.line(c, pop))
            self.assertEqual((app.cfg["cleanup"], app.cfg["local_repair_strength"]),
                             (cleanup, strength))
        pop = self.choose(c, "Writing style", "Email")
        self.assertIn("greeting", self.line(c, pop))
        self.assertEqual(self.saved()["style"], "email")

    def test_model_news_waits_while_a_menu_is_open(self):
        c, _app = self.ctrl("Writing")
        pop = self.control(c, "Clean up")
        NSOperationQueue.mainQueue().addOperationWithBlock_(
            lambda: c._set_cleanup_state(("Couldn't load the writing model: x", True)))
        loop = NSRunLoop.currentRunLoop()

        def spin(mode, until):
            for _ in range(100):
                loop.runMode_beforeDate_(
                    mode, NSDate.dateWithTimeIntervalSinceNow_(0.02))
                if until():
                    return
        spin("NSEventTrackingRunLoopMode", lambda: c._cleanup_state)
        self.assertIsNotNone(c._cleanup_state)
        self.assertIs(self.control(c, "Clean up"), pop)         # still in place
        spin("NSDefaultRunLoopMode",
             lambda: self.control(c, "Clean up") is not pop)
        self.assertIn("Couldn't load the writing model: x", self.texts(c))

    def test_language_brings_its_speech_model_and_undoing_it_clears_the_banner(self):
        app = _FakeApp(language="en", parakeet_model=V2)
        app.transcriber = _parakeet()
        c, app = self.ctrl(app=app)
        self.choose(c, "Language", "Español")
        self.assertEqual((app.cfg["language"], app.cfg["parakeet_model"]), ("es", V3))
        self.assertIsNotNone(c._banner)
        self.choose(c, "Language", "English")
        self.assertEqual((app.cfg["language"], app.cfg["parakeet_model"]), ("en", V2))
        self.assertIsNone(c._banner)

    def test_going_back_to_a_running_v3_with_english_needs_no_restart(self):
        app = _FakeApp(language="en", parakeet_model=V3)        # chosen in Advanced
        app.transcriber = _parakeet("en", V3)
        c, app = self.ctrl(app=app)
        self.choose(c, "Language", "Automatic")
        self.choose(c, "Language", "English")
        self.assertEqual(app.cfg["parakeet_model"], V3)
        self.assertIsNone(c._banner)

    def test_a_language_only_in_the_file_is_offered_and_kept(self):
        c, app = self.ctrl(language="fr")
        pop = self.control(c, "Language")
        self.assertEqual([str(t) for t in pop.itemTitles()],
                         ["English", "Español", "Automatic", "Français"])
        self.assertEqual(str(pop.titleOfSelectedItem()), "Français")
        c.show_pane("Advanced")
        c.show_pane("General")
        self.assertEqual(app.cfg["language"], "fr")
        self.assertFalse(flow.CONFIG_PATH.exists())

    def test_speech_model_is_off_while_whisper_is_chosen(self):
        app = _FakeApp()
        app.transcriber = _parakeet()
        c, app = self.ctrl("Advanced", app=app)
        self.assertTrue(self.control(c, "Speech model").isEnabled())
        self.choose(c, "Speech engine", "Whisper")
        self.assertFalse(self.control(c, "Speech model").isEnabled())
        self.assertIsNotNone(c._banner)

    def test_recording_limit_applies_live_and_an_odd_value_is_kept(self):
        c, app = self.ctrl("Advanced", max_record_seconds=90)
        pop = self.control(c, "Stop recording after")
        self.assertEqual(str(pop.titleOfSelectedItem()), "1 minute 30 seconds")
        self.choose(c, "Stop recording after", "30 seconds")
        self.assertEqual((app._MAX_RECORD_SECONDS, app._warn_before), (30.0, 29.0))
        self.assertEqual(self.saved()["max_record_seconds"], 30)

    def test_appearance_changes_the_open_window(self):
        c, _app = self.ctrl()
        self.addCleanup(flow._set_appearance_pref, flow._APPEARANCE_PREF)
        seg = next(v for v in _walk(c._doc) if hasattr(v, "selectedSegment")
                   and v.segmentCount() == 3)
        for i, name in ((1, "NSAppearanceNameAqua"), (2, "NSAppearanceNameDarkAqua")):
            seg.setSelectedSegment_(i)
            c.choiceChanged_(seg)
            self.assertEqual(str(c._win.effectiveAppearance().name()), name)


class BannerTests(_SettingsCase):
    def _button(self, c):
        return next(v for v in _walk(c._banner) if isinstance(v, NSButton))

    def test_banner_is_on_every_pane_and_restarts(self):
        app = _FakeApp()
        app.transcriber = _parakeet()
        c, app = self.ctrl("Advanced", app=app)
        self.choose(c, "Speech engine", "Whisper")
        for name in c.PANES:
            c.show_pane(name)
            self.assertIsNotNone(c._banner, name)
            self.assertIs(c._banner.superview(), c._doc)
            self.assertLess(c._banner.frame().origin.y, c._body.frame().origin.y)
        btn = self._button(c)
        c.performSelector_withObject_(btn.action(), btn)
        self.assertEqual(app.asked, ["restart"])

    def test_a_missing_model_is_announced_before_the_restart(self):
        app = _FakeApp()
        app.transcriber = _parakeet()
        c, app = self.ctrl(app=app)
        with mock.patch.object(flow, "_hf_cached_snapshot", return_value=None):
            self.choose(c, "Language", "Automatic")
        self.assertTrue(any("2.3 GB" in t for t in self.texts(c)))

    def test_a_key_permission_given_late_asks_for_a_restart(self):
        c, app = self.ctrl("Privacy")
        app._tap_ok = False
        cls = type(c)
        with mock.patch.object(cls, "_input_granted", return_value=False):
            c._refresh_permissions()
            self.assertIsNone(c._banner)
        with mock.patch.object(cls, "_input_granted", return_value=True):
            c._refresh_permissions()
            self.assertIsNotNone(c._banner)
        self.assertTrue(c._perm_rows["input"]["button"].isHidden())
        self.assertFalse(c._perm_rows["input"]["on"].isHidden())

    def test_troubleshooting_buttons(self):
        c, app = self.ctrl("Advanced")
        for action in ("openSetup:", "showLog:", "restartNow:"):
            btn = next(v for v in _walk(c._doc) if isinstance(v, NSButton)
                       and str(v.action() or "") == action)
            c.performSelector_withObject_(btn.action(), btn)
        self.assertEqual(app.asked, ["setup", "log", "restart"])


class AppStyleTests(_SettingsCase):
    MAIL = {"app": "Mail", "bundle_id": "com.apple.mail", "style": "email"}

    def test_add_menu_lists_running_apps_then_other(self):
        c, app = self.ctrl("Writing", app_profiles=[self.MAIL])
        running = [types.SimpleNamespace(
            activationPolicy=lambda p=p: p, bundleIdentifier=lambda b=b: b,
            localizedName=lambda n=n: n, processIdentifier=lambda: 1,
            icon=lambda: None) for n, b, p in (
                ("Slack", "com.tinyspeck.slackmacgap", 0),
                ("Mail", "com.apple.mail", 0),                  # has a style already
                ("Helper", "com.example.helper", 1))]           # not a Dock app
        fn = getattr(type(c).__dict__["_running_apps"], "callable",
                     type(c).__dict__["_running_apps"])
        cell = dict(zip(fn.__code__.co_freevars, fn.__closure__))["NSWorkspace"]
        old, cell.cell_contents = cell.cell_contents, types.SimpleNamespace(
            sharedWorkspace=lambda: types.SimpleNamespace(
                runningApplications=lambda: running))
        self.addCleanup(setattr, cell, "cell_contents", old)
        menu = NSMenu.alloc().init()
        menu.addItemWithTitle_action_keyEquivalent_("Add App", None, "")
        for _ in range(2):                                      # opened twice
            c.menuNeedsUpdate_(menu)
        self.assertEqual([str(i.title()) for i in menu.itemArray()
                          if not i.isSeparatorItem()], ["Add App", "Slack", "Other…"])
        cell.cell_contents = old
        c.addRunningApp_(menu.itemAtIndex_(1))
        self.assertEqual(app.cfg["app_profiles"][-1],
                         {"app": "Slack", "bundle_id": "com.tinyspeck.slackmacgap",
                          "style": "message"})
        self.assertIn("Slack", self.texts(c))

    def test_an_app_chosen_from_disk_is_added_once(self):
        c, app = self.ctrl("Writing")
        bundle = self.home.dir / "Übersicht Pro.app"
        (bundle / "Contents").mkdir(parents=True)
        (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps(
            {"CFBundleIdentifier": "org.example.uebersicht",
             "CFBundlePackageType": "APPL"}))
        c._add_app_at(str(bundle))
        c._add_app_at(str(bundle))
        self.assertEqual(app.cfg["app_profiles"], [
            {"app": "Übersicht Pro", "bundle_id": "org.example.uebersicht",
             "style": "polish"}])

    def test_remove_keeps_the_rest_and_undo_brings_back_every_option(self):
        slack = {"app": "Slack", "bundle_id": "com.tinyspeck.slackmacgap",
                 "style": "message", "history_enabled": False}
        c, app = self.ctrl("Writing", app_profiles=[self.MAIL, slack])
        self.assertIn("Also: history off", self.texts(c))
        remove = next(v for v in _walk(c._doc) if isinstance(v, NSButton) and
                      str(v.accessibilityLabel()) == "Remove Slack from this list")
        c.removeAppProfile_(remove)
        self.assertEqual(app.cfg["app_profiles"], [self.MAIL])
        c.windowWillReturnUndoManager_(c._win).undo()
        self.assertEqual(app.cfg["app_profiles"], [self.MAIL, slack])

    def test_a_style_change_reaches_the_right_app(self):
        c, app = self.ctrl("Writing", app_profiles=[
            self.MAIL, {"app": "Notes", "bundle_id": "com.apple.Notes"}])
        pop = next(v for v in _walk(c._doc) if isinstance(v, NSPopUpButton) and
                   str(v.accessibilityLabel()) == "Writing style for Notes")
        self.assertEqual(str(pop.titleOfSelectedItem()), "Verbatim")   # inherited
        pop.selectItemWithTitle_("Notes")
        c.profileStyleChanged_(pop)
        self.assertEqual([p.get("style") for p in app.cfg["app_profiles"]],
                         ["email", "notes"])


class DictionaryTests(_SettingsCase):
    def _words(self, n):
        for i in range(n):
            flow.add_correction(f"heard{i}", f"Right{i}", silent=True)

    @staticmethod
    def _heard(c):
        return [r["heard"] for r in c._words]

    def _key(self, c, chars):
        c._word_table.keyDown_(
            NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
                10, (0, 0), 0, 0, c._win.windowNumber(), None, chars, chars, False, 0))

    def test_add_and_edit_open_the_teach_panel_and_refresh(self):
        self._words(2)
        c, app = self.ctrl("Dictionary")
        c.addWord_(None)
        self._words(3)
        app.taught[-1]["on_done"]()
        self.assertEqual(len(c._words), 3)
        c._select_word(1)
        self._key(c, "\r")
        self.assertEqual(app.taught[-1]["edit"], c._words[1]["heard"])
        self.assertIn("on_done", app.taught[-1])

    def test_delete_key_deletes_and_undo_shows_the_word_again(self):
        self._words(3)
        c, _app = self.ctrl("Dictionary")
        before = self._heard(c)
        c._select_word(1)
        self._key(c, "\x7f")
        self.assertEqual(self._heard(c), [before[0], before[2]])
        self.assertIn(f"“{before[1]}”", str(c._word_note.stringValue()))
        self.assertEqual(int(c._word_table.selectedRow()), 1)
        c.show_pane("General")
        c.windowWillReturnUndoManager_(c._win).undo()
        self.assertEqual(str(c._win.title()), "Dictionary")
        self.assertEqual(self._heard(c), before)
        self.assertEqual(int(c._word_table.selectedRow()), 1)

    def test_row_buttons_act_on_their_own_row(self):
        self._words(3)
        c, app = self.ctrl("Dictionary")
        c._select_word(0)
        cell = c._word_table.viewAtColumn_row_makeIfNecessary_(0, 2, True)
        want = c._words[2]["heard"]
        self.assertEqual(str(cell._trash.accessibilityLabel()), f"Delete {want}")
        c.editWord_(cell._edit)
        self.assertEqual(app.taught[-1]["edit"], want)
        c.deleteWord_(cell._trash)
        self.assertNotIn(want, flow.load_corrections())

    def test_search_appears_with_many_words_and_filters_both_sides(self):
        self._words(8)
        c, _app = self.ctrl("Dictionary")
        self.assertTrue(c._word_search.isHidden())
        self._words(9)
        c._load_words()
        self.assertFalse(c._word_search.isHidden())
        c._word_search.setStringValue_("RIGHT3")
        c.searchWords_(None)
        self.assertEqual(self._heard(c), ["heard3"])
        self.assertEqual(str(c._word_note.stringValue()), "1 of 9 words")
        c._word_search.setStringValue_("zebra")
        c.searchWords_(None)
        self.assertIn("No words match “zebra”", self.texts(c))

    def test_menu_commands_are_offered_only_when_they_apply(self):
        self._words(9)
        c, _app = self.ctrl()

        def item(action):
            return NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                "x", action, "")
        self.assertFalse(c.validateMenuItem_(item("findInWindow:")))
        c.show_pane("Dictionary")
        self.assertTrue(c.validateMenuItem_(item("findInWindow:")))
        self.assertFalse(c.validateMenuItem_(item("delete:")))
        c._win.makeFirstResponder_(c._word_table)
        c._select_word(0)
        self.assertTrue(c.validateMenuItem_(item("delete:")))
        self.assertFalse(c.validateMenuItem_(item("editWord:")))   # no row clicked

    def test_the_list_scrolls_instead_of_the_pane(self):
        self._words(40)
        c, _app = self.ctrl("Dictionary")
        insets = c._scroll.contentInsets()
        self.assertLessEqual(
            c._doc.frame().size.height,
            c._scroll.contentSize().height - insets.top - insets.bottom + 0.5)
        card = next(v for v in c._body.subviews() if isinstance(v, NSBox)
                    and c._word_table.isDescendantOf_(v))
        self.assertGreater(c._word_table.frame().size.height,
                           card.frame().size.height)


class PrivacyTests(_SettingsCase):
    def test_clear_history_is_confirmed_and_empties_the_row(self):
        flow.record_history("One dictation.", app="Notes")
        c, _app = self.ctrl("Privacy")
        button = self.control(c, "Saved dictations")
        self.assertTrue(button.isEnabled())
        self.assertIn("1 dictation", self.texts(c))
        fn = type(c).__dict__["clearHistory_"]
        fn = getattr(fn, "callable", fn)
        cell = dict(zip(fn.__code__.co_freevars, fn.__closure__))["NSAlert"]
        answers = [1001, 1000]

        class _Alert:
            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

            def __getattr__(self, _name):
                return lambda *_a: None

            def runModal(self):
                return answers.pop(0)
        old, cell.cell_contents = cell.cell_contents, _Alert
        self.addCleanup(setattr, cell, "cell_contents", old)
        c.clearHistory_(button)                                 # Cancel
        self.assertEqual(len(flow.load_history()), 1)
        c.clearHistory_(button)                                 # Clear History
        self.assertEqual(flow.load_history(), [])
        self.assertFalse(self.control(c, "Saved dictations").isEnabled())


if __name__ == "__main__":
    unittest.main()

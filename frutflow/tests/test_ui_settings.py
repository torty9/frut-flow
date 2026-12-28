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
import time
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
        self.popen = mock.Mock()
        self.missing = set()             # models that are not on this Mac
        self.download = mock.Mock(side_effect=AssertionError("no downloads"))
        for p in (mock.patch.object(flow.subprocess, "Popen", self.popen),
                  # No model is ever fetched or loaded here.
                  mock.patch.object(flow, "needs_local_model", return_value=False),
                  mock.patch.object(flow, "_hf_cached_snapshot",
                                    side_effect=lambda repo: None
                                    if repo in self.missing else Path("/cached")),
                  mock.patch.object(flow, "_download_speech_model", self.download)):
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
        return [str(v.stringValue()).replace("\u00a0", " ") for v in _walk(c._doc)
                if isinstance(v, NSTextField) and not v.isHiddenOrHasHiddenAncestor()]

    def assertNothingCutOff(self, c, where):
        for v in _walk(c._doc):
            if not isinstance(v, NSTextField) or v.isEditable():
                continue
            f = v.frame().size
            if v.cell().wraps():
                need = v.cell().cellSizeForBounds_(((0, 0), (f.width, 1e5))).height
                self.assertLessEqual(need, f.height + 0.5, (where, str(v.stringValue())))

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
        c._cleanup_state = (c._download_problem(OSError(28, "x")), True)
        for name in c.PANES:
            c.show_pane(name)
            self.assertNothingCutOff(c, name)
            for tag, (choices, _key, _fn) in c._choice_meta.items():
                for ch in choices:
                    c._set_sub(c._choice_rows[tag], ch[2])
                    self.assertNothingCutOff(c, (name, ch[1]))
                    row = c._choice_rows[tag]
                    if ch[2]:                                    # one line each
                        self.assertLess(row.sub.frame().size.height, 20, ch)

    def test_typographic_apostrophes_everywhere(self):
        c, _app = self.ctrl()
        for name in c.PANES:
            c.show_pane(name)
            for v in _walk(c._doc):
                if str(v.identifier() or "").startswith("info."):
                    for t in _walk(c._info_view(str(v.identifier())[5:])):
                        if isinstance(t, NSTextField):
                            self.assertNotIn("'", str(t.stringValue()))
            for text in self.texts(c):
                self.assertNotIn("'", text)

    def test_styles_have_one_name_in_settings_and_menu(self):
        c, _app = self.ctrl("Writing")
        self.assertEqual([str(t) for t in self.control(c, "Writing style").itemTitles()],
                         list(flow._MAC_STYLE_LABELS.values()))
        self.assertEqual(flow.STYLE_LABELS["verbatim"], "Verbatim")    # Windows'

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
                ("Full", "misheard", "local", "full"),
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
            lambda: c._set_cleanup_state(("Couldn’t start it.", True)))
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
        self.assertIn("Couldn’t start it.", self.texts(c))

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

    def test_switching_the_indicator_off_removes_the_pill_at_once(self):
        c, app = self.ctrl()
        app._hud = mock.Mock()
        sw = self.control(c, "Show recording indicator")
        for state, calls in ((1, 0), (0, 1)):
            sw.setState_(state)
            c.switchToggled_(sw)
            self.assertEqual(app._hud.dismiss.call_count, calls)
        app._hud = None                                         # none shown yet
        c.switchToggled_(sw)
        self.assertIs(self.saved()["show_hud"], False)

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

    def test_macos_is_asked_for_the_permissions_only_where_it_matters(self):
        c, app = self.ctrl("General")
        asked = mock.Mock(return_value=False)
        with mock.patch.object(type(c), "_input_granted", asked):
            c._tick()
            asked.assert_not_called()            # 20-40 ms every second for nothing
            app._tap_ok = False
            c._tick()
            asked.assert_called()
            asked.return_value = True            # turned on in System Settings
            c._tick()
            self.assertIsNotNone(c._banner)      # "Restart früt Flow to finish…"
            app._tap_ok = True
            c.show_pane("Privacy")
            asked.reset_mock()
            c._tick()
            asked.assert_called_once()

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
        self.assertIn("Not saved in History", self.texts(c))
        remove = next(v for v in _walk(c._doc) if isinstance(v, NSButton) and
                      str(v.accessibilityLabel()) == "Remove Slack from this list")
        c.removeAppProfile_(remove)
        self.assertEqual(app.cfg["app_profiles"], [self.MAIL])
        # Undo brings back that app only: what changed since then stays.
        notes = {"app": "Notes", "bundle_id": "com.apple.Notes", "style": "notes"}
        c._save_profiles([{**self.MAIL, "style": "polish"}, notes])
        c.windowWillReturnUndoManager_(c._win).undo()
        self.assertEqual(app.cfg["app_profiles"],
                         [{**self.MAIL, "style": "polish"}, slack, notes])

    def test_undo_keeps_an_app_that_was_added_again(self):
        c, app = self.ctrl("Writing", app_profiles=[self.MAIL])
        c.removeAppProfile_(next(v for v in _walk(c._doc) if isinstance(v, NSButton)
                                 and "Remove Mail" in str(v.accessibilityLabel())))
        again = {**self.MAIL, "style": "notes"}
        c._save_profiles([again])
        c.windowWillReturnUndoManager_(c._win).undo()
        self.assertEqual(app.cfg["app_profiles"], [again])

    def test_every_option_an_app_can_have_is_said_in_words(self):
        for key in flow._PROFILE_OVERRIDE_KEYS:
            if key == "style":
                continue
            default = flow.DEFAULT_CONFIG[key]
            for value in ((True, False) if isinstance(default, bool)
                          else flow._CONFIG_ENUMS[key]):
                c, _app = self.ctrl("Writing", app_profiles=[
                    {**self.MAIL, key: value}])
                texts = self.texts(c)
                line = texts[texts.index("Mail") + 1]
                self.assertRegex(line, r"^[A-Z][A-Za-z’ ]+$", (key, value))
                self.assertNotIn(line, ("Mail", "As Spoken"), (key, value))

    def test_a_style_change_reaches_the_right_app(self):
        c, app = self.ctrl("Writing", app_profiles=[
            self.MAIL, {"app": "Notes", "bundle_id": "com.apple.Notes"}])
        pop = next(v for v in _walk(c._doc) if isinstance(v, NSPopUpButton) and
                   str(v.accessibilityLabel()) == "Writing style for Notes")
        self.assertEqual(str(pop.titleOfSelectedItem()), "As Spoken")  # inherited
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
        self.assertTrue(cell._edit.isHidden())                 # not under the mouse
        cell.mouseEntered_(None)
        self.assertFalse(cell._edit.isHidden() or cell._trash.isHidden())
        other = c._word_table.viewAtColumn_row_makeIfNecessary_(0, 1, True)
        other.mouseEntered_(None)
        self.assertTrue(cell._edit.isHidden())                 # one row at a time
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

    def test_words_taught_elsewhere_show_when_the_window_is_back(self):
        self._words(40)
        c, _app = self.ctrl("Dictionary")
        c._word_search.setStringValue_("heard")
        c.searchWords_(None)
        c._select_word(20)
        heard = c._words[20]["heard"]
        clip = c._word_table.enclosingScrollView().contentView()
        y = clip.bounds().origin.y
        self.assertGreater(y, 0)
        with mock.patch.object(type(c), "_load_words") as load:
            c.windowDidBecomeKey_(None)                         # nothing changed
        load.assert_not_called()
        flow.add_correction("heard new", "New", silent=True)
        flow.add_correction("other", "Not searched for", silent=True)
        c.windowDidBecomeKey_(None)
        self.assertEqual(c._words[0]["heard"], "heard new")
        self.assertNotIn("other", self._heard(c))               # still filtered
        self.assertEqual(c._words[c._word_table.selectedRow()]["heard"], heard)
        self.assertEqual(clip.bounds().origin.y, y)
        c.show_pane("General")
        c.windowDidBecomeKey_(None)                             # no list: no matter

    def test_a_short_list_is_shown_whole(self):
        self._words(3)
        c, _app = self.ctrl("Dictionary")
        last = c._word_table.rectOfRow_(2)
        seen = c._word_table.visibleRect()
        self.assertLessEqual(last.origin.y + last.size.height,
                             seen.origin.y + seen.size.height)
        self.assertGreaterEqual(c._word_table.rectOfRow_(0).origin.y, seen.origin.y)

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
        self.assertGreaterEqual(c._word_table.enclosingScrollView().frame()
                                .size.height, 200)
        self.assertLessEqual(
            c._doc.frame().size.height,
            c._scroll.contentSize().height - insets.top - insets.bottom + 0.5)
        card = next(v for v in c._body.subviews() if isinstance(v, NSBox)
                    and c._word_table.isDescendantOf_(v))
        self.assertGreater(c._word_table.frame().size.height,
                           card.frame().size.height)


class SpeechModelTests(_SettingsCase):
    """A speech model that isn't on this Mac is fetched here, before the restart:
    the next launch would otherwise do it without so much as a menu-bar icon."""

    def setUp(self):
        super().setUp()
        self.go = threading.Event()              # lets the pretend download end
        self.addCleanup(self.go.set)
        self.fail_with = None
        self.asked_for = []

        def download(cfg):
            self.asked_for.append(flow._speech_model_repo(cfg))
            self.assertFalse(self.app._transcribe_lock.locked())
            self.go.wait(5)
            if self.fail_with:
                raise self.fail_with
            self.missing.discard(self.asked_for[-1])
        self.download.side_effect = download
        self.app = _FakeApp(language="en", parakeet_model=V2)
        self.app.transcriber = _parakeet()

    def _until(self, cond):
        loop = NSRunLoop.currentRunLoop()
        for _ in range(200):
            if cond():
                return
            loop.runMode_beforeDate_("NSDefaultRunLoopMode",
                                     NSDate.dateWithTimeIntervalSinceNow_(0.02))
        self.fail("nothing happened")

    def _says(self, c):
        """(texts, button title or None) of the banner."""
        if c._banner is None:
            return None
        views = list(_walk(c._banner))
        return ([str(v.stringValue()) for v in views if isinstance(v, NSTextField)],
                next((str(v.title()) for v in views if isinstance(v, NSButton)), None))

    def test_download_comes_first_and_only_then_the_restart(self):
        self.missing = {V3}
        c, app = self.ctrl(app=self.app)
        with mock.patch.object(flow, "_downloaded_bytes", return_value=800_000_000):
            self.choose(c, "Language", "Español")
        texts, button = self._says(c)
        self.assertEqual(texts, ["Speech model", "Downloading, 0.8 of 2.5 GB. "
                                                 "You can keep dictating."])
        self.assertIsNone(button)
        # Quitting now must leave an app that starts: nothing is in the file yet.
        self.assertFalse(flow.CONFIG_PATH.exists())
        with mock.patch.object(flow, "_downloaded_bytes", return_value=1_900_000_000):
            c._tick()
        self.assertIn("1.9 of 2.5 GB", self._says(c)[0][1])
        c.show_pane("Advanced")                                 # goes with you
        self.assertEqual(self._says(c)[0][0], "Speech model")
        self.go.set()
        self._until(lambda: self._says(c)[1])
        self.assertEqual(self._says(c)[1], "Restart Now")
        self.assertEqual((self.saved()["language"], self.saved()["parakeet_model"]),
                         ("es", V3))
        self.assertEqual(self.asked_for, [V3])

    def test_a_failure_is_plain_and_can_be_retried(self):
        self.missing = {V3}
        self.fail_with = RuntimeError("HTTPSConnectionPool(host='huggingface.co')")
        self.go.set()
        c, _app = self.ctrl(app=self.app)
        self.choose(c, "Language", "Automatic")
        self._until(lambda: self._says(c)[1])
        self.assertEqual(self._says(c), (
            ["Speech model", "Couldn’t download. Check your internet connection, "
                             "then try again."], "Try Again"))
        self.assertFalse(flow.CONFIG_PATH.exists())
        self.fail_with = None
        c.retrySpeechModel_(None)
        self._until(lambda: self._says(c)[1] == "Restart Now")
        self.assertEqual(self.saved()["language"], "auto")
        for full in (OSError(28, "No space left on device"),
                     RuntimeError("Not enough free disk space to download")):
            self.assertIn("disk is full", c._download_problem(full))

    def test_switching_back_drops_it_and_the_download_ends_quietly(self):
        self.missing = {V3}
        c, app = self.ctrl(app=self.app)
        self.choose(c, "Language", "Español")
        self.choose(c, "Language", "English")
        self.assertIsNone(self._says(c))
        self.assertEqual((self.saved()["language"], self.saved()["parakeet_model"]),
                         ("en", V2))
        self.choose(c, "Language", "Español")                   # still under way
        self.choose(c, "Language", "English")
        self.go.set()
        self._until(lambda: not c._fetching)
        self.assertIsNone(self._says(c))
        self.assertEqual(self.asked_for, [V3])

    def test_whisper_counts_too(self):
        repo = flow._speech_model_repo({**self.app.cfg, "transcribe_backend": "local"})
        self.assertIn("/", repo)                 # the name was looked up
        self.missing = {repo}
        c, app = self.ctrl("Advanced", app=self.app)
        self.choose(c, "Speech engine", "Whisper")
        self.assertIn("Downloading", self._says(c)[0][1])
        self.go.set()
        self._until(lambda: self._says(c)[1])
        self.assertEqual(self.asked_for, [repo])
        self.assertEqual(self.saved()["transcribe_backend"], "local")

    def test_a_reset_settings_file_leaves_a_held_change_out(self):
        self.missing = {V3}
        flow.CONFIG_PATH.write_text("{oops")
        c, _app = self.ctrl(app=self.app)
        self.choose(c, "Language", "Español")
        self.assertTrue(c._reset_config_file())
        self.assertEqual((self.saved()["language"], self.saved()["parakeet_model"]),
                         ("en", V2))


class SpeechModelFilesTests(unittest.TestCase):
    """What Settings fetches is what the next launch loads."""

    def test_parakeet_files(self):
        hub = types.SimpleNamespace(hf_hub_download=mock.Mock())
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), \
                redirect_stdout(io.StringIO()):
            flow._download_speech_model({**flow.DEFAULT_CONFIG, "language": "es"})
        self.assertEqual([c.args for c in hub.hf_hub_download.call_args_list],
                         [(V3, "config.json"), (V3, "model.safetensors")])

    def test_whisper_model_follows_the_language(self):
        utils = types.SimpleNamespace(download_model=mock.Mock())
        cfg = {**flow.DEFAULT_CONFIG, "transcribe_backend": "local", "language": "es"}
        with mock.patch.dict(sys.modules, {
                "faster_whisper": types.ModuleType("faster_whisper"),
                "faster_whisper.utils": utils}), redirect_stdout(io.StringIO()):
            flow._download_speech_model(cfg)
        utils.download_model.assert_called_once_with("large-v3-turbo")

    def test_half_a_download_is_measured(self):
        with tempfile.TemporaryDirectory() as tmp:
            blobs = Path(tmp) / "models--a--b" / "blobs"
            blobs.mkdir(parents=True)
            (blobs / "x.incomplete").write_bytes(b"12345")
            constants = types.SimpleNamespace(HF_HUB_CACHE=tmp)
            with mock.patch.dict(sys.modules,
                                 {"huggingface_hub.constants": constants}):
                self.assertEqual(flow._downloaded_bytes("a/b"), 5)
                self.assertEqual(flow._downloaded_bytes("a/none"), 0)


class UpdateCardTests(_SettingsCase):
    """New versions, in the downloaded app only."""

    INSTALL = "Install new versions automatically"

    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(flow, "UPDATE_PATH", self.home.dir / "update.json"),
                  mock.patch.object(flow, "_this_version", lambda: "1.3.1")):
            p.start()
            self.addCleanup(p.stop)

    def general(self, can_install=True, app=None, **now):
        app = app or _FakeApp()
        up = app._updates = flow._Updates(app, mock.Mock())
        up.can_install = lambda: can_install
        up.__dict__.update(now)
        app._menu_target = flow._menu_actions_class().alloc().initWithApp_(app)
        app._update_ctrl, app._show_update_window = None, mock.Mock()
        app._settings_ctrl, _app = self.ctrl("General", app)
        return app._settings_ctrl, up

    def test_it_says_what_it_knows(self):
        now = time.time()
        for state, want, button in (
                ({}, "Not checked yet.", "Check Now"),
                ({"looked": now - 86400}, "This is the newest one.", "Check Now"),
                ({"looked": now - 4 * 86400}, "Last checked 4 days ago.", "Check Now"),
                ({"looked": now, "unanswered": True},
                 "GitHub didn’t answer. Check your internet connection.", "Check Now"),
                ({"looked": now, "newest": "10.12.34"}, "Version 10.12.34 is here.", "Update…"),
                ({"newest": "10.12.34", "state": "fetching"}, "Version 10.12.34 is on its way.",
                 "Show…")):
            c, _up = self.general(**state)
            self.assertIn("Version 1.3.1", self.texts(c))
            self.assertIn(want, self.texts(c))
            self.assertEqual(str(self.control(c, "Version 1.3.1").title()), button)
            self.assertNothingCutOff(c, want)
            self.assertFalse([t for t in self.texts(c) if "'" in t])

    def test_the_switches(self):
        c, up = self.general()
        app = c._app
        look, by_itself = (self.control(c, t) for t in (
            "Look for new versions", self.INSTALL))
        self.assertEqual((look.state(), by_itself.state()), (1, 0))
        by_itself.setState_(1)
        c.switchToggled_(by_itself)
        self.assertTrue(up.chosen and flow._Updates(app, None).chosen)   # it was a decision
        look.setState_(0)
        c.switchToggled_(look)
        self.assertFalse(by_itself.isEnabled())          # without looking, nothing to install
        for cfg in (app.cfg, self.saved()):
            self.assertEqual((cfg["check_for_updates"], cfg["install_updates"]), (False, True))
        c._refresh()
        self.assertFalse(self.control(c, self.INSTALL).isEnabled())
        self.assertEqual(self.control(c, self.INSTALL).state(), 1)

    def test_where_it_cannot_install_there_is_no_switch_for_it(self):
        c, _up = self.general(can_install=False)
        self.assertNotIn(self.INSTALL, self.texts(c))
        look = self.control(c, "Look for new versions")
        look.setState_(0)
        c.switchToggled_(look)
        self.assertIs(self.saved()["check_for_updates"], False)

    def test_a_script_install_has_no_card(self):
        self.assertNotIn("Look for new versions", self.texts(self.ctrl("General")[0]))

    def test_check_now_can_be_pressed_again_and_again(self):
        c, up = self.general()
        news = c._app._menu_target.updateNews_
        for answers in (False, False, True):             # twice the same news
            told = threading.Event()

            def look():
                if answers:
                    up.looked = time.time()
                    told.set()                           # look() tells by itself
                else:
                    up.unanswered = True
                return answers
            up.look, up.tell = mock.Mock(side_effect=look), told.set
            button = self.control(c, "Version 1.3.1")
            c.performSelector_withObject_(button.action(), button)
            self.assertFalse(button.isEnabled())
            self.assertTrue(told.wait(5))
            up.look.assert_called_once_with()
            news(None)
            self.assertTrue(self.control(c, "Version 1.3.1").isEnabled())
            self.assertIn("This is the newest one." if answers else
                          "GitHub didn’t answer. Check your internet connection.",
                          self.texts(c))

    def test_the_open_pane_follows_and_leads_to_the_window(self):
        c, up = self.general()
        up.newest, up.notice_due = "1.3.2", lambda: False
        c._app._menu_target.updateNews_(None)
        self.assertIn("Version 1.3.2 is here.", self.texts(c))
        button = self.control(c, "Version 1.3.1")
        c.performSelector_withObject_(button.action(), button)
        c._app._show_update_window.assert_called_once_with()
        c.show_pane("Privacy")
        up.newest = ""
        with mock.patch.object(type(c), "_refresh") as redrawn:
            c._app._menu_target.updateNews_(None)        # another pane is left alone
        redrawn.assert_not_called()

    def test_privacy_says_when_it_goes_online(self):
        for version in ("", "1.3.1"):
            with mock.patch.object(flow, "_this_version", lambda: version):
                c, _app = self.ctrl("Privacy")
            self.assertEqual("and for new versions of itself" in " ".join(self.texts(c)),
                             bool(version))
            self.assertNothingCutOff(c, version)


class PrivacyTests(_SettingsCase):
    def test_the_right_to_type_has_the_name_macos_gives_it(self):
        for version, name in (((26, 4), "Accessibility"),
                              ((27, 3), "System & App Protection Override")):
            with mock.patch.object(flow, "_macos_version", return_value=version):
                c, _app = self.ctrl("Privacy")
            self.assertIn(name, self.texts(c))
            self.assertNothingCutOff(c, name)

    def test_a_microphone_never_asked_for_is_asked_for_here(self):
        # früt Flow is not in that System Settings list before the first request.
        c, _app = self.ctrl("Privacy")
        mic = c._perm_rows["mic"]
        status, asked = [0], threading.Event()
        self.popen.reset_mock()                  # launchctl, asked at the start

        def ask():
            status[0] = 3
            asked.set()
        loop = NSRunLoop.currentRunLoop()
        with mock.patch.object(type(c), "_mic_status", lambda _s: status[0]), \
                mock.patch.object(flow, "ensure_microphone_access", ask):
            c._refresh_permissions()
            self.assertFalse(mic["button"].isHidden())
            c.permClicked_(mic["button"])
            self.assertFalse(mic["button"].isEnabled())
            self.assertTrue(asked.wait(2))
            for _ in range(100):
                if not mic["on"].isHidden():
                    break
                loop.runMode_beforeDate_("NSDefaultRunLoopMode",
                                         NSDate.dateWithTimeIntervalSinceNow_(0.02))
            self.assertFalse(mic["on"].isHidden())
            self.assertTrue(mic["button"].isHidden())
            self.popen.assert_not_called()
            # Refused earlier: now it is on the list, so that is where to go.
            status[0] = 2
            c.permClicked_(mic["button"])
        self.popen.assert_called_once()
        self.assertIn("Privacy_Microphone", self.popen.call_args.args[0][-1])

    def test_login_items_opens_system_settings(self):
        c, _app = self.ctrl()
        btn = next(v for v in _walk(c._doc) if isinstance(v, NSButton)
                   and str(v.title()) == "Login Items…")
        c.performSelector_withObject_(btn.action(), btn)
        self.assertIn("LoginItems", self.popen.call_args.args[0][-1])

    def test_open_at_login_is_a_switch_in_the_downloadable_app(self):
        asked = []

        def login(on=None):
            if on is not None:
                asked.append(on)
            return True
        with mock.patch.object(flow, "SELF_CONTAINED_APP", Path("/x/frutflow.app")), \
                mock.patch.object(flow, "_login_item", login):
            c, _app = self.ctrl()
            switch = self.control(c, "Open at login")
            self.assertEqual(int(switch.state()), 1)
            switch.setState_(0)
            c.switchToggled_(switch)
        self.assertEqual(asked, [False])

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

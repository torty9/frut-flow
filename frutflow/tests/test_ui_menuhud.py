"""The menu-bar menu and the recording pill.

Same rules as test_audit_ui.py: every path flow.py writes points at a temp dir,
the clipboard and System Settings are never touched, the menu is never opened
(its items are built, validated and sent their actions), and the pill lives at
(-8000, -8000), far outside any screen.
"""

from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    import AppKit
    from Cocoa import NSApplication, NSDate, NSMakeRect, NSRunLoop
    HAVE_COCOA = True
except Exception:  # noqa: BLE001
    HAVE_COCOA = False

CMD, OPT = 1 << 20, 1 << 19


def _spin(seconds, mode="kCFRunLoopDefaultMode"):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        NSRunLoop.currentRunLoop().runMode_beforeDate_(
            mode, NSDate.dateWithTimeIntervalSinceNow_(0.02))


class _Recorder:
    recording = False
    level = 0.0

    def current_level(self):
        return self.level


def _app(**cfg):
    """A FlowApp with only what the menu and the pill use."""
    app = flow.FlowApp.__new__(flow.FlowApp)
    app.cfg = {**flow.DEFAULT_CONFIG, "hotkey": "alt_l", "mode": "hold", **cfg}
    app.hotkey_name = app.cfg["hotkey"]
    app.recorder = _Recorder()
    app._app_mode, app._tap_ok, app._locked = True, True, False
    app._capture_requested = False
    app._last_glyph = "🎙️"
    app._status_item = app._hud = app._menu = None
    app._history_ctrl = app._settings_ctrl = None
    app._MAX_RECORD_SECONDS, app._warn_before = 120.0, 10.0
    app.captures = []
    app._request_capture = app.captures.append
    return app


@unittest.skipUnless(HAVE_COCOA, "needs AppKit")
class _CocoaCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        NSApplication.sharedApplication().setActivationPolicy_(2)  # no Dock icon

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home, stack = Path(tmp.name), ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(flow, "CONFIG_DIR", home))
        for name, fname in (("CONFIG_PATH", "config.json"),
                            ("HISTORY_PATH", "history.json"),
                            ("STATS_PATH", "stats.json")):
            stack.enter_context(mock.patch.object(flow, name, home / fname))
        stack.enter_context(mock.patch.object(flow.subprocess, "Popen"))
        self.clip = stack.enter_context(mock.patch.object(flow, "_clip_set"))


# ---------------------------------------------------------------------------
# The menu
# ---------------------------------------------------------------------------
class MenuTests(_CocoaCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(flow, "_setup_problem", return_value=None)
        self.problem = p.start()
        self.addCleanup(p.stop)

    def _menu(self, app=None, history=()):
        flow.HISTORY_PATH.write_text(json.dumps(
            [{"text": t, "ts": 1.0} for t in reversed(history)]))
        self.app = app or _app()
        menu = flow._build_status_menu(self.app)
        self.target = self.app._menu_target
        self.app._menu = menu
        menu.update()
        return menu

    @staticmethod
    def _titles(menu):
        return ["-" if i.isSeparatorItem() else str(i.title())
                for i in menu.itemArray()]

    @staticmethod
    def _click(item):
        item.target().performSelector_withObject_(item.action(), item)

    def test_layout_with_history(self):
        menu = self._menu(history=["One.", "Two.", "Three.", "Four."])
        self.assertEqual(self._titles(menu), [
            "früt Flow", "-",
            "Copy Recent", "One.", "Two.", "Three.", "Show All History", "-",
            "Transcribe File…", "Teach a Word…", "Writing Style", "-",
            "Help", "Settings…", "Quit früt Flow", "Restart früt Flow"])

    def test_history_off_or_empty_leaves_one_plain_item(self):
        for app, history in ((_app(), []), (_app(history_enabled=False), ["Hi."])):
            titles = self._titles(self._menu(app, history))
            self.assertEqual(titles[:4], ["früt Flow", "-", "History", "-"])
            self.assertNotIn("Hi.", titles)

    def test_shortcuts_and_restart_behind_option(self):
        menu = self._menu()
        settings, quit_, restart = list(menu.itemArray())[-3:]
        self.assertEqual((settings.keyEquivalent(),
                          settings.keyEquivalentModifierMask()), (",", CMD))
        self.assertEqual((quit_.keyEquivalent(),
                          quit_.keyEquivalentModifierMask()), ("q", CMD))
        self.assertEqual((restart.keyEquivalent(),
                          restart.keyEquivalentModifierMask()), ("q", CMD | OPT))
        self.assertTrue(restart.isAlternate())

    def test_every_command_reaches_something(self):
        self.problem.return_value = ("Turn On Microphone…", "openPermissions:")
        menu = self._menu(_app(mode="toggle"), ["Hello."])
        items = list(menu.itemArray())
        for title in ("Writing Style", "Help"):
            sub = menu.itemWithTitle_(title).submenu()
            sub.update()
            items += list(sub.itemArray())
        for item in items:
            if (item.isSeparatorItem() or item.hasSubmenu()
                    or item.title() in ("früt Flow", "Copy Recent",
                                        "Default for All Apps")):
                continue
            self.assertTrue(item.isEnabled(), item.title())
            self.assertTrue(item.target().respondsToSelector_(item.action()),
                            item.title())

    def test_help_holds_restart_and_what_explains_things(self):
        sub = self._menu().itemWithTitle_("Help").submenu()
        self.assertEqual([(str(i.title()), i.action()) for i in sub.itemArray()], [
            ("Restart früt Flow", "restart:"),
            ("Setup Assistant…", "onboardingWindow:"),
            ("Show Activity Log", "openLog:")])

    def test_a_part_that_fails_never_takes_settings_or_quit_with_it(self):
        boom = mock.Mock(side_effect=RuntimeError("no"))
        self.problem.side_effect = RuntimeError("no")
        with mock.patch.object(flow, "load_history", boom), \
                mock.patch.object(flow, "_menu_header", boom), \
                mock.patch.object(flow, "_MAC_STYLE_LABELS", None), \
                redirect_stdout(io.StringIO()):
            titles = self._titles(self._menu())
        self.assertEqual(titles[-3:],
                         ["Settings…", "Quit früt Flow", "Restart früt Flow"])
        self.assertNotIn("--", "".join(titles))         # no doubled separators

    def test_a_permission_leads_to_the_setup_assistant_or_to_privacy(self):
        self.problem.return_value = ("Turn On Microphone…", "openPermissions:")
        app = _app()
        app._show_settings_window = mock.Mock()
        item = self._menu(app).itemAtIndex_(1)
        for shown, broken, privacy in ((True, None, False), (False, None, True),
                                       (False, TypeError("step"), True)):
            app._show_settings_window.reset_mock()
            app._onboarding_ctrl = mock.Mock()
            app._onboarding_ctrl._win.isVisible.return_value = shown
            app._show_onboarding_window = mock.Mock(side_effect=broken)
            self._click(item)
            app._show_onboarding_window.assert_called_once_with(step=1)
            self.assertEqual(app._show_settings_window.mock_calls,
                             [mock.call("Privacy")] if privacy else [])

    def test_recent_copies_the_whole_dictation(self):
        text = ("Hi Jordan, thanks for sending the draft over.\nThe second "
                "section is much clearer now.")
        menu = self._menu(_app(show_hud=False), [text])
        item = menu.itemAtIndex_(3)
        self.assertEqual(item.title(), "Hi Jordan, thanks for sending the draft…")
        self.assertEqual(item.toolTip(), text)
        self._click(item)
        self.clip.assert_called_once_with(text)

    def test_snippets_stay_short_and_whole_worded(self):
        self.assertEqual(flow._menu_snippet("Short  one.\n"), "Short one.")
        for text in ("word " * 40, "x" * 90, "a, b; " * 30):
            s = flow._menu_snippet(text)
            self.assertLessEqual(len(s), 43)
            self.assertTrue(s.endswith("…"))
            self.assertNotRegex(s, r"[\s,;]…$")

    def test_status_line_says_how_to_start(self):
        for cfg, line in (
                ({}, "Hold ⌥ Left Option to dictate"),
                ({"mode": "toggle"}, "Tap ⌥ Left Option to start and stop"),
                ({"hotkey": "vk:96"}, "Hold F5 to dictate")):
            view = self._menu(_app(**cfg)).itemAtIndex_(0).view()
            self.assertEqual(view.accessibilityLabel(), f"früt Flow. {line}")

    def test_status_changes_show_while_the_menu_is_open(self):
        # A menu runs the loop in the tracking mode; the worker's updates have to
        # arrive there, and the header has to be wide enough for all of them.
        app = _app(mode="toggle", show_hud=False)
        menu = self._menu(app)
        label = self.target._menu_live["status"]
        toggle = menu.itemWithTitle_("Start Dictation")
        for glyph, text, locked, recording, title in (
                ("🔴", "Listening…", False, True, "Stop Dictation"),
                ("🔴", "Listening… Press the ` key to stop", True, True,
                 "Stop Dictation"),
                ("⏳", "Transcribing…", False, False, "Start Dictation")):
            app._locked, app.recorder.recording = locked, recording
            t = threading.Thread(target=app._set_status, args=(glyph, text))
            t.start()
            t.join()
            _spin(0.05, "NSEventTrackingRunLoopMode")
            self.assertEqual(label.stringValue(), text)
            self.assertGreaterEqual(label.frame().size.width,
                                    label.intrinsicContentSize().width)
            self.assertEqual(toggle.title(), title)

    def test_tap_mode_starts_and_stops(self):
        app = _app(mode="toggle")
        self._click(self._menu(app).itemAtIndex_(1))
        app.recorder.recording = True
        self._click(self._menu(app).itemWithTitle_("Stop Dictation"))
        self.assertEqual(app.captures, [True, False])

    def test_it_is_refilled_each_time_it_opens(self):
        menu = self._menu()
        self.assertNotIn("New.", self._titles(menu))
        flow.HISTORY_PATH.write_text('[{"text": "New.", "ts": 1}]')
        menu.delegate().menuNeedsUpdate_(menu)
        self.assertIn("New.", self._titles(menu))
        self.assertEqual(self._titles(menu).count("Settings…"), 1)

    # -- writing style --------------------------------------------------------
    def test_the_style_menu_says_what_it_sets_and_leads_to_the_rest(self):
        app = _app()
        app._show_settings_window = mock.Mock()
        styles = self._menu(app).itemWithTitle_("Writing Style").submenu()
        self.assertEqual(self._titles(styles), [
            "Default for All Apps", *(t for t in flow._MAC_STYLE_LABELS.values()),
            "-", "Styles for Each App…"])
        self._click(styles.itemWithTitle_("Styles for Each App…"))
        app._show_settings_window.assert_called_once_with("Writing")

    def _style(self, menu, title):
        return menu.itemWithTitle_("Writing Style").submenu().itemWithTitle_(title)

    def test_choosing_a_style_saves_it_and_gets_the_model(self):
        app = _app(style="notes")
        menu = self._menu(app)
        self.assertEqual(self._style(menu, "Notes").state(), 1)
        app._settings_ctrl = mock.Mock()
        with mock.patch.object(flow, "_hf_cached_snapshot", return_value=ROOT):
            self._click(self._style(menu, "Email"))
        self.assertEqual(app.cfg["style"], "email")
        self.assertEqual(json.loads(flow.CONFIG_PATH.read_text())["style"], "email")
        app._settings_ctrl._prepare_cleanup_model.assert_called_once_with()
        app._settings_ctrl._config_not_saved.assert_not_called()
        app._settings_ctrl.show.assert_not_called()
        menu.delegate().menuNeedsUpdate_(menu)
        self.assertEqual(self._style(menu, "Email").state(), 1)
        self.assertEqual(self._style(menu, "Notes").state(), 0)

    def test_a_model_still_to_download_opens_settings_to_show_it(self):
        app = _app()
        app._settings_ctrl = mock.Mock()
        with mock.patch.object(flow, "_hf_cached_snapshot", return_value=None), \
                redirect_stdout(io.StringIO()):
            self._click(self._style(self._menu(app), "Polish"))
        app._settings_ctrl.show.assert_called_with("Writing")

    def test_verbatim_needs_no_model_and_no_settings_window(self):
        app = _app(style="email")
        self._click(self._style(self._menu(app), "As Spoken"))
        self.assertEqual(app.cfg["style"], "verbatim")
        self.assertIsNone(app._settings_ctrl)

    def test_a_config_that_cannot_be_saved_is_explained(self):
        flow.CONFIG_PATH.write_text("{oops")
        app = _app(style="email")
        app._settings_ctrl = mock.Mock()
        with redirect_stdout(io.StringIO()):
            self._click(self._style(self._menu(app), "As Spoken"))
        app._settings_ctrl._config_not_saved.assert_called_once_with()

    # -- an open menu holds the keyboard ------------------------------------------
    def test_an_open_menu_is_closed_before_text_is_typed(self):
        app = _app()
        self._menu(app)
        app._menu = mock.Mock()
        app._menu.cancelTrackingWithoutAnimation.side_effect = (
            lambda: self.target.menuDidClose_(None))
        app._close_menu_for_typing()                      # closed: nothing to do
        app._menu.cancelTrackingWithoutAnimation.assert_not_called()
        self.target.menuWillOpen_(None)
        t = threading.Thread(target=app._close_menu_for_typing)
        t.start()
        _spin(0.1, "NSEventTrackingRunLoopMode")
        t.join(1.0)
        self.assertFalse(t.is_alive())
        app._menu.cancelTrackingWithoutAnimation.assert_called_once_with()


class MenuBarTests(_CocoaCase):
    def _start(self, app):
        """The real start-up, minus what would reach the screen or ask for access."""
        import Cocoa
        bar, ns_app = mock.Mock(), mock.Mock()
        item = bar.systemStatusBar().statusItemWithLength_()
        with mock.patch.object(Cocoa, "NSStatusBar", bar), \
                mock.patch.object(Cocoa, "NSApplication",
                                  mock.Mock(sharedApplication=lambda: ns_app)), \
                mock.patch.object(flow, "ensure_microphone_access"), \
                mock.patch.object(flow, "_set_appearance_pref"), \
                mock.patch.object(flow, "_setup_problem", return_value=None):
            app._run_menubar()
        return ns_app, item

    def test_only_the_downloaded_app_looks_for_new_versions(self):
        for version in ("", "1.3.1"):                    # "": a script install
            app = _app(onboarding_done=True)
            app._updates = None
            with mock.patch.object(flow, "_this_version", return_value=version), \
                    mock.patch.object(flow, "_MacUpdates") as updates:
                self._start(app)
            if not version:
                updates.assert_not_called()
                self.assertIsNone(app._updates)
        updates.return_value.start.assert_called_once_with()
        self.assertIs(app._updates, updates.return_value.start.return_value)
        of, tell = updates.call_args.args
        self.assertIs(of, app)
        app._settings_ctrl = app._update_ctrl = None
        t = threading.Thread(target=tell, daemon=True)   # its thread never waits for the
        t.start()                                        # main one, which does the work
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertIsNone(getattr(app._menu_target, "_update_news", None))
        _spin(0.05)
        self.assertIsNotNone(getattr(app._menu_target, "_update_news", None))

    def test_the_icon_opens_the_menu_and_remembers_a_missing_permission(self):
        app = _app(onboarding_done=True)
        app._tap_ok = False
        ns_app, item = self._start(app)
        ns_app.run.assert_called_once_with()
        item.setMenu_.assert_called_once_with(app._menu)
        self.assertIsNotNone(app._menu.itemWithTitle_("Quit früt Flow"))
        # So the tap coming back clears the warning (_perform_wake_recovery).
        self.assertEqual(app._last_glyph, "⚠️")


class SetupProblemTests(_CocoaCase):
    def _problem(self, tap=True, listen=True, mic=3, ax=True, **cfg):
        import AVFoundation
        import Quartz
        app = _app(**cfg)
        app._tap_ok = tap
        device = mock.Mock()
        device.authorizationStatusForMediaType_.return_value = mic
        with mock.patch.object(Quartz, "CGPreflightListenEventAccess",
                               lambda: listen), \
                mock.patch.object(AVFoundation, "AVCaptureDevice", device), \
                mock.patch.object(flow, "_ax_trusted", lambda: ax):
            problem = flow._setup_problem(app)
            line = flow._menu_status_text(app, problem)
        self.assertEqual(line, "Hold ⌥ Left Option to dictate" if problem is None
                         else "Needs a restart to work" if problem[1] == "restart:"
                         else "Needs a permission to work")
        return problem

    def test_each_missing_permission_names_itself(self):
        self.assertIsNone(self._problem())
        self.assertEqual(self._problem(tap=False, listen=False, mic=0, ax=False),
                         ("Turn On Input Monitoring…", "openPermissions:"))
        self.assertEqual(self._problem(tap=False),
                         ("Restart to Finish Setup", "restart:"))
        self.assertEqual(self._problem(mic=2, ax=False)[0], "Turn On Microphone…")
        for version, name in (((26, 4), "Accessibility"),
                              ((27, 3), "System & App Protection Override")):
            with mock.patch.object(flow, "_macos_version", return_value=version):
                self.assertEqual(self._problem(ax=False)[0], f"Turn On {name}…")

    def test_copying_needs_no_accessibility(self):
        self.assertIsNone(self._problem(ax=False, insert_method="clipboard"))
        self.assertIsNone(self._problem(ax=False, insert_method="clipboard",
                                        app_profiles=[{"app": "Mail"}]))
        self.assertIsNotNone(self._problem(
            ax=False, insert_method="clipboard",
            app_profiles=[{"app": "Mail", "insert_method": "paste"}]))


class AboutPanelTests(_CocoaCase):
    def test_closing_it_last_puts_the_dock_icon_away(self):
        import Cocoa
        real = NSApplication.sharedApplication()
        panel = Cocoa.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(-8000, -8000, 200, 100), 1 | 2, 2, False)
        panel.setReleasedWhenClosed_(False)
        self.addCleanup(panel.close)
        # The real panel would come up on the screen: a stand-in, off it.
        ns_app = mock.Mock()
        ns_app.windows = real.windows
        ns_app.orderFrontStandardAboutPanel_ = lambda _s: (
            panel.setFrameOrigin_((-8000, -8000)), panel.orderBack_(None))
        target = flow._menu_actions_class().alloc().initWithApp_(_app())
        bar = flow._build_main_menu(target)
        about = bar.itemAtIndex_(0).submenu().itemAtIndex_(0)
        self.assertEqual((about.action(), about.target()), ("aboutPanel:", target))
        for _ in range(2):                          # and again when it is reopened
            with mock.patch.object(Cocoa, "NSApplication", mock.Mock(
                    sharedApplication=lambda: ns_app)):
                target.aboutPanel_(None)
            with mock.patch.object(flow, "_sync_activation_policy",
                                   return_value=None) as sync:
                _spin(0.05)
                sync.assert_not_called()
                panel.close()
                _spin(0.05)
            sync.assert_called_once_with()


# ---------------------------------------------------------------------------
# The recording pill
# ---------------------------------------------------------------------------
class PillTests(_CocoaCase):
    def setUp(self):
        super().setUp()
        self._dictations(500)

    def _dictations(self, n):
        flow.STATS_PATH.write_text(json.dumps({"dictations": n, "words": n * 9}))

    def _pill(self, **cfg):
        self.app = _app(**cfg)
        hud = flow._hud_controller_class().alloc().initWithApp_(self.app)
        hud._visible_frame = lambda: NSMakeRect(-8000, -8000, 1000, 800)
        self.said = []
        hud._announce = self.said.append
        hud._build()
        self.addCleanup(hud.dismiss)
        self.app._hud = hud
        return hud

    @staticmethod
    def _shown(hud):
        names = ("_lock", "_wave", "_hint", "_time", "_stop", "_spinner",
                 "_icon", "_label")
        return {n for n in names if not getattr(hud, n).isHidden()}

    def _assert_fits(self, hud):
        """Everything shown is inside the pill, whole, and nothing overlaps."""
        width, x = hud._panel.frame().size.width, 0.0
        for v in sorted((getattr(hud, n) for n in self._shown(hud)),
                        key=lambda v: v.frame().origin.x):
            f = v.frame()
            self.assertGreaterEqual(f.origin.x, x)
            if v.isKindOfClass_(AppKit.NSTextField):
                self.assertGreaterEqual(f.size.width + 0.5,
                                        v.intrinsicContentSize().width)
            x = f.origin.x + f.size.width
        self.assertLessEqual(x, width)

    # -- it is seen, and never in the way -------------------------------------
    def test_it_floats_above_everything_and_never_takes_the_keyboard(self):
        p = self._pill()._panel
        self.assertEqual(p.level(), AppKit.NSStatusWindowLevel)
        self.assertFalse(p.canBecomeKeyWindow() or p.canBecomeMainWindow())
        self.assertTrue(p.styleMask() & AppKit.NSWindowStyleMaskNonactivatingPanel)
        self.assertFalse(p.hidesOnDeactivate())
        self.assertFalse(p.canHide())     # else showing it un-hides the whole app
        for flag in (AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces,
                     AppKit.NSWindowCollectionBehaviorStationary,
                     AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary):
            self.assertTrue(p.collectionBehavior() & flag)

    def test_every_new_clip_restarts_the_clock_and_raises_the_pill(self):
        hud = self._pill()
        raised = []
        hud._present = lambda: raised.append(hud._state)
        before = (lambda: None, hud.showTranscribing,
                  lambda: (hud.showTranscribing(), hud.showNotice_("nothing")),
                  hud.hideHud)
        for setup in before:
            setup()
            raised.clear()
            hud._t0 -= 50
            hud.showListening()
            self.assertEqual(raised, ["listening"])
            self.assertEqual(hud._time.stringValue(), "0:00")
            self.assertLess(time.monotonic() - hud._t0, 1.0)
        t0 = hud._t0
        hud.showListening()                    # the same clip, announced again
        self.assertEqual(hud._t0, t0)

    def test_the_visibility_check_reports_a_covered_pill(self):
        hud = self._pill()
        hud.showListening()
        out = io.StringIO()
        with redirect_stdout(out):             # off screen counts as not visible
            hud.checkVisible_(None)
            self.assertEqual(out.getvalue(), "")      # perhaps only drawn late
            hud.checkVisible_(None)
        self.assertIn("HUD not visible after showing it", out.getvalue())
        self.assertTrue(hud._panel.isVisible())

    def test_a_pill_that_was_only_late_is_left_alone(self):
        # Ordering it out and in again fades it away for a quarter of a second.
        hud = self._pill()
        hud.showListening()
        panel, orders = hud._panel, []

        class Late:                            # visible from the second look on
            looks = 0

            def __getattr__(self, name):
                if name.startswith("order"):
                    orders.append(name)
                return getattr(panel, name)

            def occlusionState(self):
                self.looks += 1
                return AppKit.NSWindowOcclusionStateVisible * (self.looks > 1)

        hud._panel = Late()
        out = io.StringIO()
        with redirect_stdout(out):
            hud.checkVisible_(None)
            hud.checkVisible_(None)
        self.assertEqual((out.getvalue(), orders), ("", []))
        hud._panel = panel

    # -- listening ---------------------------------------------------------------
    def test_listening_and_transcribing_look_different(self):
        hud = self._pill()
        hud.showListening()
        self.assertEqual(self._shown(hud), {"_wave", "_time", "_stop"})
        self.assertGreaterEqual(hud._stop.frame().size.height, 24)
        self._assert_fits(hud)
        width = hud._panel.frame().size.width
        hud.showTranscribing()
        self.assertEqual(self._shown(hud), {"_spinner", "_label"})
        self.assertEqual(hud._panel.frame().size.width, width)     # no twitch
        self.assertIsNone(hud._wave_timer)
        self._assert_fits(hud)

    def test_stop_ends_the_capture(self):
        hud = self._pill()
        hud.showListening()
        hud._stop.performClick_(None)
        self.assertEqual(self.app.captures, [False])

    def test_the_clock_counts_down_before_the_limit(self):
        hud = self._pill()
        hud.showListening()
        hud._t0 = time.monotonic() - 109.5
        hud.tick_(None)
        self.assertEqual(hud._time.stringValue(), "1:49")
        hud._t0 = time.monotonic() - 111.5
        hud.tick_(None)
        self.assertEqual(hud._time.stringValue(), "0:09 left")
        self.assertEqual(hud._time.textColor(), AppKit.NSColor.systemOrangeColor())
        self._assert_fits(hud)
        hud.showTranscribing()
        hud.showListening()
        self.assertEqual(hud._time.stringValue(), "0:00")
        self.assertNotEqual(hud._time.textColor(), AppKit.NSColor.systemOrangeColor())

    def test_the_hint_is_for_the_first_ten_dictations(self):
        for n, mode, hint in ((9, "hold", "Release ⌥ to insert"),
                              (0, "toggle", "Tap ⌥ to stop"), (10, "hold", "")):
            self._dictations(n)
            hud = self._pill(mode=mode)
            hud.showListening()
            self.assertEqual(hud._hint.stringValue(), hint)
            self.assertEqual("_hint" in self._shown(hud), bool(hint))
        with mock.patch.object(flow, "load_usage_stats") as read:
            hud.showTranscribing()
            hud.showListening()
        read.assert_not_called()               # once past ten, never read again

    def test_a_long_key_name_still_fits(self):
        self._dictations(1)
        hud = self._pill(hotkey="vk:117")
        hud.showListening()
        self.assertEqual(hud._hint.stringValue(), "Release Forward Delete to insert")
        self._assert_fits(hud)

    def test_hands_free_shows_a_lock_until_the_clip_ends(self):
        hud = self._pill()
        self.app._hud_apply("🔴", "● Listening…")
        self.assertNotIn("_lock", self._shown(hud))
        self.app._locked = True
        self.app._hud_apply("🔴", "🔒 Locked — press ` to stop")
        self.assertIn("_lock", self._shown(hud))
        self.assertEqual(hud._hint.accessibilityLabel(), "Press ` or click Stop")
        self.assertEqual(hud._hint.stringValue(), "Press \ufffc or click Stop")  # a key
        self._assert_fits(hud)
        # An earlier clip finishing says "Listening" again; it is still locked.
        self.app._hud_apply("🔴", "● Listening…")
        self.assertIn("_lock", self._shown(hud))
        self.app._locked = False
        self.app._hud_apply("⏳", "● Transcribing…")
        self.app._hud_apply("🔴", "● Listening…")
        self.assertNotIn("_lock", self._shown(hud))

    def _heights(self, hud):
        """Every bar's height, left to right."""
        bars = sorted(hud._bars, key=lambda bar: bar.position().x)
        self.assertEqual(bars, hud._bars)
        return [round(bar.transform().m22, 4) for bar in bars]

    def test_the_wave_runs_from_left_to_right(self):
        hud = self._pill()
        hud.showListening()
        hud._stop_timers()
        quiet = self._heights(hud)
        self.app.recorder.level = 0.12                  # one syllable…
        hud.waveTick_(None)
        now = self._heights(hud)
        self.assertGreater(now[0], quiet[0])            # …comes in on the left
        self.assertEqual(now[1:], quiet[1:])
        self.app.recorder.level = 0.0
        crest = []
        for _ in range(len(quiet) - 1):
            hud.waveTick_(None)
            crest.append(hud._hist.index(max(hud._hist)))
        self.assertEqual(crest, list(range(1, len(quiet))))     # and travels right
        self.assertGreater(self._heights(hud)[-1], quiet[-1])
        for _ in range(12):
            hud.waveTick_(None)
        self.assertLess(max(hud._hist), 0.01)                   # its tail too

    def test_a_syllable_keeps_its_height_on_the_way(self):
        hud = self._pill()
        hud.showListening()
        hud._stop_timers()
        self.app.recorder.level = 0.12
        hud.waveTick_(None)
        self.app.recorder.level = 0.0
        seen = []
        for i in range(1, len(hud._bars) - 4):
            hud.waveTick_(None)
            seen.append(self._heights(hud)[i])
        self.assertEqual(len(set(seen[1:])), 1)

    def test_the_wave_has_peaks_and_dips_for_loud_and_soft_voices(self):
        voice = (.2, .9, 1.0, .6, .3, .7, .95, .5, .1, .8)      # one phrase
        for loudest in (0.3, 0.1, 0.05):
            env = peak = 0.0
            bars = []
            for v in voice * 4:
                env, peak = flow._voice_wave(v * loudest, env, peak)
                bars.append(env)
            bars = bars[10:]
            self.assertGreater(max(bars), 0.9)
            self.assertLess(min(bars), 0.35)
            self.assertLess(sum(b > 0.95 for b in bars) / len(bars), 0.4)  # no slab
        env = peak = 0.0
        for _ in range(100):                            # a quiet room stays flat
            env, peak = flow._voice_wave(0.0025, env, peak)
            self.assertLess(env, 0.05)

    def test_with_reduce_motion_the_bars_move_together(self):
        hud = self._pill()
        hud.showListening()
        hud._stop_timers()
        quiet = self._heights(hud)
        hud._still = True
        self.app.recorder.level = 0.12
        hud.waveTick_(None)
        loud = self._heights(hud)
        self.assertTrue(all(b > a for a, b in zip(quiet, loud)))
        self.assertEqual(loud, loud[::-1])

    # -- how it ended ---------------------------------------------------------
    def test_every_kind_the_app_sends_has_words(self):
        source = (ROOT / "flow.py").read_text(encoding="utf-8")
        kinds = set(re.findall(r'show_notice\("(\w+)"\)', source))
        self.assertEqual(kinds, set(flow._NOTICES))
        hud = self._pill()
        for kind, (_sym, _alarm, words) in flow._NOTICES.items():
            self.assertNotIn("'", words)
            hud.showNotice_(kind)
            self.assertEqual(hud._label.stringValue(), words)
            self.assertIsNotNone(hud._icon.image(), kind)
            self.assertEqual(self._shown(hud), {"_icon", "_label"})
            self._assert_fits(hud)
        self.assertEqual(self.said, [n[2] for n in flow._NOTICES.values()])

    def test_the_end_of_the_clip_does_not_take_its_notice_away(self):
        hud = self._pill()
        self.app._hud_apply("🔴")
        self.app._hud_apply("⏳")
        hud.showNotice_("nothing")
        self.app._hud_apply("🎙️")                     # the worker's last word
        self.assertEqual(hud._label.stringValue(), "Didn’t catch that. Try again")
        self.assertTrue(hud._panel.isVisible())
        self.assertIsNone(hud._fade_timer)
        hud.noticeOver_(None)
        _spin(0.5)
        self.assertFalse(hud._panel.isVisible())

    def test_a_notice_needs_no_pill_and_goes_by_itself(self):
        hud = self._pill()
        with mock.patch.object(flow, "_NOTICE_SECONDS", 0.1):
            hud.showNotice_("nomic")
        self.assertTrue(hud._panel.isVisible())
        _spin(0.6, "NSEventTrackingRunLoopMode")        # also while a menu is open
        self.assertFalse(hud._panel.isVisible())
        self.assertEqual(hud._state, "hidden")

    def test_a_recording_replaces_a_notice_at_once(self):
        hud = self._pill()
        with mock.patch.object(flow, "_NOTICE_SECONDS", 0.1):
            hud.showNotice_("nothing")
        hud.showListening()
        self.assertEqual(self._shown(hud), {"_wave", "_time", "_stop"})
        _spin(0.4)                                      # its timer changes nothing
        self.assertEqual(hud._state, "listening")
        self.assertTrue(hud._panel.isVisible())

    def test_a_notice_never_interrupts_a_recording(self):
        hud = self._pill()
        hud.showListening()
        said = list(self.said)
        for kind in flow._NOTICES:
            hud.showNotice_(kind)
            self.assertEqual(hud._state, "listening")
        self.assertEqual(self.said, said)

    def _second_clip(self, hud, during=(), after=(), then=()):
        """One clip's outcome (`during`) comes in while the next one is recorded;
        `after` is that next clip's own. Returns the notice then on the pill."""
        apply = self.app._hud_apply
        apply("🔴")
        apply("⏳")
        apply("🔴")                                   # the next one, already
        for kind in during:
            hud.showNotice_(kind)
        apply("🔴")                                   # the first is done; still recording
        self.assertEqual(hud._state, "listening")
        apply("⏳")
        self.assertEqual(hud._state, "transcribing")   # not in the way here either
        for kind in after:
            hud.showNotice_(kind)
        apply("🎙️")
        return hud._label.stringValue() if hud._state == "notice" else None

    def test_where_the_words_went_is_said_after_the_recording(self):
        words = {k: v[2] for k, v in flow._NOTICES.items()}
        for during, after, shown in (
                (["copied"], [], "copied"), (["error"], [], "error"),
                (["copied", "error"], [], "error"),         # the newer of two
                (["copied"], ["nothing"], "copied"),        # it matters more
                (["copied"], ["undone"], "undone"),         # the next clip's own
                (["nothing"], [], None), (["undone"], [], None)):
            hud = self._pill()
            self.assertEqual(self._second_clip(hud, during, after),
                             words.get(shown), (during, after))
            hud.noticeOver_(None)                           # once, not twice
            self.assertEqual(hud._state, "hidden")
            self.assertIsNone(hud._held)
            self.app._hud_apply("🔴")
            self.app._hud_apply("🎙️")
            self.assertEqual(hud._state, "hidden")

    def test_a_held_notice_waits_for_a_third_recording_too(self):
        hud = self._pill()
        self.app._hud_apply("🔴")
        hud.showNotice_("copied")
        self.app._hud_apply("⏳")
        self.app._hud_apply("🔴")
        self.assertEqual(hud._state, "listening")
        self.app._hud_apply("🎙️")                     # a tap: nothing to transcribe
        self.assertEqual(hud._label.stringValue(), "Copied. Press ⌘V to paste")

    def test_a_held_notice_is_dropped_when_it_is_no_longer_true(self):
        # The next paste took the clipboard, and nothing puts the words back.
        hud = self._pill(restore_clipboard=False)
        self.assertIsNone(self._second_clip(hud, ["copied"]))
        hud = self._pill(restore_clipboard=False, insert_method="type")
        self.assertIsNotNone(self._second_clip(hud, ["copied"]))
        hud = self._pill()
        hud.showListening()
        hud.showNotice_("copied")
        hud.dismiss()                                   # switched off in Settings
        hud.hideHud()
        self.assertEqual(hud._state, "hidden")

    def test_a_clip_still_waiting_comes_back_after_the_notice(self):
        hud = self._pill()
        hud.showTranscribing()
        hud.showNotice_("nothing")
        hud.showTranscribing()                          # the next clip's status
        self.assertEqual(hud._state, "notice")
        hud.noticeOver_(None)
        self.assertEqual(self._shown(hud), {"_spinner", "_label"})
        self.assertEqual(hud._label.stringValue(), "Transcribing…")
        self.assertIsNone(hud._fade_timer)

    def test_a_recording_during_the_fade_is_fully_visible(self):
        hud = self._pill()
        hud.showTranscribing()
        hud.hideHud()
        _spin(0.1)
        self.assertLess(hud._panel.alphaValue(), 1.0)
        hud.showListening()
        self.assertEqual(hud._panel.alphaValue(), 1.0)
        _spin(0.4)
        self.assertEqual(hud._panel.alphaValue(), 1.0)
        self.assertTrue(hud._panel.isVisible())

    def test_switching_the_pill_off_removes_it_at_once(self):
        hud = self._pill()
        hud.showNotice_("copied")
        self.app.cfg["show_hud"] = False
        self.app._hud_apply("🎙️")
        self.assertFalse(hud._panel.isVisible())

    def test_accessibility_settings_are_read_on_each_showing(self):
        hud = self._pill()
        ws = mock.Mock()
        ws.accessibilityDisplayShouldReduceTransparency.return_value = True
        ws.accessibilityDisplayShouldIncreaseContrast.return_value = False
        ws.accessibilityDisplayShouldReduceMotion.return_value = True

        def wash():
            return AppKit.NSColor.colorWithCGColor_(
                hud._ui.layer().backgroundColor()).alphaComponent()
        hud.showListening()
        self.assertLess(wash(), 1.0)
        hud.showTranscribing()
        with mock.patch.object(AppKit, "NSWorkspace",
                               mock.Mock(sharedWorkspace=lambda: ws)):
            hud.showListening()
        self.assertEqual(wash(), 1.0)
        self.assertTrue(hud._still)


if __name__ == "__main__":
    unittest.main()

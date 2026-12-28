"""The Welcome window: the guided permission step, the try-it field and the restart.

Real controllers, never shown. Every permission is faked, the paste goes through a
private pasteboard, and System Settings, the microphone prompt and the relaunch are
patched out. Skipped where Cocoa is unavailable.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    import ApplicationServices
    import AVFoundation
    import Quartz
    from Cocoa import NSApplication, NSPasteboard
    HAVE_COCOA = True
except Exception:  # noqa: BLE001
    HAVE_COCOA = False


class _Recorder:
    recording = False

    def current_level(self):
        return 0.1


class _App:
    def __init__(self, **cfg):
        self.cfg = {**flow.DEFAULT_CONFIG, **cfg}
        self.hotkey_name = self.cfg["hotkey"]
        self.recorder = _Recorder()
        self._tap_ok = True
        self._last_glyph = "🎙️"
        self.restarts = 0
        self.retries = 0
        self._menu_target = types.SimpleNamespace(restart_=self._restart)

    def _restart(self, _sender):
        self.restarts += 1

    def _perform_wake_recovery(self, reason, *, runtime):
        self.retries += 1


@unittest.skipUnless(HAVE_COCOA, "needs AppKit")
class _OnboardingCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        NSApplication.sharedApplication().setActivationPolicy_(2)  # no Dock icon

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.on = {"mic": 3, "ax": True, "input": True}     # ax "some": Choose Apps (27.3)
        self.said = []
        mic = mock.Mock()
        mic.authorizationStatusForMediaType_.side_effect = lambda _m: self.on["mic"]
        for patch in (
                mock.patch.object(flow, "CONFIG_DIR", home),
                mock.patch.object(flow, "CONFIG_PATH", home / "config.json"),
                mock.patch.object(AVFoundation, "AVCaptureDevice", mic),
                mock.patch.object(ApplicationServices, "AXIsProcessTrusted",
                                  lambda: bool(self.on["ax"])),
                mock.patch.object(ApplicationServices, "AXIsProcessTrustedWithOptions",
                                  lambda _options: self.on["ax"] is True),
                mock.patch.object(Quartz, "CGPreflightListenEventAccess",
                                  lambda: self.on["input"])):
            patch.start()
            self.addCleanup(patch.stop)
        for name, target in (("popen", (flow.subprocess, "Popen")),
                             ("prompt", (flow, "_prompt_permission")),
                             ("ask_mic", (flow, "ensure_microphone_access"))):
            patch = mock.patch.object(*target)
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)

    def _ctrl(self, step=0, **cfg):
        app = _App(**cfg)
        ctrl = flow._onboarding_controller_class().alloc().initWithApp_(app)
        ctrl._announce = self.said.append             # what VoiceOver would say
        self.addCleanup(ctrl._win.close)
        self.addCleanup(ctrl._run_timer, None)
        ctrl._step = step
        ctrl._apply_step()
        return ctrl, app

    @staticmethod
    def _states(ctrl):
        return [ctrl._perm_rows[k]["state"][0] for k in ("mic", "ax", "input")]


class PermissionStepTests(_OnboardingCase):
    def test_one_at_a_time_and_the_next_one_opens_by_itself(self):
        self.on.update(mic=0, ax=False, input=False)
        ctrl, _app = self._ctrl(step=1)
        self.assertEqual(self._states(ctrl), ["current", "waiting", "waiting"])
        self.assertFalse(ctrl._primary.isEnabled())
        self.assertFalse(ctrl._later.isHidden())
        self.assertTrue(ctrl._perm_rows["ax"]["buttons"].isHidden())
        self.assertEqual(self.said, [])               # nothing has changed yet
        self.on["mic"] = 3
        ctrl.tick_(None)
        self.assertEqual(self._states(ctrl), ["on", "current", "waiting"])
        self.assertEqual(self.said, [f"Microphone is on. Next: {flow._typing_permission()}."])
        self.on.update(ax=True, input=True)
        ctrl.tick_(None)
        self.assertEqual(self._states(ctrl), ["on"] * 3)
        self.assertIn(f"{flow._typing_permission()} and Input Monitoring are on.", self.said[-1])
        self.assertTrue(ctrl._primary.isEnabled())
        self.assertTrue(ctrl._later.isHidden())

    def test_already_on_continues_straight_away(self):
        ctrl, _app = self._ctrl(step=1)
        self.assertEqual(str(ctrl._perm_head.stringValue()), "Permissions are on")
        self.assertTrue(ctrl._primary.isEnabled())
        self.assertEqual(str(ctrl._primary.keyEquivalent()), "\r")
        self.assertIsNone(ctrl._timer)                # nothing to wait for
        self.assertEqual(self.said, [])

    def test_return_belongs_to_the_current_permission(self):
        self.on.update(ax=False, input=False)
        ctrl, _app = self._ctrl(step=1)
        keys = {k: str(r["button"].keyEquivalent()) for k, r in ctrl._perm_rows.items()}
        self.assertEqual(keys, {"mic": "", "ax": "\r", "input": ""})
        self.assertEqual(str(ctrl._primary.keyEquivalent()), "")

    def test_microphone_asks_once_then_leads_to_system_settings(self):
        self.on.update(mic=0, ax=False, input=False)
        ctrl, _app = self._ctrl(step=1)
        button = ctrl._perm_rows["mic"]["button"]
        self.assertEqual(str(button.title()), "Turn On…")  # never "Allow" (Apple)
        ctrl.permClicked_(button)
        deadline = time.monotonic() + 2
        while not self.ask_mic.called and time.monotonic() < deadline:
            time.sleep(0.01)
        self.ask_mic.assert_called_once_with()
        self.popen.assert_not_called()
        self.on["mic"] = 2                            # "Don't Allow"
        ctrl.tick_(None)
        self.assertEqual(str(button.title()), "Open System Settings")
        ctrl.permClicked_(button)
        self.assertIn("Privacy_Microphone", self.popen.call_args[0][0][-1])
        self.ask_mic.assert_called_once_with()

    def test_the_other_two_are_listed_then_opened(self):
        self.on.update(ax=False, input=False)
        ctrl, _app = self._ctrl(step=1)
        ctrl.permClicked_(ctrl._perm_rows["ax"]["button"])
        self.prompt.assert_called_once_with("ax")     # or the list has no früt Flow
        self.assertIn("Privacy_Accessibility", self.popen.call_args[0][0][-1])

    def test_coming_back_refreshes_and_offers_the_restart_if_still_off(self):
        self.on.update(ax=False, input=False)
        ctrl, app = self._ctrl(step=1)
        row = ctrl._perm_rows["ax"]
        self.assertTrue(row["restart"].isHidden())
        ctrl.permClicked_(row["button"])
        ctrl.windowDidBecomeKey_(None)
        self.assertFalse(row["restart"].isHidden())
        ctrl.restartClicked_(None)
        self.assertEqual(app.restarts, 1)
        self.on["ax"] = True
        ctrl.windowDidBecomeKey_(None)                # no tick needed
        self.assertEqual(self._states(ctrl), ["on", "on", "current"])

    def test_lost_permission_opens_here_with_advice_for_a_long_time_user(self):
        self.on["ax"] = False
        patch = mock.patch.object(flow, "_macos_version", return_value=(26, 4))
        patch.start()
        self.addCleanup(patch.stop)
        ctrl, app = self._ctrl()
        ctrl._start_over(1)                           # what show(step=1) does
        self.assertFalse(ctrl._pages[1].isHidden())
        self.assertEqual(str(ctrl._perm_head.stringValue()), "One permission is off")
        row = ctrl._perm_rows["ax"]
        self.assertIn("turn it off and on again", str(row["how"].stringValue()))
        self.assertFalse(row["restart"].isHidden())   # no trip needed first
        ctrl._start_over()                            # the first-run wording again
        ctrl.primaryClicked_(None)
        self.assertEqual(str(ctrl._perm_head.stringValue()), "Turn on three permissions")
        self.assertTrue(row["restart"].isHidden())
        with mock.patch.object(flow, "_macos_version", return_value=(27, 3)):
            ctrl, _app = self._ctrl()                 # no switch there: out, and in again
            ctrl._start_over(1)
        self.assertTrue(str(ctrl._perm_rows["ax"]["how"].stringValue()).startswith(
            "If früt Flow is in the list, select it and click"))

    def test_headline_stays_put_while_the_cards_change(self):
        self.on.update(mic=0, ax=False, input=False)
        ctrl, _app = self._ctrl(step=1)

        def top():
            ctrl._win.contentView().layoutSubtreeIfNeeded()
            head = ctrl._perm_head
            return head.convertPoint_toView_((0, 0), None).y
        tops = [top()]
        self.on["mic"] = 3
        ctrl.tick_(None)
        tops.append(top())
        ctrl.permClicked_(ctrl._perm_rows["ax"]["button"])
        ctrl.windowDidBecomeKey_(None)                # "It's still off"
        tops.append(top())
        self.on.update(ax=True, input=True)
        ctrl.tick_(None)
        tops.append(top())
        self.assertEqual(len(set(tops)), 1, tops)


    def test_the_window_keeps_its_size(self):
        self.on.update(ax=False, input=False)
        ctrl, _app = self._ctrl()

        def height():
            ctrl._win.contentView().layoutSubtreeIfNeeded()
            ctrl._win.layoutIfNeeded()
            return ctrl._win.frame().size.height
        heights = [height()]
        ctrl._start_over(1)                           # the longest advice
        heights.append(height())
        ctrl.laterClicked_(None)
        heights.append(height())
        self.assertEqual(heights, [600.0] * 3)


def settings_info(key):
    """What the info button beside a setting shows."""
    app = types.SimpleNamespace(cfg=dict(flow.DEFAULT_CONFIG), transcriber=None)
    ctrl = flow._settings_controller_class().alloc().initWithApp_(app)
    return " ".join(str(v.stringValue()) for v in ctrl._info_view(key).subviews()
                    if v.respondsToSelector_("stringValue"))


@unittest.skipUnless(HAVE_COCOA, "needs AppKit")
class RenamedPermissionTests(unittest.TestCase):
    """Apple renamed the right to type in macOS 27 and again in 27.3, where früt Flow has to
    be added to the list, and with the button macOS suggests ("Choose Apps") can't type."""

    # The window's class is made once per process, for the macOS it runs on.
    CODE = """if True:
        import json, sys
        sys.path.insert(0, sys.argv[1])
        from tests import test_ui_onboarding as t
        t.flow._macos_version = lambda: tuple(json.loads(sys.argv[2]))
        t._OnboardingCase.setUpClass()
        case = t._OnboardingCase()
        case.setUp()
        case.on["ax"] = False
        ctrl, _app = case._ctrl(step=1)
        row = ctrl._perm_rows["ax"]
        how = [str(row["how"].stringValue())]
        for change in ("back", "some", True):
            if change == "back":
                ctrl._back_from.add("ax")
            else:
                case.on["ax"] = change
            ctrl._refresh_perms()
            how.append(str(row["how"].stringValue()) if not row["how"].isHidden() else "done")
        case.on["input"] = False
        ctrl._refresh_perms()
        print(json.dumps([str(row["name"].stringValue()), how,
                          ctrl._done_copy("hold", "Option", False)[2],
                          str(ctrl._perm_rows["input"]["how"].stringValue()),
                          t.settings_info("ax")]))
        case.doCleanups()
    """

    def _texts(self, *version):
        done = subprocess.run([sys.executable, "-c", self.CODE, str(ROOT), json.dumps(version)],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[-1])

    def test_before_27_3_it_is_a_switch_in_a_list(self):
        for version, want in (((26, 4), "Accessibility"),
                              ((27, 2), "Device Control and Data Access")):
            name, (first, back, _some, done), note, other, info = self._texts(*version)
            self.assertIn(want, info)
            self.assertNotIn("Click +", info)
            self.assertEqual(name, want)
            for text in (first, other):
                self.assertIn("Turn on früt Flow in the list", text)
            self.assertIn("turn it off and on again", back)
            self.assertEqual(done, "done")
            self.assertIn(f"Until {want} is on", note)

    def test_from_27_3_on_it_has_to_be_added(self):
        name, (first, back, some, done), note, other, info = self._texts(27, 3)
        self.assertIn(name, info)                                        # in Settings
        self.assertIn("Then click Override System Protections", info)
        self.assertIn("With Choose Apps it can’t type", info)
        self.assertIn("Turn on früt Flow in the list", other)            # Input Monitoring
        self.assertEqual(name, "System & App Protection Override")
        self.assertIn("Click + and choose früt Flow", first)
        self.assertIn("click every OK, then Allow", first)
        for text in (first, back):
            self.assertIn("Override System Protections, not Choose Apps", text)
        self.assertTrue(back.startswith("It’s still off. If früt Flow is in the list"), back)
        self.assertIn("can’t type with Choose Apps", some)               # that was chosen
        for text in (back, some):        # what is in the list can't be added a second time
            self.assertIn("select it", text.lower())
            self.assertLess(text.index("−"), text.index("+"))
        self.assertEqual(done, "done")                                   # and put it right
        self.assertIn("Until System & App Protection Override is on", note)


class ClosingTests(_OnboardingCase):
    def _wait_for_the_question(self):
        deadline = time.monotonic() + 2
        while not self.ask_mic.called and time.monotonic() < deadline:
            time.sleep(0.01)

    def test_closing_asks_for_a_microphone_macos_never_asked_about(self):
        self.on.update(mic=0, ax=False, input=False)
        ctrl, _app = self._ctrl(step=1)
        ctrl.laterClicked_(None)
        self.ask_mic.assert_not_called()
        for _ in range(2):                            # closed, reopened, closed
            self.assertTrue(ctrl.windowShouldClose_(None))
        self._wait_for_the_question()
        time.sleep(0.05)
        self.ask_mic.assert_called_once_with()

    def test_closing_does_not_ask_twice_or_when_answered(self):
        self.on["mic"] = 0
        ctrl, _app = self._ctrl(step=1)
        ctrl.permClicked_(ctrl._perm_rows["mic"]["button"])
        self._wait_for_the_question()
        ctrl.windowShouldClose_(None)                 # the question is still up
        for status in (2, 3):
            self.on["mic"] = status
            other, _app = self._ctrl(step=1)
            other.windowShouldClose_(None)
        time.sleep(0.05)
        self.ask_mic.assert_called_once_with()

    def test_quitting_leaves_the_setup_marked_and_closing_does_not(self):
        self.on.update(ax=False, input=False)
        ctrl, _app = self._ctrl(step=1)
        self.assertFalse(flow._setup_cut_short())
        ctrl.permClicked_(ctrl._perm_rows["ax"]["button"])
        self.assertTrue(flow._setup_cut_short())
        ctrl.windowWillClose_(None)                   # all that quitting sends
        self.assertTrue(flow._setup_cut_short())
        ctrl.windowShouldClose_(None)
        self.assertFalse(flow._setup_cut_short())


class LaunchTests(_OnboardingCase):
    def _launch(self, done, missing):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = {**flow.DEFAULT_CONFIG, "onboarding_done": done}
        with mock.patch.object(flow.FlowApp, "_needs_onboarding_permissions",
                               lambda _self: missing):
            return app._onboarding_step_at_launch(), app.cfg["onboarding_done"]

    def test_first_launch_opens_only_if_something_is_missing(self):
        self.assertEqual(self._launch(done=False, missing=True), (0, True))
        self.assertEqual(self._launch(done=False, missing=False), (None, True))
        self.assertEqual(self._launch(done=True, missing=True), (None, True))

    def test_quit_and_reopen_carries_on_once(self):
        flow._mark_setup_cut_short(True)
        self.assertEqual(self._launch(done=True, missing=False)[0], 2)   # try it
        self.assertIsNone(self._launch(done=True, missing=False)[0])     # no loop
        flow._mark_setup_cut_short(True)
        self.assertEqual(self._launch(done=True, missing=True)[0], 0)


class OwnWindowTests(unittest.TestCase):
    """macOS answers an Accessibility read of our own window on the calling thread,
    so a worker asking for it would run AppKit off the main thread."""

    def _focused(self, pid):
        ax = types.SimpleNamespace(
            AXUIElementCreateSystemWide=lambda: "system",
            AXUIElementCopyAttributeValue=mock.Mock(return_value=(0, "EL")),
            kAXFocusedUIElementAttribute="AXFocusedUIElement")
        with mock.patch.dict(sys.modules, {"ApplicationServices": ax}), \
                mock.patch.object(flow, "_ax_trusted", return_value=True), \
                mock.patch.object(flow, "_focused_app_info",
                                  return_value=("App", "an.app", pid)):
            return flow._ax_focused_element(), ax.AXUIElementCopyAttributeValue

    def test_our_own_focus_is_never_read(self):
        el, read = self._focused(flow.os.getpid())
        self.assertIsNone(el)
        read.assert_not_called()
        self.assertEqual(self._focused(4242)[0], "EL")

    def test_nothing_is_armed_after_dictating_into_our_own_window(self):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = dict(flow.DEFAULT_CONFIG)
        app._state_lock = threading.RLock()
        app._undo_stack, app._pending_learn = [], None
        with mock.patch.object(flow, "_ax_trusted", return_value=True), \
                mock.patch.object(flow, "_focused_app_name", return_value="früt Flow"), \
                mock.patch.object(flow, "_focused_app_info",
                                  return_value=("früt Flow", None, flow.os.getpid())):
            app._remember_insertion(" Hello.")
            app._arm_edit_learning("Hello.")
        self.assertEqual(app._undo_stack, [(" Hello.", "früt Flow", None)])
        self.assertIsNone(app._pending_learn)         # so learn_from_edit never runs


class StepAndTimerTests(_OnboardingCase):
    def test_timer_only_while_something_is_awaited(self):
        self.on.update(ax=False, input=False)
        ctrl, _app = self._ctrl()
        self.assertIsNone(ctrl._timer)
        ctrl.primaryClicked_(None)
        self.assertEqual(ctrl._timer_dt, 1.0)
        self.on.update(ax=True, input=True)
        ctrl.tick_(None)
        self.assertIsNone(ctrl._timer)
        ctrl.primaryClicked_(None)
        self.assertIsNotNone(ctrl._timer)             # following the live voice
        timer = ctrl._timer
        ctrl.windowWillClose_(None)
        self.assertIsNone(ctrl._timer)
        self.assertFalse(timer.isValid())

    def test_opens_on_the_first_step_with_an_empty_field(self):
        ctrl, _app = self._ctrl(step=2)
        ctrl._tv.setString_("left over")
        ctrl._worked = True
        ctrl._start_over()                            # what show() does
        self.assertEqual(ctrl._step, 0)
        self.assertFalse(ctrl._pages[0].isHidden())
        self.assertEqual(str(ctrl._tv.string()), "")
        self.assertFalse(ctrl._worked)


class TryItTests(_OnboardingCase):
    def _dictate(self, ctrl, app, text=None):
        app._last_glyph = "🔴"
        ctrl.tick_(None)
        app._last_glyph = "⏳"
        ctrl.tick_(None)
        if text is not None:
            ctrl._tv.insertText_replacementRange_(text, (0, 0))

    def _line(self, ctrl):
        return str(ctrl._state_text.stringValue())

    def test_the_field_is_real_and_takes_a_paste(self):
        ctrl, app = self._ctrl(step=2)
        self.assertTrue(ctrl._tv.isEditable())
        self.assertIs(ctrl._win.firstResponder(), ctrl._tv)
        pb = NSPasteboard.pasteboardWithUniqueName()  # never the general one
        self.addCleanup(pb.releaseGlobally)
        pb.declareTypes_owner_(["public.utf8-plain-text"], None)
        pb.setString_forType_(" Lunch on Friday.", "public.utf8-plain-text")
        self._dictate(ctrl, app)
        self.assertTrue(ctrl._tv.readSelectionFromPasteboard_(pb))
        ctrl._tv.didChangeText()
        self.assertEqual(str(ctrl._tv.string()), " Lunch on Friday.")
        self.assertTrue(ctrl._worked)

    def test_live_line_then_success_said_once(self):
        ctrl, app = self._ctrl(step=2)
        self.assertEqual(self._line(ctrl), "")
        app._last_glyph = "🔴"
        ctrl.tick_(None)
        self.assertEqual(self._line(ctrl), "Listening…")
        self.assertFalse(ctrl._meter.isHidden())
        ctrl._meter.levels = (0.0,) * len(ctrl._meter.levels)
        ctrl._meter.push(0.12)                  # comes in on the left, like the pill
        self.assertGreater(ctrl._meter.levels[0], 0.9)
        self.assertEqual(max(ctrl._meter.levels[1:]), 0.0)
        app._last_glyph = "⏳"
        ctrl.tick_(None)
        self.assertEqual(self._line(ctrl), "Transcribing…")
        self.assertTrue(ctrl._meter.isHidden())
        # The text lands while the app still says it is transcribing.
        ctrl._tv.insertText_replacementRange_(" Hello there.", (0, 0))
        self.assertEqual(self._line(ctrl), "That’s it. It works in any app.")
        app._last_glyph = "🎙️"
        ctrl.tick_(None)
        self.assertEqual(self.said, ["That’s it. It works in any app."])

    def test_typing_by_hand_is_not_success(self):
        ctrl, _app = self._ctrl(step=2)
        ctrl._tv.insertText_replacementRange_("typed", (0, 0))
        self.assertFalse(ctrl._worked)
        self.assertTrue(ctrl._hint.isHidden())

    def test_a_tap_on_a_key_you_should_hold_is_explained(self):
        ctrl, app = self._ctrl(step=2)
        self._dictate(ctrl, app)
        app._last_glyph = "🎙️"
        ctrl.tick_(None)
        ctrl._ended -= 1.0
        ctrl.tick_(None)
        self.assertIn("Keep the key down", self._line(ctrl))

    def test_copied_text_is_success_once_pasted(self):
        self.on["ax"] = False
        ctrl, app = self._ctrl(step=2)
        self.assertEqual(ctrl._try_mode, "try")
        self._dictate(ctrl, app)
        real, ctrl._win = ctrl._win, types.SimpleNamespace(isVisible=lambda: True)
        ctrl.note_outcome("copied")
        ctrl._win = real
        app._last_glyph = "🎙️"
        ctrl.tick_(None)
        self.assertIn("⌘V", self._line(ctrl))
        ctrl._tv.insertText_replacementRange_(" Pasted.", (0, 0))
        self.assertTrue(ctrl._worked)
        self.assertIn(flow._typing_permission(), self._line(ctrl))   # not "in any app" yet

    def test_the_app_passes_its_notices_on(self):
        ctrl, app = self._ctrl(step=2, show_hud=False)
        app._onboarding_ctrl = ctrl
        real, ctrl._win = ctrl._win, types.SimpleNamespace(isVisible=lambda: True)
        target = flow._menu_actions_class().alloc().initWithApp_(app)
        target.applyNotice_("silent")
        self.assertIn("No sound from the microphone", self._line(ctrl))
        ctrl._forget_try()
        ctrl._win = types.SimpleNamespace(isVisible=lambda: False)
        target.applyNotice_("silent")                 # closed: nobody is trying it
        self.assertIsNone(ctrl._outcome)
        ctrl._win = real

    def test_restart_only_when_the_key_is_refused_despite_the_permissions(self):
        ctrl, app = self._ctrl()
        on = {"mic": True, "ax": True, "input": True}
        self.assertEqual(ctrl._try_mode_for(on, True), "try")
        self.assertEqual(ctrl._try_mode_for(on, False), "restart")
        self.assertEqual(ctrl._try_mode_for({**on, "ax": False}, True), "try")
        self.assertEqual(ctrl._try_mode_for({**on, "input": False}, False), "later")
        self.assertEqual(ctrl._try_mode_for({**on, "mic": False}, True), "later")
        app._tap_ok = False
        ctrl._step = 2
        ctrl._apply_step()
        self.assertEqual(app.retries, 1)              # macOS is asked again first
        self.assertEqual(str(ctrl._primary.title()), "Restart früt Flow")
        self.assertTrue(ctrl._field.isHidden())
        ctrl.primaryClicked_(None)
        self.assertEqual(app.restarts, 1)
        app._tap_ok = True                            # the key came back by itself
        ctrl.tick_(None)
        self.assertEqual(str(ctrl._primary.title()), "Done")
        self.assertFalse(ctrl._field.isHidden())

    def test_set_up_later_names_what_is_missing(self):
        self.on.update(mic=2, input=False)
        ctrl, app = self._ctrl(step=1)
        app._tap_ok = False
        ctrl.laterClicked_(None)
        self.assertEqual(ctrl._try_mode, "later")
        self.assertIn("Microphone and Input Monitoring are on",
                      str(ctrl._done_note.stringValue()))
        self.assertEqual(str(ctrl._primary.title()), "Done")

    def test_keycap_and_where_to_find_it(self):
        ctrl, app = self._ctrl(step=2, hotkey="cmd_l")
        self.assertEqual((ctrl._key.glyph, ctrl._key.word), ("⌘", "command"))
        self.assertEqual(str(ctrl._key_place.stringValue()), "Left of the space bar")
        app.hotkey_name = "vk:105"
        ctrl.windowDidBecomeKey_(None)
        self.assertEqual((ctrl._key.glyph, ctrl._key.word), ("", "F13"))
        self.assertTrue(ctrl._key_place.isHidden())
        self.assertEqual(flow._hotkey_place("shift_r"),
                         "On the right side of the keyboard")

    def test_tab_leaves_the_field_and_option_return_does_not(self):
        ctrl, _app = self._ctrl(step=2)
        for sel in ("insertTab:", "insertBacktab:", "cancelOperation:"):
            self.assertTrue(ctrl.textView_doCommandBySelector_(ctrl._tv, sel))
        self.assertFalse(ctrl.textView_doCommandBySelector_(
            ctrl._tv, "insertNewlineIgnoringFieldEditor:"))     # ⌥Return: a new line
        self.assertEqual(str(ctrl._tv.string()), "")


if __name__ == "__main__":
    unittest.main()

"""Live Windows tests: the real clipboard, keyboard hook, SendInput and UI
Automation, against Notepad. Run on the CI's interactive Windows desktop (and
on a dev PC); skipped on other systems.

These touch the session's clipboard and focus, so they restore the clipboard
they found and close the Notepad they open.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

WIN = Path(__file__).resolve().parents[1]
if str(WIN) not in sys.path:
    sys.path.insert(0, str(WIN))

ON_WINDOWS = sys.platform == "win32"

if ON_WINDOWS:
    import frutflow_win  # noqa: F401
    import flow
    from frutflow_win import platform_bind, uia, winplat
    platform_bind.install()
    # Never write the real ~/.flowdictate (voice undo edits history).
    _TMP = Path(tempfile.mkdtemp(prefix="frutflow-live-"))
    for _name in ("CONFIG_PATH", "HISTORY_PATH", "STATS_PATH", "CORRECTIONS_PATH",
                  "CORRECTION_EXAMPLES_PATH", "VOCAB_PATH"):
        setattr(flow, _name, _TMP / getattr(flow, _name).name)
    flow.CONFIG_DIR = _TMP


def wait_for(pred, timeout=8.0, step=0.1):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            v = pred()
        except Exception:  # noqa: BLE001
            v = None
        if v:
            return v
        time.sleep(step)
    return None


@unittest.skipUnless(ON_WINDOWS, "Windows only")
class Clipboard(unittest.TestCase):

    def setUp(self):
        self._saved = winplat.clip_snapshot()

    def tearDown(self):
        if self._saved:
            winplat.clip_restore(self._saved)

    def test_unicode_round_trip_and_sequence(self):
        before = winplat.clip_sequence()
        seq = winplat.clip_set_text("früt Flow — 👍 line1\nline2")
        self.assertGreater(seq, before)
        self.assertEqual(winplat.clip_get_text(), "früt Flow — 👍 line1\nline2")

    def test_transient_text_is_kept_out_of_clipboard_history(self):
        winplat.clip_set_text("transient", transient=True)
        fmt = winplat._private_format("CanIncludeInClipboardHistory")
        self.assertTrue(ctypes.windll.user32.IsClipboardFormatAvailable(fmt))
        winplat.clip_set_text("kept", transient=False)
        self.assertFalse(ctypes.windll.user32.IsClipboardFormatAvailable(fmt))

    def test_snapshot_restores_every_format(self):
        html_fmt = winplat._private_format("HTML Format")
        with winplat._OpenClipboard():
            ctypes.windll.user32.EmptyClipboard()
            for fmt, data in ((winplat.CF_UNICODETEXT, "rich copy".encode("utf-16-le") + b"\0\0"),
                              (html_fmt, b"Version:0.9\r\n<b>rich</b> copy\0")):
                h = winplat._hglobal_from_bytes(data)
                winplat.user32.SetClipboardData(fmt, h)
        snap = winplat.clip_snapshot()
        winplat.clip_set_text("dictation")
        winplat.clip_restore(snap)
        self.assertEqual(winplat.clip_get_text(), "rich copy")
        self.assertTrue(ctypes.windll.user32.IsClipboardFormatAvailable(html_fmt))


@unittest.skipUnless(ON_WINDOWS, "Windows only")
class KeyboardHook(unittest.TestCase):

    def test_hook_sees_injected_keys_and_tags_ours(self):
        seen = []
        hook = winplat.KeyboardHook(lambda ev: seen.append(ev) or False)
        self.assertTrue(hook.start(), hook.error)
        try:
            vk = 0x7C   # F13: exists, does nothing
            plain = winplat._key_input(vk)
            plain.ki.dwExtraInfo = 0
            plain_up = winplat._key_input(vk, up=True)
            plain_up.ki.dwExtraInfo = 0
            winplat._send([plain, plain_up])
            winplat._send([winplat._key_input(vk), winplat._key_input(vk, up=True)])
            self.assertTrue(wait_for(lambda: len([e for e in seen if e.vk == vk]) >= 4, 3))
            evs = [e for e in seen if e.vk == vk]
            self.assertEqual([e.down for e in evs[:2]], [True, False])
            self.assertTrue(all(e.injected for e in evs))
            self.assertEqual([e.ours for e in evs], [False, False, True, True])
        finally:
            hook.stop()


@unittest.skipUnless(ON_WINDOWS, "Windows only")
class NotepadRoundTrip(unittest.TestCase):
    """Paste, type, backspace and read back through UI Automation — the
    same calls a dictation makes — in a real Notepad."""

    @classmethod
    def setUpClass(cls):
        cls._saved = winplat.clip_snapshot()
        cls.tmp = Path(tempfile.mkdtemp()) / "frutflow-test.txt"
        cls.tmp.write_text("", encoding="utf-8")
        cls.proc = subprocess.Popen(["notepad.exe", str(cls.tmp)])
        app = wait_for(lambda: (lambda a: a if a and "notepad" in (a.app_id or "") else None)(
            winplat.foreground_app()), 20)
        if app is None:
            raise unittest.SkipTest("Notepad never came to the foreground")
        cls.app = app
        print(f"\nNotepad flavour: {app.path} ({app.name!r})", flush=True)
        time.sleep(1.0)

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
        if cls._saved:
            winplat.clip_restore(cls._saved)

    def _text(self):
        el = uia.focused_element()
        return uia.read_value(el)

    def test_1_foreground_app_and_profile_matching(self):
        name, app_id, pid = flow._focused_app_info()
        self.assertEqual(app_id, "notepad.exe")
        self.assertTrue(name)
        self.assertFalse(winplat.foreground_elevated())
        # The user's own desktop has the keyboard: send_paste would refuse otherwise.
        self.assertFalse(winplat.on_secure_desktop())
        self.assertIsNone(winplat.paste_blocked_reason())
        self.assertIn("notepad.exe", [a for _n, a in winplat.running_apps()])

    def test_2_paste_lands_and_clipboard_comes_back(self):
        winplat.clip_set_text("users clipboard", transient=False)
        cfg = {**flow.DEFAULT_CONFIG, "insert_method": "paste", "restore_clipboard": True}
        self.assertTrue(flow.insert_text("Hello from früt Flow.", cfg))
        self.assertTrue(wait_for(lambda: "Hello from früt Flow." in (self._text() or ""), 5),
                        f"Notepad has {self._text()!r}")
        self.assertTrue(wait_for(lambda: winplat.clip_get_text() == "users clipboard", 5))

    def test_3_typing_unicode(self):
        cfg = {**flow.DEFAULT_CONFIG, "insert_method": "type"}
        self.assertTrue(flow.insert_text(" Grüße 👋", cfg))
        self.assertTrue(wait_for(lambda: (self._text() or "").rstrip().endswith("Grüße 👋"), 5),
                        f"Notepad has {self._text()!r}")

    def test_4_backspaces_and_context_read(self):
        before = self._text() or ""
        winplat.send_backspaces(3)
        self.assertTrue(wait_for(lambda: len(self._text() or "") == len(before) - 3, 5))
        ctx = flow.capture_dictation_context(self.app.pid)
        self.assertIn("Hello from früt Flow.", ctx["field"])
        self.assertIn("frutflow-test", ctx["title"])

    def test_5_voice_undo_removes_the_last_dictation(self):
        from frutflow_win.app import WinFlowApp
        from unittest import mock

        class _Tr:
            model_name = "x"
        with mock.patch.object(flow.Recorder, "__init__", lambda self, *a, **k: None):
            app = WinFlowApp(dict(flow.DEFAULT_CONFIG), _Tr())
        cfg = {**flow.DEFAULT_CONFIG, "insert_method": "paste"}
        self.assertTrue(flow.insert_text(" Remove me.", cfg))
        wait_for(lambda: (self._text() or "").endswith("Remove me."), 5)
        app._remember_insertion(" Remove me.")
        self.assertTrue(app._undo_last_insertion())
        self.assertTrue(wait_for(lambda: not (self._text() or "").endswith("Remove me."), 5),
                        f"Notepad has {self._text()!r}")


@unittest.skipUnless(ON_WINDOWS, "Windows only")
class Misc(unittest.TestCase):

    def test_autostart_round_trip(self):
        was = winplat.autostart_enabled()
        try:
            self.assertTrue(winplat.set_autostart(True))
            self.assertTrue(winplat.autostart_enabled())
            self.assertTrue(winplat.set_autostart(False))
            self.assertFalse(winplat.autostart_enabled())
        finally:
            winplat.set_autostart(was)

    def test_utf8_mode(self):
        self.assertTrue(sys.flags.utf8_mode)

    def test_sounds_play_without_error(self):
        from frutflow_win import sounds
        for n in sounds.NAMES:
            sounds.play(n, {"play_sounds": True}, 0.01)
        time.sleep(0.3)

    def test_physical_cores(self):
        from frutflow_win.engines import physical_cores
        self.assertGreaterEqual(physical_cores(), 1)

    def test_single_instance(self):
        name = f"Local\\frutflow-test-{time.time_ns()}"
        self.assertTrue(winplat.claim_single_instance(name))
        h = winplat.kernel32.CreateMutexW(None, False, name)
        self.assertEqual(ctypes.get_last_error(), winplat.ERROR_ALREADY_EXISTS)
        winplat.kernel32.CloseHandle(h)


if __name__ == "__main__":
    unittest.main()

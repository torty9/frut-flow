"""Windows-build tests that run anywhere (macOS dev machine and Windows CI).

No model, no microphone, no window: the hook logic is driven with synthetic
key events, the engines with fakes. What's under test is the Windows layer's
own decisions — hotkey parsing, combos, shortcut cancelling, the reused
FlowApp methods staying platform-neutral, model pins, sounds, chunking.
"""

from __future__ import annotations

import ast
import inspect
import io
import sys
import tempfile
import textwrap
import unittest
import wave
from pathlib import Path
from unittest import mock

WIN = Path(__file__).resolve().parents[1]
if str(WIN) not in sys.path:
    sys.path.insert(0, str(WIN))

import frutflow_win  # noqa: E402,F401  (puts flow.py on sys.path)
import flow  # noqa: E402

from frutflow_win import hotkeys, models, platform_bind, sounds, winplat  # noqa: E402
from frutflow_win.winplat import KeyEvent  # noqa: E402

platform_bind.install()


def ev(vk, down=True, *, scan=0, repeat=False, injected=False, ours=False):
    return KeyEvent(vk, scan, down, injected, ours, False, repeat)


class HotkeyNames(unittest.TestCase):

    def test_default_is_ctrl_win(self):
        self.assertEqual(flow.DEFAULT_CONFIG["hotkey"], "ctrl+cmd")
        self.assertTrue(flow._valid_hotkey("ctrl+cmd"))
        self.assertEqual(flow._hotkey_display_name("ctrl+cmd"), "Ctrl + Win")

    def test_config_normalization_keeps_windows_hotkeys(self):
        for name in ("ctrl+cmd", "ctrl_r", "alt_r", "vk:113", "caps lock"):
            cfg = flow._normalize_config({**flow.DEFAULT_CONFIG, "hotkey": name})
            self.assertEqual(cfg["hotkey"], name.lower())

    def test_invalid_hotkey_falls_back(self):
        cfg = flow._normalize_config({**flow.DEFAULT_CONFIG, "hotkey": "ctrl+q"})
        self.assertEqual(cfg["hotkey"], "ctrl+cmd")

    def test_typing_keys_are_refused_by_capture(self):
        self.assertIsNotNone(flow._hotkey_capture_problem(0x41))       # A
        self.assertIsNotNone(flow._hotkey_capture_problem(0x20))       # Space
        self.assertIsNone(flow._hotkey_capture_problem(0x71))          # F2
        self.assertIsNone(flow._hotkey_capture_problem(winplat.VK_RCONTROL))

    def test_combo_name_from_keys(self):
        self.assertEqual(hotkeys.combo_name([winplat.VK_LWIN, winplat.VK_RCONTROL]), "ctrl+cmd")


def _app(cfg_over=None):
    from frutflow_win.app import WinFlowApp

    class _Tr:
        model_name = "x"

        def transcribe(self, *a, **k):
            return ""
    cfg = {**flow.DEFAULT_CONFIG, **(cfg_over or {})}
    with mock.patch.object(flow.Recorder, "__init__", lambda self, *a, **k: None):
        app = WinFlowApp(cfg, _Tr())
    app.recorder.recording = False
    app.recorder.level = 0.0
    app.recorder.wedged = False
    app._requests = []
    app._request_capture = lambda begin: app._requests.append(begin) or setattr(
        app, "_capture_requested", begin)
    app._mask_q = mock.Mock()
    return app


class HookLogic(unittest.TestCase):

    def test_combo_starts_only_when_both_held_and_stops_on_release(self):
        app = _app({"hotkey": "ctrl+cmd"})
        self.assertFalse(app._on_key(ev(winplat.VK_LCONTROL)))
        self.assertEqual(app._requests, [])
        self.assertFalse(app._on_key(ev(winplat.VK_LWIN)))      # modifiers pass through
        self.assertEqual(app._requests, [True])
        app._mask_q.put.assert_called_once()                   # Win needs the mask key
        app._on_key(ev(winplat.VK_LWIN, False))
        self.assertEqual(app._requests, [True, False])

    def test_repeats_do_not_retrigger(self):
        app = _app({"hotkey": "ctrl_r"})
        app._on_key(ev(winplat.VK_RCONTROL))
        app._on_key(ev(winplat.VK_RCONTROL, repeat=True))
        app._on_key(ev(winplat.VK_RCONTROL, repeat=True))
        self.assertEqual(app._requests, [True])

    def test_shortcut_while_holding_cancels_the_capture(self):
        app = _app({"hotkey": "ctrl_r"})
        app._on_key(ev(winplat.VK_RCONTROL))
        app._on_key(ev(0x43))                     # Ctrl+C
        self.assertTrue(app._discard_capture)
        self.assertEqual(app._requests, [True, False])

    def test_a_shortcut_during_a_running_capture_does_not_discard_it(self):
        app = _app({"hotkey": "ctrl_r", "mode": "toggle"})
        app._capture_requested = True             # already recording (toggle)
        app._on_key(ev(winplat.VK_RCONTROL))      # this press stops it
        app._on_key(ev(0x43))
        self.assertFalse(app._discard_capture)

    def test_our_own_injected_keys_are_ignored(self):
        app = _app({"hotkey": "ctrl_r"})
        self.assertFalse(app._on_key(ev(winplat.VK_RCONTROL, injected=True, ours=True)))
        self.assertEqual(app._requests, [])

    def test_regular_key_hotkey_is_swallowed_modifier_is_not(self):
        app = _app({"hotkey": "vk:113"})          # F2
        self.assertTrue(app._on_key(ev(0x71)))
        self.assertTrue(app._on_key(ev(0x71, False)))
        app2 = _app({"hotkey": "alt_r"})
        self.assertFalse(app2._on_key(ev(winplat.VK_RMENU)))

    def test_lock_key_latches_hands_free_in_hold_mode(self):
        app = _app({"hotkey": "ctrl_r"})
        app._on_key(ev(winplat.VK_RCONTROL))
        app.recorder.recording = True
        self.assertTrue(app._on_key(ev(winplat.VK_OEM_3, scan=hotkeys.LOCK_SCAN_CODE)))
        self.assertTrue(app._locked)
        app._on_key(ev(winplat.VK_RCONTROL, False))   # release: still recording
        self.assertEqual(app._requests, [True])

    def test_hotkey_capture_single_and_combo(self):
        app = _app()
        got = []
        app.begin_hotkey_capture(lambda n, p: got.append((n, p)))
        app._on_key(ev(winplat.VK_RCONTROL))
        app._on_key(ev(winplat.VK_RCONTROL, False))
        app.begin_hotkey_capture(lambda n, p: got.append((n, p)))
        app._on_key(ev(winplat.VK_LCONTROL))
        app._on_key(ev(winplat.VK_LWIN))
        app._on_key(ev(winplat.VK_LWIN, False))
        app._on_key(ev(winplat.VK_LCONTROL, False))
        app.begin_hotkey_capture(lambda n, p: got.append((n, p)))
        app._on_key(ev(0x41))
        app._on_key(ev(0x41, False))
        self.assertEqual(got, [("ctrl_r", None), ("ctrl+cmd", None), ("vk:65", "A: typing key")])
        self.assertEqual(app._requests, [])       # capturing never starts dictation


class SharedCodeStaysPortable(unittest.TestCase):
    """The FlowApp methods Windows reuses must not reach a macOS API that
    platform_bind doesn't rebind — a Mac-side edit would otherwise break the
    Windows build silently."""

    MAC_MODULES = ("AppKit", "Foundation", "Quartz", "Cocoa", "objc",
                   "ApplicationServices", "AVFoundation", "subprocess")

    def test_reused_methods_only_use_rebound_or_portable_helpers(self):
        from frutflow_win.app import WinFlowApp
        reused = [name for name, fn in inspect.getmembers(flow.FlowApp, inspect.isfunction)
                  if getattr(WinFlowApp, name) is fn]
        mac_helpers = set()
        for name, obj in vars(flow).items():
            if inspect.isfunction(obj) and obj.__module__ == "flow":
                try:
                    src = inspect.getsource(obj)
                except (OSError, TypeError):
                    continue
                if any(f"import {m}" in src or f"from {m}" in src for m in self.MAC_MODULES):
                    mac_helpers.add(name)
        problems = []
        for name in reused:
            src = textwrap.dedent(inspect.getsource(getattr(flow.FlowApp, name)))
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mod = node.module if isinstance(node, ast.ImportFrom) else node.names[0].name
                    if (mod or "").split(".")[0] in self.MAC_MODULES:
                        problems.append(f"FlowApp.{name} imports {mod}")
                if isinstance(node, ast.Name) and node.id in mac_helpers \
                        and node.id not in platform_bind.REBOUND:
                    problems.append(f"FlowApp.{name} calls flow.{node.id} (macOS-only, not rebound)")
        self.assertEqual(sorted(set(problems)), [])


class ModelPins(unittest.TestCase):

    def test_every_mac_model_id_has_a_windows_twin(self):
        self.assertTrue(set(flow._ALLOWED_PARAKEET_MODELS) <= set(models.ASR_MODELS))
        self.assertTrue(set(flow._ALLOWED_LOCAL_REPAIR_MODELS) <= set(models.LLM_MODELS))

    def test_defaults_resolve(self):
        self.assertIn(flow.DEFAULT_CONFIG["parakeet_model"], models.ASR_MODELS)
        self.assertIn(flow.DEFAULT_CONFIG["local_repair_model"], models.LLM_MODELS)

    def test_big_files_are_checksummed_and_revisions_pinned(self):
        for spec in list(models.ASR_MODELS.values()) + list(models.LLM_MODELS.values()):
            self.assertRegex(spec.revision, r"^[0-9a-f]{40}$")
            for f in spec.files:
                if f.size > 100_000:
                    self.assertRegex(f.sha256 or "", r"^[0-9a-f]{64}$", f.name)

    def test_is_installed_needs_every_file_and_the_marker(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"LOCALAPPDATA": d}):
            spec = models.asr_spec(models.DEFAULT_ASR)
            self.assertFalse(models.is_installed(spec))
            spec.directory.mkdir(parents=True)
            for f in spec.files:
                with open(spec.directory / f.name, "wb") as fh:
                    fh.truncate(f.size)
            self.assertFalse(models.is_installed(spec))      # no .verified yet
            (spec.directory / ".verified").write_text("x")
            self.assertTrue(models.is_installed(spec))


class Sounds(unittest.TestCase):

    def test_every_cue_renders_at_its_mac_level(self):
        import numpy as np
        for name in sounds.NAMES:
            data = sounds.render(name, 1.0)
            with wave.open(io.BytesIO(data)) as w:
                x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768.0
            self.assertAlmostEqual(float(np.abs(x).max()), sounds._PEAKS[name], delta=0.02)
            self.assertLess(len(x) / sounds.RATE, 1.5)

    def test_volume_scales(self):
        a = sounds.render("Glass", 1.0)
        b = sounds.render("Glass", 0.25)
        self.assertEqual(len(a), len(b))
        self.assertNotEqual(a, b)


class Chunking(unittest.TestCase):

    def test_long_audio_is_cut_in_the_quiet_gaps(self):
        import numpy as np
        from frutflow_win.engines import OnnxParakeetTranscriber
        sr = flow.SAMPLE_RATE
        rng = np.random.default_rng(1)
        speech = lambda s: (rng.standard_normal(int(s * sr)) * 0.2).astype(np.float32)  # noqa: E731
        gap = np.zeros(int(0.4 * sr), np.float32)
        audio = np.concatenate([speech(18), gap, speech(15), gap, speech(19), gap, speech(10)])
        tr = OnnxParakeetTranscriber.__new__(OnnxParakeetTranscriber)
        pieces = list(tr._split_at_pauses(audio))
        self.assertEqual(sum(len(p) for p in pieces), len(audio))
        self.assertTrue(all(len(p) <= 25.5 * sr for p in pieces))
        for p in pieces[:-1]:                                   # each cut lands in a gap
            self.assertLess(float(np.abs(p[-400:]).max()), 1e-6)


class SharedTextHelpers(unittest.TestCase):

    def test_grapheme_count_never_overcounts(self):
        f = platform_bind._grapheme_count
        self.assertEqual(f("hello"), 5)
        self.assertEqual(f("é"), 1)                      # decomposed é
        self.assertEqual(f("👍🏽"), 1)                           # emoji + skin tone
        self.assertEqual(f("👨‍👩‍👧"), 1)              # ZWJ family

    def test_relative_time_dates_work_with_windows_strftime(self):
        import time
        s = flow.relative_time(time.time() - 30 * 86400)
        self.assertRegex(s, r"^[A-Z][a-z]{2} \d{1,2}$")

    def test_insert_type_method_uses_unicode_typing(self):
        with mock.patch.object(winplat, "type_text", return_value=True) as tt:
            ok = flow.insert_text(" héllo", {**flow.DEFAULT_CONFIG, "insert_method": "type"})
        self.assertTrue(ok)
        tt.assert_called_once_with(" héllo")


if __name__ == "__main__":
    unittest.main()

"""Windows-build tests that run anywhere (macOS dev machine and Windows CI).

No model, no microphone, no window: the hook logic is driven with synthetic
key events, the engines with fakes. What's under test is the Windows layer's
own decisions — hotkey parsing, combos, shortcut cancelling, the reused
FlowApp methods staying platform-neutral, model pins, sounds, chunking.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import inspect
import io
import json
import os
import re
import sys
import tempfile
import textwrap
import unittest
import urllib.error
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


def ev(vk, down=True, *, scan=0, repeat=False, injected=False, ours=False, t=0):
    return KeyEvent(vk, scan, down, injected, ours, False, repeat, t)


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
    app.recorder._last_block = None
    app.recorder.wedged = False
    app._requests = []
    app._request_capture = lambda begin: app._requests.append(begin) or setattr(
        app, "_capture_requested", begin)
    app._mask_q = mock.Mock()
    return app


class HookLogic(unittest.TestCase):

    def setUp(self):
        # Synthetic events never reach Windows' key state, so GetAsyncKeyState
        # (asked when a combo turns on) would call every other key "up" on the
        # CI runner. Keys this test says are held are held; tests about stale
        # keys patch it again.
        p = mock.patch.object(winplat, "key_is_down", return_value=True)
        p.start()
        self.addCleanup(p.stop)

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

    def test_keys_other_software_injects_count(self):
        # PowerToys / AutoHotkey / RDP / a macro pad remapping a key to the hotkey.
        app = _app({"hotkey": "ctrl_r"})
        app._on_key(ev(winplat.VK_RCONTROL, injected=True))
        app._on_key(ev(winplat.VK_RCONTROL, False, injected=True))
        self.assertEqual(app._requests, [True, False])

    def test_altgr_fake_left_ctrl_never_starts_a_ctrl_hotkey(self):
        fake = winplat.ALTGR_FAKE_LCTRL_SCAN
        for hotkey in ("ctrl_l", "ctrl", "ctrl+alt"):
            app = _app({"hotkey": hotkey})
            self.assertFalse(app._on_key(ev(winplat.VK_LCONTROL, scan=fake, t=500)))
            app._on_key(ev(winplat.VK_RMENU, scan=0x38, t=500))
            app._on_key(ev(0x51))                                    # AltGr+Q = @
            app._on_key(ev(winplat.VK_RMENU, False, scan=0x38, t=600))
            app._on_key(ev(winplat.VK_LCONTROL, False, scan=fake, t=600))
            self.assertEqual(app._requests, [], hotkey)

    def test_altgr_fake_ctrl_without_its_scan_code_is_taken_back(self):
        # Same timestamp, back to back: recognised when Right Alt arrives.
        app = _app({"hotkey": "ctrl_l"})
        app._on_key(ev(winplat.VK_LCONTROL, scan=0x1D, t=700))
        app._on_key(ev(winplat.VK_RMENU, scan=0x38, t=700))
        self.assertEqual(app._requests, [True, False])
        self.assertTrue(app._discard_capture)
        self.assertFalse(app._key_down)
        # A real Left Ctrl (a different tick) still dictates.
        app = _app({"hotkey": "ctrl_l"})
        app._on_key(ev(winplat.VK_LCONTROL, scan=0x1D, t=700))
        app._on_key(ev(winplat.VK_RMENU, scan=0x38, t=716))
        self.assertEqual(app._requests, [True])

    def test_altgr_capture_records_right_alt_alone(self):
        app = _app()
        got = []
        app.begin_hotkey_capture(lambda n, p: got.append((n, p)))
        fake = winplat.ALTGR_FAKE_LCTRL_SCAN
        app._on_key(ev(winplat.VK_LCONTROL, scan=fake, t=5))
        app._on_key(ev(winplat.VK_RMENU, scan=0x38, t=5))
        app._on_key(ev(winplat.VK_RMENU, False, scan=0x38, t=9))
        app._on_key(ev(winplat.VK_LCONTROL, False, scan=fake, t=9))
        self.assertEqual(got, [("alt_r", None)])

    def test_a_key_released_on_the_secure_desktop_is_dropped(self):
        # Win+L with Ctrl+Win: the Win key-up happens on the lock screen, out of
        # the hook's sight. After unlocking, Ctrl alone must not dictate.
        app = _app({"hotkey": "ctrl+cmd"})
        app._held = {winplat.VK_LWIN}                    # stale from before the lock
        with mock.patch.object(winplat, "key_is_down", return_value=False):
            app._on_key(ev(winplat.VK_LCONTROL))
        self.assertEqual(app._requests, [])
        self.assertEqual(app._held, {winplat.VK_LCONTROL})
        # ...but a Win key that IS still down completes the combo.
        app = _app({"hotkey": "ctrl+cmd"})
        app._held = {winplat.VK_LWIN}
        with mock.patch.object(winplat, "key_is_down", return_value=True):
            app._on_key(ev(winplat.VK_LCONTROL))
        self.assertEqual(app._requests, [True])

    def test_lost_key_up_backstop_asks_windows(self):
        app = _app({"hotkey": "ctrl+cmd"})
        with mock.patch.object(winplat, "key_is_down", return_value=False):
            self.assertFalse(app._hotkey_physically_down())
        with mock.patch.object(winplat, "key_is_down",
                               side_effect=lambda vk: vk == winplat.VK_RWIN):
            self.assertTrue(app._hotkey_physically_down())
        with mock.patch.object(winplat, "key_is_down", side_effect=OSError):
            self.assertTrue(app._hotkey_physically_down())    # unsure: still held

    def _recording(self, cfg):
        import time
        app = _app(cfg)
        app._on_key(ev(winplat.VK_RCONTROL))                    # the hook saw it go down
        app.recorder.recording = True
        app._capture_requested = True
        app._record_started = time.monotonic() - 2.0
        app._hook = mock.Mock()
        return app

    def test_lost_key_up_stops_after_two_up_reads_once_seen_down(self):
        app = self._recording({"hotkey": "ctrl_r", "mode": "hold"})
        self.assertEqual(app._requests, [True])
        with mock.patch.object(winplat, "key_is_down", return_value=True):
            self.assertFalse(app._check_lost_key_up_win())     # seen down: armed
        with mock.patch.object(winplat, "key_is_down", return_value=False):
            self.assertFalse(app._check_lost_key_up_win())     # 1st "up": wait
            self.assertTrue(app._check_lost_key_up_win())      # 2nd "up": stop
        self.assertEqual(app._requests, [True, False])
        self.assertFalse(app._key_down)
        self.assertEqual(app._held, set())
        app._hook.forget_held_keys.assert_called_once()

    def test_lost_key_up_needs_the_key_seen_down_and_consecutive_ups(self):
        app = self._recording({"hotkey": "ctrl_r", "mode": "hold"})
        with mock.patch.object(winplat, "key_is_down", return_value=False):
            for _ in range(5):                                  # never seen down
                self.assertFalse(app._check_lost_key_up_win())
        reads = iter([True, False, True, False, True])          # never 2 ups in a row
        with mock.patch.object(winplat, "key_is_down", side_effect=lambda vk: next(reads)):
            for _ in range(5):
                self.assertFalse(app._check_lost_key_up_win())
        self.assertEqual(app._requests, [True])

    def test_lost_key_up_is_hold_mode_only_and_respects_hands_free(self):
        app = self._recording({"hotkey": "ctrl_r", "mode": "toggle"})
        with mock.patch.object(winplat, "key_is_down", side_effect=[True, False, False]):
            for _ in range(3):
                self.assertFalse(app._check_lost_key_up_win())
        app = self._recording({"hotkey": "ctrl_r", "mode": "hold"})
        app._locked = True
        with mock.patch.object(winplat, "key_is_down", side_effect=[True, False, False]):
            for _ in range(3):
                self.assertFalse(app._check_lost_key_up_win())

    def test_the_windows_watchdog_runs_the_backstop(self):
        app = _app({"hotkey": "ctrl_r"})
        calls = []
        for name in ("_check_hook_health", "_check_secure_desktop", "_check_lost_key_up_win"):
            setattr(app, name, lambda n=name: calls.append(n))
        sleeps = []

        def fake_sleep(_s):            # one full tick, then stop at the next sleep
            sleeps.append(_s)
            if len(sleeps) > 1:
                app._stopping = True
        import time
        with mock.patch.object(time, "sleep", side_effect=fake_sleep):
            app._watchdog_loop()
        self.assertIn("_check_lost_key_up_win", calls)

    def test_lock_screen_or_uac_forgets_held_keys(self):
        app = _app({"hotkey": "ctrl+cmd"})
        app._on_key(ev(winplat.VK_LCONTROL))
        app._on_key(ev(winplat.VK_LWIN))
        self.assertEqual(app._requests, [True])
        with mock.patch.object(winplat, "on_secure_desktop", return_value=True):
            app._check_secure_desktop()
            app._check_secure_desktop()                   # no change: nothing more
        self.assertEqual(app._held, set())
        self.assertFalse(app._key_down)
        self.assertEqual(app._requests, [True, False])
        with mock.patch.object(winplat, "on_secure_desktop", return_value=False):
            app._check_secure_desktop()
        self.assertEqual(app._requests, [True, False])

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


# ---------------------------------------------------------------------------
# The guard: flow.py code the Windows build runs must not reach macOS
# ---------------------------------------------------------------------------

FLOW_SOURCE = Path(flow.__file__).read_text(encoding="utf-8")
WIN_PKG = WIN / "frutflow_win"

MAC_MODULES = frozenset({
    "objc", "AppKit", "Foundation", "Quartz", "Cocoa", "ApplicationServices",
    "CoreFoundation", "AVFoundation", "PyObjCTools", "CoreAudio", "HIServices",
    "LaunchServices", "CoreServices", "ScreenCaptureKit", "Security", "WebKit",
})
# NSWorkspace, CGEventPost, AXUIElementCopyAttributeValue, kAXFocusedUIElement…,
# plus sounddevice's macOS-only extra settings (sd.CoreAudioSettings).
MAC_NAME = re.compile(r"^(?:NS|CG|AX|CF|kAX|kCG|kCF)[A-Z][A-Za-z]|^CoreAudio")
# macOS command-line tools flow.py could shell out to.
MAC_COMMANDS = frozenset({"osascript", "pbcopy", "pbpaste", "afplay", "afconvert",
                          "launchctl", "pmset", "tccutil", "codesign", "ioreg",
                          "sw_vers", "system_profiler"})
MAC_PATH_PREFIXES = ("/usr/bin/", "/System/", "/Library/", "/Applications/")


def _assigned_attrs(fn, target: str) -> set[str]:
    """Names `fn` assigns as `<target>.<name> = …` (what an install() patches)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                        and t.value.id == target):
                    out.add(t.attr)
    return out


def _top_level_names(tree: ast.Module) -> set[str]:
    """Every name flow.py binds at module level (defs, classes, assignments,
    imports), including inside top-level if/try/with blocks."""
    names: set[str] = set()

    def visit(stmts):
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            names.add(n.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    names.add((a.asname or a.name).split(".")[0])
            elif isinstance(node, ast.If):
                visit(node.body)
                visit(node.orelse)
            elif isinstance(node, ast.Try):
                visit(node.body)
                for h in node.handlers:
                    visit(h.body)
                visit(node.orelse)
                visit(node.finalbody)
            elif isinstance(node, ast.With):
                visit(node.body)
    visit(tree.body)
    return names


class MacReach:
    """A call graph over flow.py's own functions, built from its AST.

    Edges: a bare name that is a flow function (or a flow class: then all of
    its methods), and self.<name> inside a class (inside FlowApp resolved
    through WinFlowApp, so a Windows override cuts the edge). A rebound name
    is a dead end — the Windows build replaced it."""

    def __init__(self, source: str, rebound, flowapp_impl=None):
        self.tree = ast.parse(source)
        self.rebound = frozenset(rebound)
        self.flowapp_impl = flowapp_impl        # name -> qualname actually run, or None
        self.funcs: dict[str, ast.AST] = {}
        self.classes: set[str] = set()
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs[node.name] = node
            elif isinstance(node, ast.ClassDef):
                self.classes.add(node.name)
                for b in node.body:
                    if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        self.funcs[f"{node.name}.{b.name}"] = b
        self.mac_globals = self._module_level_mac_names()

    def _import_time_nodes(self):
        """Every node that runs when flow.py is imported (not function bodies)."""
        stack = list(self.tree.body)
        while stack:
            node = stack.pop()
            yield node
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            stack.extend(ast.iter_child_nodes(node))

    def _module_level_mac_names(self) -> dict[str, str]:
        """Names flow.py binds at import time from a macOS module (guarded by
        try/if or not): using one is using macOS."""
        out: dict[str, str] = {}
        for node in self._import_time_nodes():
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] in MAC_MODULES:
                        out[(a.asname or a.name).split(".")[0]] = a.name
            elif isinstance(node, ast.ImportFrom):
                if (node.module or "").split(".")[0] in MAC_MODULES:
                    for a in node.names:
                        out[a.asname or a.name] = node.module
        return out

    def unguarded_mac_imports(self) -> list[str]:
        """macOS imports that run when flow.py is imported, outside a try: they
        would stop flow.py from importing on Windows at all."""
        problems = []

        def visit(stmts, guarded):
            for node in stmts:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if isinstance(node, ast.Try):
                    visit(node.body, True)
                    for h in node.handlers:
                        visit(h.body, guarded)
                    visit(node.orelse, guarded)
                    visit(node.finalbody, guarded)
                elif isinstance(node, (ast.If, ast.With, ast.ClassDef)):
                    visit(node.body, guarded)
                    visit(getattr(node, "orelse", []), guarded)
                elif isinstance(node, (ast.Import, ast.ImportFrom)) and not guarded:
                    mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                            else [node.module or ""])
                    problems.extend(f"line {node.lineno}: import {m}" for m in mods
                                    if m.split(".")[0] in MAC_MODULES)
        visit(self.tree.body, False)
        return problems

    def mac_uses(self, qual: str) -> list[str]:
        out = set()
        for n in ast.walk(self.funcs[qual]):
            if isinstance(n, ast.Import):
                out |= {f"import {a.name}" for a in n.names
                        if a.name.split(".")[0] in MAC_MODULES}
            elif isinstance(n, ast.ImportFrom):
                if (n.module or "").split(".")[0] in MAC_MODULES:
                    out.add(f"from {n.module} import …")
            elif isinstance(n, ast.Name):
                if MAC_NAME.match(n.id):
                    out.add(n.id)
                elif n.id in self.mac_globals and n.id not in self.rebound:
                    out.add(f"{n.id} (from {self.mac_globals[n.id]})")
            elif isinstance(n, ast.Attribute) and MAC_NAME.match(n.attr):
                out.add("." + n.attr)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                v = n.value.strip()
                if v in MAC_COMMANDS or v.startswith(MAC_PATH_PREFIXES):
                    out.add(repr(v))
        return sorted(out)

    def methods_of(self, cls: str) -> list[str]:
        return [k for k in self.funcs if k.startswith(cls + ".")]

    def _edges(self, qual: str):
        cls = qual.split(".", 1)[0] if "." in qual else None
        for n in ast.walk(self.funcs[qual]):
            if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                    and n.value.id in ("self", "cls") and cls is not None):
                if cls == "FlowApp" and self.flowapp_impl is not None:
                    target = self.flowapp_impl(n.attr)
                else:
                    target = f"{cls}.{n.attr}"
                if target in self.funcs:
                    yield target
            elif isinstance(n, ast.Name) and n.id not in self.rebound:
                if n.id in self.funcs:
                    yield n.id
                elif n.id in self.classes and n.id != "FlowApp":
                    yield from self.methods_of(n.id)

    def reach(self, seeds) -> dict:
        """qualname -> the function it was reached from (None for a seed)."""
        seen = {s: None for s in seeds if s in self.funcs}
        todo = list(seen)
        while todo:
            q = todo.pop()
            for e in self._edges(q):
                if e not in seen:
                    seen[e] = q
                    todo.append(e)
        return seen

    @staticmethod
    def chain(seen, qual) -> str:
        path = [qual]
        while seen.get(path[-1]) is not None and len(path) < 12:
            path.append(seen[path[-1]])
        return " <- ".join(path)


def _windows_rebound() -> set[str]:
    return (set(platform_bind.REBOUND) | _assigned_attrs(hotkeys.install, "f")
            | _assigned_attrs(platform_bind.install, "f"))


def _flowapp_impl(name: str):
    """The qualname of the FlowApp method a WinFlowApp really runs for
    `name`, or None when the Windows build overrides it."""
    from frutflow_win.app import WinFlowApp
    fn = inspect.getattr_static(WinFlowApp, name, None)
    if inspect.isfunction(fn) and fn.__module__ == "flow":
        return fn.__qualname__
    return None


def _windows_seeds(reach: MacReach) -> set[str]:
    """Where the Windows build enters flow.py: every FlowApp method WinFlowApp
    inherits, every FlowApp method it calls through super(), and every flow
    function or class the Windows package names as flow.<name>."""
    from frutflow_win.app import WinFlowApp
    seeds = {fn.__qualname__ for n, fn in inspect.getmembers(flow.FlowApp, inspect.isfunction)
             if getattr(WinFlowApp, n) is fn and fn.__module__ == "flow"}
    app_tree = ast.parse((WIN_PKG / "app.py").read_text(encoding="utf-8"))
    for node in ast.walk(app_tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name) and node.value.func.id == "super"):
            seeds.add(f"FlowApp.{node.attr}")
    for path in WIN_PKG.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id == "flow" and node.attr not in reach.rebound):
                if node.attr in reach.funcs:
                    seeds.add(node.attr)
                elif node.attr in reach.classes and node.attr != "FlowApp":
                    seeds.update(reach.methods_of(node.attr))
    return seeds


class HomeCurrency(unittest.TestCase):
    """"Lunch was twelve fifty" is only written with "$" where people pay in dollars."""

    def test_the_region_decides(self):
        for code, dollars in (("USD", True), ("CAD", True), ("EUR", False), ("GBP", False), ("", True)):
            with self.subTest(code), mock.patch.object(winplat, "home_currency", return_value=code):
                self.assertEqual(platform_bind._dollars_at_home(), dollars)

    def test_windows_is_asked_and_may_say_nothing(self):
        def answer(locale, what, buf, size):
            self.assertEqual((locale, what), (None, 0x15))
            buf.value = "EUR "
            return 5
        with mock.patch.object(winplat, "kernel32", mock.Mock(GetLocaleInfoEx=answer)):
            self.assertEqual(winplat.home_currency(), "EUR")
        with mock.patch.object(winplat, "kernel32", None):
            self.assertEqual(winplat.home_currency(), "")


class SharedCodeStaysPortable(unittest.TestCase):
    """The flow.py code the Windows build runs must not reach a macOS API that
    platform_bind doesn't rebind — a Mac-side edit would otherwise break the
    Windows build silently, and nobody here can run it on Windows."""

    def test_every_rebound_name_exists_in_flow(self):
        # Checked against flow.py's source, i.e. as it is BEFORE install() ran:
        # a renamed helper would otherwise just be re-added under its old name
        # by install(), and the Windows build would quietly run the Mac one.
        defined = _top_level_names(ast.parse(FLOW_SOURCE))
        self.assertEqual(sorted(_windows_rebound() - defined), [],
                         "platform_bind / hotkeys rebind names flow.py no longer defines")

    def test_rebound_lists_every_function_install_replaces(self):
        tree = ast.parse(FLOW_SOURCE)
        flow_funcs = {n.name for n in tree.body
                      if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        replaced = _assigned_attrs(platform_bind.install, "f") & flow_funcs
        self.assertEqual(sorted(replaced - set(platform_bind.REBOUND)), [],
                         "add these to platform_bind.REBOUND")

    def test_flow_imports_without_macos(self):
        self.assertEqual(MacReach(FLOW_SOURCE, ()).unguarded_mac_imports(), [])

    def test_code_reachable_from_windows_never_touches_macos(self):
        reach = MacReach(FLOW_SOURCE, _windows_rebound(), _flowapp_impl)
        seeds = _windows_seeds(reach)
        self.assertGreater(len(seeds), 20)          # the walk really starts somewhere
        seen = reach.reach(seeds)
        for must in ("FlowApp._process", "FlowApp.__init__", "clean", "Recorder.start"):
            self.assertIn(must, seen)
        problems = [f"{MacReach.chain(seen, q)}: {', '.join(uses)}"
                    for q in sorted(seen) if (uses := reach.mac_uses(q))]
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_the_walk_finds_macos_use_down_a_call_chain(self):
        # The guard itself: a Mac call two hops down, a module-level Mac import
        # and a Mac tool are caught; a rebound helper and an override are not.
        src = textwrap.dedent('''
            try:
                from AppKit import NSPasteboard
            except ImportError:
                NSPasteboard = None
            import Quartz

            def _beep():
                import subprocess
                subprocess.run(["afplay", "x.aiff"])

            def _deep():
                return Quartz.CGEventSourceCreate(0)

            def _middle():
                return _deep()

            def _clip():
                return NSPasteboard

            def _rebound_helper():
                from Cocoa import NSWorkspace

            class FlowApp:
                def reused(self):
                    _middle()
                    _clip()
                    _beep()
                    _rebound_helper()
                    self.overridden()

                def overridden(self):
                    import objc
        ''')
        r = MacReach(src, {"_rebound_helper"},
                     lambda name: None if name == "overridden" else f"FlowApp.{name}")
        seen = r.reach({"FlowApp.reused"})
        self.assertEqual({q for q in seen if r.mac_uses(q)}, {"_deep", "_clip", "_beep"})
        self.assertNotIn("FlowApp.overridden", seen)
        self.assertNotIn("_rebound_helper", seen)
        self.assertEqual(r.unguarded_mac_imports(), ["line 6: import Quartz"])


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


class HudLevel(unittest.TestCase):
    """The HUD's waveform needs flow.Recorder to offer the live level:
    current_level() (today), .level (older flow.py) or the recorded blocks."""

    def test_real_recorder_offers_current_level(self):
        import numpy as np
        from frutflow_win.meter import recorder_level
        try:
            rec = flow.Recorder()
        except ImportError as e:                         # pragma: no cover
            self.skipTest(f"sounddevice missing: {e}")
        self.assertTrue(callable(getattr(rec, "current_level", None)),
                        "flow.Recorder.current_level() is gone: the Windows HUD "
                        "waveform falls back to older sources — update meter.py")
        rec.recording = True
        block = np.full((512, 1), 0.1, np.float32)
        rec._callback(block, len(block), None, None)
        self.assertAlmostEqual(rec.current_level(), 0.1, places=3)
        self.assertAlmostEqual(recorder_level(rec), 0.1, places=3,
                               msg="the Windows HUD waveform reads no level from "
                                   "flow.Recorder")
        rec.recording = False
        self.assertEqual(recorder_level(rec), 0.0)       # nothing recording: flat

    def test_sources_in_order_and_none_is_an_error(self):
        from types import SimpleNamespace
        import numpy as np
        from frutflow_win.meter import recorder_level
        loud = np.full((256, 1), 0.2, np.float32)
        both = SimpleNamespace(current_level=lambda: 0.4, level=0.3, _frames=[loud])
        self.assertAlmostEqual(recorder_level(both), 0.4)
        self.assertAlmostEqual(recorder_level(SimpleNamespace(level=0.3, _frames=[loud])), 0.3)
        self.assertAlmostEqual(recorder_level(SimpleNamespace(_frames=[loud])), 0.2, places=5)
        self.assertEqual(recorder_level(SimpleNamespace(_frames=[])), 0.0)
        self.assertEqual(recorder_level(SimpleNamespace(current_level=lambda: float("nan"))), 0.0)
        with self.assertRaises(LookupError):
            recorder_level(SimpleNamespace())


class BlockedPaste(unittest.TestCase):

    def _patched(self, sent=None, blocked=None):
        calls = []

        def fake_send(inputs):
            calls.append(len(inputs))
            return len(inputs) if sent is None else sent
        return calls, [
            mock.patch.object(winplat, "paste_blocked_reason", return_value=blocked),
            mock.patch.object(winplat, "_held_modifiers", return_value=[]),
            mock.patch.object(winplat, "_key_input", side_effect=lambda vk, up=False: (vk, up)),
            mock.patch.object(winplat, "_send", side_effect=fake_send),
        ]

    def _run(self, **kw):
        calls, patches = self._patched(**kw)
        for p in patches:
            p.start()
        try:
            return winplat.send_paste(), calls
        finally:
            for p in patches:
                p.stop()

    def test_delivered_paste_is_true(self):
        self.assertEqual(self._run(), (True, [4]))

    def test_short_send_is_false(self):
        self.assertEqual(self._run(sent=2), (False, [4]))
        self.assertEqual(self._run(sent=0), (False, [4]))

    def test_secure_desktop_or_admin_window_is_false_without_sending(self):
        self.assertEqual(self._run(blocked="the focused app runs as administrator"),
                         (False, []))

    def test_blocked_reason_checks_desktop_then_integrity(self):
        with mock.patch.object(winplat, "on_secure_desktop", return_value=True):
            self.assertIn("secure desktop", winplat.paste_blocked_reason())
        with mock.patch.object(winplat, "on_secure_desktop", return_value=False), \
                mock.patch.object(winplat, "foreground_elevated", return_value=True):
            self.assertIn("administrator", winplat.paste_blocked_reason())
        with mock.patch.object(winplat, "on_secure_desktop", side_effect=OSError), \
                mock.patch.object(winplat, "foreground_elevated", return_value=True):
            self.assertIsNone(winplat.paste_blocked_reason())      # unsure: try it


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "needs PySide6 (Windows CI)")
class CleanupSetting(unittest.TestCase):
    """Settings ▸ Model ▸ Cleanup mirrors the Mac: None · Basic · Light · Full,
    Light and Full both being cleanup "local" with local_repair_strength."""

    def test_current_value_shows_light_or_full(self):
        from frutflow_win.ui.settings import _cleanup_choice
        self.assertEqual(_cleanup_choice({"cleanup": "none"}), "none")
        self.assertEqual(_cleanup_choice({"cleanup": "basic"}), "basic")
        self.assertEqual(_cleanup_choice({"cleanup": "local"}), "full")
        self.assertEqual(_cleanup_choice({"cleanup": "local",
                                          "local_repair_strength": "light"}), "light")
        self.assertEqual(_cleanup_choice({"cleanup": "local",
                                          "local_repair_strength": "full"}), "full")

    def test_choosing_saves_cleanup_and_strength(self):
        from frutflow_win.ui.settings import SettingsWindow
        for choice, want in (("light", [("local_repair_strength", "light"), ("cleanup", "local")]),
                             ("full", [("local_repair_strength", "full"), ("cleanup", "local")]),
                             ("basic", [("cleanup", "basic")]),
                             ("none", [("cleanup", "none")])):
            saved = []
            fake = mock.Mock()
            fake._save = lambda k, v: saved.append((k, v))
            SettingsWindow._apply_cleanup(fake, choice)
            self.assertEqual(saved, want, choice)


class SharedTextHelpers(unittest.TestCase):

    def test_grapheme_count_never_overcounts(self):
        f = platform_bind._grapheme_count
        self.assertEqual(f("hello"), 5)
        self.assertEqual(f("é"), 1)                      # decomposed é
        self.assertEqual(f("👍🏽"), 1)                           # emoji + skin tone
        self.assertEqual(f("👨‍👩‍👧"), 1)              # ZWJ family

    def test_stop_hang_diagnostics_log_python_stacks_only(self):
        self.assertIs(flow._stop_hang_diagnostics, platform_bind._stop_hang_diagnostics)
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out), \
                mock.patch("subprocess.run") as run:
            flow._stop_hang_diagnostics()
        run.assert_not_called()                          # no /usr/bin/sample
        self.assertIn("thread stacks while the microphone stop hangs", out.getvalue())
        self.assertIn("--- thread MainThread", out.getvalue())

    def test_relative_time_dates_work_with_windows_strftime(self):
        import time
        s = flow.relative_time(time.time() - 30 * 86400)
        self.assertRegex(s, r"^[A-Z][a-z]{2} \d{1,2}$")

    def test_insert_type_method_uses_unicode_typing(self):
        with mock.patch.object(winplat, "type_text", return_value=True) as tt:
            ok = flow.insert_text(" héllo", {**flow.DEFAULT_CONFIG, "insert_method": "type"})
        self.assertTrue(ok)
        tt.assert_called_once_with(" héllo")


class QuickSecondPressTests(unittest.TestCase):
    def test_a_press_while_the_mic_closes_is_not_recorded_later(self):
        # The Mac starts it once the mic is closed; here it may be a shortcut.
        import threading
        from frutflow_win.app import WinFlowApp
        app = WinFlowApp.__new__(WinFlowApp)
        app._state_lock, app._capture_requested = threading.RLock(), False
        app._press_during_stop = app._key_down = app._locked = True
        app._request_capture = lambda *_a: self.fail("started a recording")
        app._start_the_press_that_waited()
        self.assertFalse(app._locked)      # nor does its ` lock the next recording


if __name__ == "__main__":
    unittest.main()


class FrozenAppRunsInUtf8Mode(unittest.TestCase):
    """platform_bind refuses to run outside UTF-8 mode, so the frozen exe must
    switch it on. PyInstaller's bootloader matches only the flag name Python
    itself uses ("X utf8" / "X utf8=1"); "X utf8_mode=1" was silently ignored
    and the built app quit on its first launch in CI."""

    def test_the_spec_passes_the_utf8_flag_the_bootloader_understands(self):
        spec = (Path(__file__).resolve().parents[1] / "packaging" / "frutflow.spec").read_text(
            encoding="utf-8")
        flags = re.findall(r"\(\s*[\"'](X [^\"']+)[\"']\s*,\s*None\s*,\s*[\"']OPTION[\"']", spec)
        self.assertTrue(any(re.fullmatch(r"X utf8(=1)?", f) for f in flags), flags)

    def test_the_spec_bundles_onnx_asr_metadata(self):
        # onnx_asr/__init__.py calls importlib.metadata.version("onnx-asr").
        spec = (Path(__file__).resolve().parents[1] / "packaging" / "frutflow.spec").read_text(
            encoding="utf-8")
        self.assertIn('copy_metadata("onnx-asr")', spec)


class AutostartWithoutARunKey(unittest.TestCase):
    """A profile without HKCU\\...\\Run (seen on a CI runner): turning
    start-at-sign-in on must create the key, turning it off is a no-op."""

    def fake_winreg(self):
        store = {}
        wr = mock.MagicMock()
        wr.HKEY_CURRENT_USER = "HKCU"
        wr.KEY_SET_VALUE = 2
        wr.REG_SZ = 1

        class Key:
            def __init__(self, path):
                self.path = path
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def open_key(root, path, *a):
            if path not in store:
                raise FileNotFoundError(2, "The system cannot find the file specified")
            return Key(path)

        def create_key(root, path, *a):
            store.setdefault(path, {})
            return Key(path)

        wr.OpenKey.side_effect = open_key
        wr.CreateKeyEx.side_effect = create_key
        wr.SetValueEx.side_effect = lambda k, name, _r, _t, val: store[k.path].__setitem__(name, val)

        def delete(k, name):
            if name not in store[k.path]:
                raise FileNotFoundError(2, "missing")
            del store[k.path][name]
        wr.DeleteValue.side_effect = delete
        return wr, store

    def test_on_creates_the_run_key_and_off_is_quiet(self):
        wr, store = self.fake_winreg()
        with mock.patch.dict(sys.modules, {"winreg": wr}), \
                mock.patch.object(winplat, "autostart_command", return_value='"frutflow.exe"'):
            self.assertTrue(winplat.set_autostart(True))
            self.assertEqual(store[winplat.RUN_KEY][winplat.RUN_VALUE], '"frutflow.exe"')
            self.assertTrue(winplat.set_autostart(False))
            self.assertNotIn(winplat.RUN_VALUE, store[winplat.RUN_KEY])
            store.clear()
            self.assertTrue(winplat.set_autostart(False))   # no Run key at all


class SaysThereIsANewerVersion(unittest.TestCase):
    """The shell needs Qt; the methods that matter run here on a stand-in."""

    def _shell(self, updates):
        tree = ast.parse((WIN_PKG / "ui/shell.py").read_text(encoding="utf-8"))
        names = ("update_title", "_show_update_line", "_on_update_news",
                 "_on_balloon_clicked", "_on_ready")
        found = [n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name in names]
        self.assertEqual(sorted(n.name for n in found), sorted(names))
        space = {"flow": flow}
        exec("from __future__ import annotations\n" + "\n".join(map(ast.unparse, found)), space)
        shell = type("Shell", (), {n: space[n] for n in names})()
        shell._updates, shell._balloon, shell._windows = updates, "", {}
        shell.app, shell.bridge, shell._update_action = mock.Mock(), mock.Mock(), mock.Mock()
        shell._on_notification, shell.open_download_page = mock.Mock(), mock.Mock()
        return shell

    def test_only_the_installed_app_looks(self):
        from frutflow_win import __version__
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(flow._this_version(), "")
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(flow._this_version(), __version__)

    def test_after_a_restart_the_line_is_there_and_no_balloon(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(flow, "UPDATE_PATH", Path(d) / "update.json"), \
                mock.patch.object(flow, "_this_version", return_value="1.3.1"), \
                mock.patch.object(flow._Updates, "start", lambda self: self):
            for saved, line in (("1.3.2", "Download früt Flow 1.3.2…"), ("1.3.1", ""), ("", "")):
                flow.UPDATE_PATH.write_text(json.dumps(
                    {"newest": saved, "told": saved, "told_at": 1.0}), encoding="utf-8")
                shell = self._shell(None)
                shell._on_ready()
                shell._update_action.setText.assert_called_once_with(line)
                shell._update_action.setVisible.assert_called_once_with(bool(line))
                self.assertEqual(shell.update_title(), line)
                shell._on_notification.assert_not_called()

    def test_no_line_before_the_app_runs(self):
        self.assertEqual(self._shell(None).update_title(), "")

    def test_one_balloon_and_a_click_on_it_leads_to_the_download(self):
        updates = mock.Mock(newest="9.9.9")
        updates.notice_due.side_effect = [True, False]
        shell = self._shell(updates)
        shell._on_update_news()
        shell._on_update_news()
        shell._on_notification.assert_called_once()
        updates.was_told.assert_called_once_with()
        shell._update_action.setVisible.assert_called_with(True)
        shell._on_balloon_clicked()
        shell.open_download_page.assert_called_once_with()
        shell._balloon = ""                              # the balloon of another matter
        shell._on_balloon_clicked()
        shell.open_download_page.assert_called_once_with()

    def test_the_switches_write_keys_the_app_reads(self):
        source = (WIN_PKG / "ui/settings.py").read_text(encoding="utf-8")
        keys = re.findall(r'self\._switch\("(\w+)"', source)
        self.assertIn("check_for_updates", keys)
        for key in keys:
            self.assertIn(key, flow.DEFAULT_CONFIG)

    def test_the_help_page_knows_the_switch_and_that_it_goes_online(self):
        space = {"flow": flow}
        for node in ast.parse((WIN_PKG / "ui/settings.py").read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]).startswith("HELP_"):
                exec(ast.unparse(node), space)
        self.assertIn("look for new versions", space["HELP_INTRO"])
        self.assertIn("Look for new versions", dict(dict(space["HELP_GROUPS"])["General"]))

    def test_a_test_folder_gets_every_file(self):
        from frutflow_win import main
        # app_build is written by the Mac app only.
        paths = [n for n, v in vars(flow).items() if n.endswith("_PATH") and n != "APP_BUILD_PATH"
                 and isinstance(v, Path) and v.parent == flow.CONFIG_DIR]
        self.assertIn("UPDATE_PATH", paths)
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(
                flow, CONFIG_DIR=flow.CONFIG_DIR, **{n: getattr(flow, n) for n in paths}):
            main.use_home(d)
            self.assertEqual([n for n in paths if getattr(flow, n).parent != Path(d)], [])


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "needs PySide6 (Windows CI)")
class NewerVersionInTheWindows(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if sys.platform != "win32":
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        cls.qapp = QApplication.instance() or QApplication([])

    def setUp(self):
        from frutflow_win.ui.preview import FakeShell
        self.shell = FakeShell(dict(flow.DEFAULT_CONFIG))

    def _keep(self, widget):
        from shiboken6 import delete
        self.addCleanup(delete, widget)
        return widget

    def test_the_popup_shows_the_row_only_while_there_is_one(self):
        from frutflow_win.ui.popover import Popover
        pop = self._keep(Popover(self.shell))
        row, without = pop.update_row, pop.height()

        def reopened():
            pop.refresh()
            pop.adjustSize()
            return not row.parentWidget().isHidden(), pop.height() - without
        self.assertEqual(reopened(), (False, 0))
        self.shell.newest = "9.9.9"
        with mock.patch.object(pop, "isVisible", return_value=True):
            self.assertEqual(reopened(), (False, 0))     # not while it is open
        self.assertEqual(reopened(), (True, row.height()))
        self.assertEqual(row._title, "Download früt Flow 9.9.9…")
        self.shell.newest = ""
        self.assertEqual(reopened(), (False, 0))

    def test_a_click_on_the_row_opens_the_download_page(self):
        from frutflow_win.ui.popover import Popover
        self.shell.newest = "9.9.9"
        self.shell.open_download_page = mock.Mock()
        pop = self._keep(Popover(self.shell))
        pop.update_row.clicked.emit()
        self.shell.open_download_page.assert_called_once_with()

    def test_settings_say_which_version_this_is(self):
        from frutflow_win.ui.settings import SettingsWindow
        for version in ("1.3.1", ""):
            with mock.patch.object(flow, "_this_version", return_value=version):
                window = self._keep(SettingsWindow(self.shell))
                rows = []
                window._row = lambda title, subtitle="", control=None, **kw: (
                    rows.append((title, subtitle))
                    or SettingsWindow._row(window, title, subtitle, control, **kw))
                self._keep(window._pane_general())
            caption = dict(rows)["Look for new versions"]
            self.assertEqual("You have version" in caption, bool(version), caption)
            self.assertIn(version, caption)


class Certificates(unittest.TestCase):
    """A fresh Windows lacks some root certificates, so the app brings its own."""

    def test_the_app_carries_the_ones_the_mac_app_has(self):
        def pin(path):
            return re.search(r"^certifi==[\d.]+", path.read_text(encoding="utf-8"), re.M)[0]
        self.assertEqual(pin(WIN / "requirements.txt"),
                         pin(WIN.parent / "frutflow/requirements.lock"))
        self.assertIn('collect_data_files("certifi")',
                      (WIN / "packaging/frutflow.spec").read_text(encoding="utf-8"))
        self.assertIn("certifi", (WIN / "packaging/THIRD-PARTY-NOTICES.txt").read_text(
            encoding="utf-8"))

    def test_a_download_uses_them_and_goes_on_where_it_stopped(self):
        data = bytes(range(256)) * 40
        spec = models.ModelSpec("k", "Test model", "asr", "some/model", "0" * 40, (
            models.ModelFile("a.bin", len(data), hashlib.sha256(data).hexdigest()),))
        asked = []

        def open_(req, timeout):
            asked.append((req.full_url, req.get_header("Range")))
            answer = io.BytesIO(data[4000:])
            answer.status = 206
            return answer
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict("os.environ", {"LOCALAPPDATA": d}), \
                mock.patch.object(flow, "_web_opener") as opener, \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError):
            opener.return_value.open = open_
            spec.directory.mkdir(parents=True)
            (spec.directory / "a.bin.part").write_bytes(data[:4000])
            models.ensure(spec, log=lambda _line: None)
            self.assertEqual((spec.directory / "a.bin").read_bytes(), data)
            self.assertTrue(models.is_installed(spec))
        self.assertEqual(asked, [(f"https://huggingface.co/some/model/resolve/{'0' * 40}/a.bin",
                                  "bytes=4000-")])

    def _verdict(self, **report):
        """What check_selftest.py says of a build whose --selftest reported this."""
        spec = importlib.util.spec_from_file_location("check_selftest",
                                                      WIN / "tests/check_selftest.py")
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(sys, "stdout", out):
            path = Path(d) / "selftest.json"
            path.write_text(json.dumps({"frozen": True, "utf8_mode": True, **report}),
                            encoding="utf-8")
            return check.main(str(path), speech=False), out.getvalue()

    def test_only_a_certificate_error_fails_the_build(self):
        from frutflow_win import main
        refused = OSError("[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer")
        for answer, code, says in (("1.3.1", 0, "1.3.1"),
                                   (OSError("timed out"), 0, "timed out"),
                                   (refused, 1, "doesn't trust GitHub's certificate")):
            report = {}
            with mock.patch.object(flow, "_newest_release", side_effect=[answer]), \
                    mock.patch.dict(sys.modules, {"certifi": mock.Mock(where=lambda: None)}):
                main._check_updates(report)
            got, text = self._verdict(**report)
            self.assertEqual(got, code, text)
            self.assertIn(says, text)
        with mock.patch.object(flow, "_newest_release", return_value="1.3.1"), \
                mock.patch.dict(sys.modules, {"certifi": None}):
            main._check_updates(report := {})
        self.assertEqual(self._verdict(**report)[0], 1)


class ModelsThatMoved(unittest.TestCase):
    """In December 2026 the speech models' pinned revisions vanished from Hugging Face:
    every new setup ended with "404 Not Found"."""

    DATA = b"the model" * 1000

    def _fetch(self, *answers):
        """Download one file; `answers` are what the places say, in turn. Returns the
        repositories asked, and what is on disk afterwards."""
        spec = models.ModelSpec(
            "k", "Test model", "asr", "first/model", "0" * 40,
            (models.ModelFile("a.bin", len(self.DATA), hashlib.sha256(self.DATA).hexdigest()),),
            mirrors=(("second/model", "1" * 40), ("third/model", "2" * 40)))
        asked, answers = [], list(answers)

        def open_(req, timeout):
            asked.append(req.full_url.split("/")[3])
            answer = answers.pop(0)
            if isinstance(answer, int):
                raise urllib.error.HTTPError(req.full_url, answer, "no", {}, None)
            if isinstance(answer, Exception):
                raise answer
            answer = io.BytesIO(answer)
            answer.status = 200
            return answer
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict("os.environ", {"LOCALAPPDATA": d}), \
                mock.patch.object(models.time, "sleep"), mock.patch("builtins.print"), \
                mock.patch.object(flow, "_web_opener") as opener:
            opener.return_value.open = open_
            try:
                models.ensure(spec, log=lambda _line: None)
                left = (spec.directory / "a.bin").read_bytes()
            except Exception as e:  # noqa: BLE001
                left = e
        return asked, left

    def test_a_file_that_is_gone_comes_from_the_next_place(self):
        self.assertEqual(self._fetch(404, self.DATA), (["first", "second"], self.DATA))
        self.assertEqual(self._fetch(401, 410, self.DATA),
                         (["first", "second", "third"], self.DATA))

    def test_a_place_with_another_file_is_not_believed(self):
        other = bytes(len(self.DATA))
        self.assertEqual(self._fetch(404, other, self.DATA),
                         (["first", "second", "third"], self.DATA))
        asked, problem = self._fetch(*[404, 404] + [other] * 4)
        self.assertEqual(asked, ["first", "second"] + ["third"] * 4)
        self.assertIn("checksum mismatch", str(problem))

    def test_no_internet_is_not_tried_at_every_place(self):
        asked, problem = self._fetch(*[OSError("offline")] * 4)
        self.assertEqual((asked, str(problem)), (["first"] * 4, "offline"))
        asked, problem = self._fetch(503, self.DATA)
        self.assertEqual((asked, problem), (["first"] * 2, self.DATA))

    def test_the_speech_models_have_several_places_and_every_file_a_checksum(self):
        for spec in (*models.ASR_MODELS.values(), *models.LLM_MODELS.values()):
            for f in spec.files:
                self.assertRegex(f.sha256, r"^[0-9a-f]{64}$", f.name)
            for _repo, revision in spec.sources:
                self.assertRegex(revision, r"^[0-9a-f]{40}$")
            self.assertEqual(len({repo for repo, _rev in spec.sources}), len(spec.sources))
        for spec in models.ASR_MODELS.values():
            self.assertGreaterEqual(len(spec.mirrors), 3)

    def _check(self, answer):
        spec = importlib.util.spec_from_file_location("check_sources",
                                                      WIN / "tests/check_sources.py")
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        check.ask = answer
        with mock.patch("builtins.print") as out:
            return check.main(), " ".join(str(c.args[0]) for c in out.call_args_list)

    def test_the_build_notices_when_a_model_has_no_place_left(self):
        self.assertEqual(self._check(lambda _url: (302, {}))[0], 0)
        self.assertEqual(self._check(lambda _url: (0, {}))[0], 0)          # no answer: no verdict
        code, said = self._check(lambda url: (404 if "istupakov" in url else 302, {}))
        self.assertEqual(code, 0)
        self.assertIn("::warning::", said)
        for gone in ("parakeet-tdt-0.6b-v3", "Qwen2.5-3B", "mlx-community/Qwen"):
            code, said = self._check(lambda url, gone=gone: (404 if gone in url else 302, {}))
            self.assertEqual(code, 1, gone)
        wrong = {"X-Linked-Size": "5", "X-Linked-ETag": '"' + "0" * 64 + '"'}
        self.assertEqual(self._check(lambda _url: (302, wrong))[0], 1)


class SilentUninstallNeverAsks(unittest.TestCase):
    """/SUPPRESSMSGBOXES silences SuppressibleMsgBox only; a plain MsgBox in
    the installer's [Code] left the CI's silent uninstall waiting an hour."""

    def test_installer_code_uses_only_suppressible_message_boxes(self):
        iss = (Path(__file__).resolve().parents[1] / "packaging" / "installer.iss").read_text(
            encoding="utf-8-sig")
        code = iss.split("[Code]", 1)[1]
        code = re.sub(r"\{[^}]*\}", "", code)              # drop { comments }
        self.assertNotRegex(code, r"(?<!Suppressible)\bMsgBox\s*\(")
        for call in re.findall(r"SuppressibleMsgBox\((.*?)\)\s*=", code, re.S):
            self.assertRegex(call, r",\s*ID(NO|YES|OK|CANCEL)\s*$", call)  # silent answer given

    def test_it_ends_only_the_app_itself(self):
        """taskkill /T also ends what the app has started: the browser with the download
        page, and with it the installer that was opened from there."""
        iss = (Path(__file__).resolve().parents[1] / "packaging" / "installer.iss").read_text(
            encoding="utf-8-sig")
        ends = re.findall(r"/F[^'\"]*/IM frutflow\.exe", iss)
        self.assertEqual(ends, ["/F /IM frutflow.exe"] * 2)

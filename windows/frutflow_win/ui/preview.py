"""Render every window to PNG files without a running app.

Two uses:
  * CI on real Windows: `frutflow.exe --selftest-ui DIR` renders each screen
    with Windows' own fonts and DPI, so the screenshots can be checked before
    a release reaches anyone.
  * Development on the Mac: `python -m frutflow_win.ui.preview OUTDIR [names]`
    renders the same screens to compare with the macOS reference renders.

Nothing here touches the real ~/.flowdictate: every flow.*_PATH points into a
scratch folder seeded with neutral sample data first.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import flow


class _FakeRecorder:
    recording = False
    level = 0.05


class _FakeTranscriber:
    model_name = "mlx-community/parakeet-tdt-0.6b-v2"


class FakeApp:
    """Just enough of WinFlowApp for the windows to render."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.hotkey_name = cfg["hotkey"]
        self.recorder = _FakeRecorder()
        self.transcriber = _FakeTranscriber()
        self._locked = False
        self._tap_ok = True
        self._last_glyph = "🎙️"

    def apply_hotkey(self, name):
        self.hotkey_name = name
        self.cfg["hotkey"] = name
        return True

    def toggle_from_ui(self):
        pass

    def _request_capture(self, begin):
        pass

    def request_repair_preload(self):
        pass

    def _transcribe_path(self, path):
        return ("Thanks for sending the samples over. The mango batch tasted great.", None)


def seed(tmp: Path) -> None:
    """Point every flow path at `tmp` and fill it with neutral sample data."""
    flow.CONFIG_DIR = tmp
    flow.CONFIG_PATH = tmp / "config.json"
    flow.HISTORY_PATH = tmp / "history.json"
    flow.STATS_PATH = tmp / "stats.json"
    flow.CORRECTIONS_PATH = tmp / "corrections.json"
    flow.CORRECTION_EXAMPLES_PATH = tmp / "correction_examples.json"
    flow.VOCAB_PATH = tmp / "vocab.json"
    now = time.time()
    hist = [
        {"text": "Let's meet at the warehouse at nine tomorrow morning.", "ts": now - 5,
         "app": "Notepad", "delivered": True},
        {"text": "Sounds good, see you at 3", "ts": now - 120, "app": "Slack",
         "delivered": True, "original": "sounds good see you at three"},
        {"text": "- Restock passion fruit\n- Confirm the co-packer slot\n- Send invoices",
         "ts": now - 720, "app": "OneNote", "delivered": True,
         "original": "restock passion fruit confirm the co-packer slot send invoices"},
        {"text": "Ship the Vercel preview and ping the team when it is live.",
         "ts": now - 2400, "app": "Windows Terminal", "delivered": False},
        {"text": "Hi Henrik,\n\nThanks for sending the samples over. The mango batch tasted "
                 "great and the texture is exactly right.\n\nCould you send the spec sheet "
                 "by Friday?\n\nThanks,\nSam", "ts": now - 10800, "app": "Outlook",
         "delivered": True, "original": "hi henrik thanks for sending the samples over"},
        {"text": "Remind me to call the co-packer in Austin about the second run.",
         "ts": now - 90000, "app": "Microsoft Edge", "delivered": True},
        {"text": "The new pricing page goes live on Thursday.", "ts": now - 400000,
         "app": "Microsoft Word", "delivered": True},
    ]
    # On disk history is oldest first (record_history appends; load reverses).
    flow.HISTORY_PATH.write_text(json.dumps(list(reversed(hist)), ensure_ascii=False),
                                 encoding="utf-8")
    flow.STATS_PATH.write_text(json.dumps({"dictations": 1284, "words": 40210,
                                           "spoken_seconds": 16000.0,
                                           "typed_seconds": 61000.0,
                                           "saved_seconds": 45360.0, "updated": now}),
                               encoding="utf-8")
    flow.CORRECTIONS_PATH.write_text(json.dumps({"Versal": "Vercel", "fruit flow": "früt Flow",
                                                 "co packer": "co-packer",
                                                 "Henric": "Henrik", "get hub": "GitHub"},
                                                ensure_ascii=False), encoding="utf-8")
    flow.CORRECTION_EXAMPLES_PATH.write_text(json.dumps({
        "Versal": {"correct": "Vercel", "context": "deploying the preview", "app": "",
                   "count": 3, "updated": now},
        "Henric": {"correct": "Henrik", "context": "", "app": "Outlook", "count": 1,
                   "updated": now}}, ensure_ascii=False), encoding="utf-8")
    cfg = dict(flow.DEFAULT_CONFIG)
    cfg["cleanup"] = "local"
    cfg["app_profiles"] = [
        {"app": "Outlook", "bundle_id": "olk.exe", "style": "email"},
        {"app": "Slack", "bundle_id": "slack.exe", "style": "message"},
        {"app": "Windows Terminal", "bundle_id": "windowsterminal.exe",
         "cleanup": "none", "auto_space": False},
    ]
    flow.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


class FakeShell:
    """The Shell contract (see shell.py) with no tray, engine or downloads."""

    def __init__(self, cfg, app=True):
        from .shell import Bridge
        self.cfg = cfg
        self.bridge = Bridge()
        self.app = FakeApp(cfg) if app else None
        self.last_glyph = "🎙️"
        self.last_label = "● Idle"
        self.setup_label = ""
        self.error = ""
        self.first_run = False
        self.saved: list = []

    def save_setting(self, key, value):
        self.saved.append((key, value))
        self.cfg[key] = value
        return True

    newest = ""

    def update_title(self):
        return f"Download früt Flow {self.newest}…" if self.newest else ""

    def model_state(self):
        from .. import models
        out = {}
        for spec in list(models.ASR_MODELS.values()) + list(models.LLM_MODELS.values()):
            inst = spec.key in ("mlx-community/parakeet-tdt-0.6b-v2",
                                "mlx-community/Qwen2.5-1.5B-Instruct-4bit")
            out[spec.key] = {"installed": inst, "downloading": False, "done": 0,
                             "total": spec.size, "error": ""}
        return out

    def download_model(self, spec):
        pass

    def forget_window(self, key):
        pass

    def __getattr__(self, name):
        if name.startswith(("show_", "open_")) or name in (
                "restart", "quit", "teach_word", "toggle_record_from_ui",
                "invalidate_popover", "rebuild_windows"):
            return lambda *a, **k: None
        raise AttributeError(name)


def _grab(widget, path: Path, size=None) -> None:
    if size is not None:
        widget.resize(*size)
    widget.ensurePolished()
    lay = widget.layout()
    if lay is not None:
        lay.activate()
    pm = widget.grab()
    pm.save(str(path))
    print(f"wrote {path}", flush=True)


def render(qapp, outdir: str, names=None, theme_name: str = "dark") -> int:
    from . import theme as T
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="frutflow-preview-"))
    seed(tmp)
    T.set_preference(theme_name)
    cfg = flow.load_config()
    shell = FakeShell(cfg)
    names = names or ["popover", "hud", "settings", "history", "transcribe", "onboarding"]
    suffix = f"-{theme_name}"
    failures = 0
    for name in names:
        try:
            if name == "popover":
                from .popover import Popover
                for mode in ("hold", "toggle"):
                    cfg["mode"] = mode
                    _grab(Popover(shell), out / f"popover-{mode}.png")
                cfg["mode"] = "hold"
                shell.newest = "9.9.9"
                _grab(Popover(shell), out / "popover-update.png")
                shell.newest = ""
            elif name == "hud":
                from .hud import Hud
                hud = Hud(shell)
                hud.state = "listening"
                hud._hint = hud._hint_text()
                hud._shown = [0.1, 0.2, 0.5, 0.8, 0.6, 0.9, 0.4, 0.7, 1.0, 0.6, 0.3, 0.8,
                              0.5, 0.9, 0.7, 0.4, 0.6, 0.8, 0.5, 0.3, 0.7, 0.9, 0.4, 0.2, 0.6]
                hud._clock = "0:07"
                _grab(hud, out / "hud-listening.png")
                hud.state = "transcribing"
                _grab(hud, out / "hud-transcribing.png")
            elif name == "settings":
                from .settings import SettingsWindow
                w = SettingsWindow(shell)
                for pane in w.pane_names():
                    w.show_pane(pane)
                    _grab(w, out / f"settings-{pane.lower()}{suffix}.png")
            elif name == "history":
                from .history import HistoryWindow
                _grab(HistoryWindow(shell), out / f"history{suffix}.png")
            elif name == "transcribe":
                from .transcribe import TranscribeWindow
                w = TranscribeWindow(shell)
                _grab(w, out / "transcribe-empty.png")
                if hasattr(w, "show_result"):
                    w.show_result("Voice Memo 14.m4a", 83.0,
                                  "Thanks for sending the samples over. The mango batch "
                                  "tasted great and the texture is exactly right.")
                    _grab(w, out / "transcribe-result.png")
            elif name == "onboarding":
                from .onboarding import OnboardingWindow
                w = OnboardingWindow(shell)
                for i in range(w.step_count()):
                    w.go_to(i)
                    _grab(w, out / f"onboarding-{i + 1}{suffix}.png")
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            print(f"FAILED {name}: {e}", flush=True)
            failures += 1
    return 1 if failures else 0


def render_all(qapp, outdir: str) -> int:
    code = render(qapp, outdir, theme_name="dark")
    code |= render(qapp, outdir, ["settings", "history", "onboarding"], theme_name="light")
    return code


if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication
    from .. import platform_bind
    platform_bind.install()
    app = QApplication(sys.argv[:1])
    sys.exit(render(app, sys.argv[1], sys.argv[2:] or None,
                    theme_name=os.environ.get("FRUT_THEME", "dark")))

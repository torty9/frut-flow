"""Entry point: `frutflow.exe` (installed) or `python -m frutflow_win` (source).

Startup order matters: logging first (a windowed exe has no console, so every
print would vanish), then the Windows bindings into flow.py, then the single-
instance check, and only then Qt and the models.
"""

from __future__ import annotations

import argparse
import faulthandler
import io
import json
import os
import sys
import threading
import time
from pathlib import Path

from . import __version__  # also puts flow.py on sys.path

import flow  # noqa: E402

from . import platform_bind  # noqa: E402

LOG_MAX_BYTES = 5 * 1024 * 1024


class _TimestampedLog(io.TextIOBase):
    """Line-buffered log file that stamps each line with the wall-clock time."""

    def __init__(self, fh):
        self._fh = fh
        self._bol = True
        self._lock = threading.Lock()

    def write(self, s):
        if not s:
            return 0
        with self._lock:
            parts = []
            for chunk in s.splitlines(keepends=True):
                if self._bol:
                    parts.append(time.strftime("%H:%M:%S "))
                parts.append(chunk)
                self._bol = chunk.endswith("\n")
            try:
                self._fh.write("".join(parts))
                self._fh.flush()
            except (OSError, ValueError):   # disk full or closed: lose the line, not
                pass                        # the capture thread that printed it
        return len(s)

    def flush(self):
        try:
            self._fh.flush()
        except (OSError, ValueError):
            pass

    def fileno(self):
        return self._fh.fileno()

    @property
    def encoding(self):
        return "utf-8"

    def writable(self):
        return True


def log_path() -> Path:
    return flow.CONFIG_DIR / "flow.log"


def setup_logging(to_console: bool) -> None:
    flow._secure_dir()
    path = log_path()
    try:
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            os.replace(path, path.with_name("flow.log.1"))
    except OSError:
        pass
    fh = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    faulthandler.enable(file=fh)
    if not to_console or sys.stdout is None:
        log = _TimestampedLog(fh)
        sys.stdout = log
        sys.stderr = log
    import platform
    print(f"[flow] ---- früt Flow {__version__} for Windows "
          f"(Windows {platform.version()}, Python {platform.python_version()}, "
          f"pid {os.getpid()}) ----", flush=True)


def wait_for_pid(pid: int, timeout: float = 20.0) -> None:
    """A restart's new process waits for the old one to let go of the mic,
    the hook and the single-instance lock."""
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32")
        SYNCHRONIZE = 0x00100000
        h = k32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if h:
            k32.WaitForSingleObject(h, int(timeout * 1000))
            k32.CloseHandle(h)
    except Exception:  # noqa: BLE001
        time.sleep(1.5)


def parse_args(argv):
    p = argparse.ArgumentParser(prog="frutflow", description="früt Flow — local voice dictation")
    p.add_argument("--autostart", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--relaunch", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--wait-pid", type=int, default=0, help=argparse.SUPPRESS)
    p.add_argument("--console", action="store_true",
                   help="log to this console instead of flow.log")
    p.add_argument("--debug", action="store_true", help="log every key event")
    p.add_argument("--settings", action="store_true", help="open Settings on start")
    p.add_argument("--transcribe", metavar="FILE",
                   help="transcribe an audio file and print the text")
    p.add_argument("--try", dest="try_text", metavar="TEXT",
                   help="run TEXT through the cleanup pipeline and print the result")
    p.add_argument("--style", default=None, help="with --try: a writing style")
    p.add_argument("--selftest", metavar="WAV",
                   help="(CI) load the models, transcribe WAV, clean it, write --out")
    p.add_argument("--selftest-ui", metavar="DIR",
                   help="(CI) render every window to PNGs in DIR and exit")
    p.add_argument("--out", metavar="JSON", help="where --selftest writes its report")
    return p.parse_args(argv)


def _check_updates(report: dict) -> None:
    """For --selftest: can the built app ask GitHub for the newest version?"""
    try:
        import certifi
        import ssl
        ssl.create_default_context(cafile=certifi.where())
    except Exception as e:  # noqa: BLE001
        report["certifi_error"] = f"{type(e).__name__}: {e}"
    try:
        report["newest_release"] = flow._newest_release()
    except Exception as e:  # noqa: BLE001
        report["newest_release_error"] = f"{type(e).__name__}: {e}"


def run_selftest(args) -> int:
    """CI: the whole text pipeline on a real recording, no mic, no UI."""
    import numpy as np
    import wave
    from . import engines, models
    report: dict = {"version": __version__, "ok": False,
                    "frozen": bool(getattr(sys, "frozen", False)),
                    "utf8_mode": bool(sys.flags.utf8_mode)}
    try:
        cfg = flow.load_config()
        cfg = {**cfg, "cleanup": "local", "style": "verbatim"}
        t0 = time.monotonic()
        for spec in (models.asr_spec(flow._resolve_parakeet_model(cfg)),
                     models.llm_spec(cfg["local_repair_model"])):
            models.ensure(spec)
        report["download_s"] = round(time.monotonic() - t0, 1)
        t0 = time.monotonic()
        tr = engines.build_transcriber(cfg)
        report["asr_load_s"] = round(time.monotonic() - t0, 1)
        with wave.open(args.selftest) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            rate = w.getframerate()
        audio = pcm.astype(np.float32) / 32768.0
        if rate != flow.SAMPLE_RATE:
            idx = np.linspace(0, len(audio) - 1, int(len(audio) * flow.SAMPLE_RATE / rate))
            audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
        t0 = time.monotonic()
        raw = tr.transcribe(audio)
        report["asr_s"] = round(time.monotonic() - t0, 2)
        report["raw"] = raw
        t0 = time.monotonic()
        report["local"] = str(flow.clean(raw, cfg, {"app": "Notepad"}))
        report["local_s"] = round(time.monotonic() - t0, 2)
        for style in ("polish", "email", "notes"):
            t0 = time.monotonic()
            res = flow.clean(raw, {**cfg, "style": style}, {"app": "Notepad"})
            report[style] = str(res)
            report[f"{style}_applied"] = getattr(res, "style", "verbatim")
            report[f"{style}_s"] = round(time.monotonic() - t0, 2)
        # Whether the words are right is check_selftest.py's call (CI may feed
        # noise when it has no text-to-speech voice); "ok" means nothing broke.
        report["ok"] = True
    except Exception as e:  # noqa: BLE001
        import traceback
        report["error"] = f"{type(e).__name__}: {e}"
        report["traceback"] = traceback.format_exc()
    finally:
        rep = flow._LOCAL_REPAIRER
        if rep is not None:
            rep.close()
    _check_updates(report)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text, flush=True)
    return 0 if report["ok"] else 1


def run_try(args) -> int:
    cfg = flow.load_config()
    if args.style:
        cfg = {**cfg, "style": args.style}
    print("in : " + args.try_text)
    print("out: " + str(flow.clean(args.try_text, cfg)))
    rep = flow._LOCAL_REPAIRER
    if rep is not None:
        rep.close()
    return 0


def run_transcribe(args) -> int:
    from . import audiofile, engines
    cfg = flow.load_config()
    audio = audiofile.load(args.transcribe)
    tr = engines.build_transcriber(cfg)
    print(str(flow.clean(tr.transcribe(audio), {**cfg, "style": "verbatim"},
                         record=True)))
    rep = flow._LOCAL_REPAIRER
    if rep is not None:
        rep.close()
    return 0


def use_home(path: str) -> None:
    """FRUTFLOW_HOME: keep config, history, corrections and the log in another
    folder (testing a build without touching your real ~/.flowdictate)."""
    home = Path(path).expanduser()
    home.mkdir(parents=True, exist_ok=True)
    for name in ("CONFIG_PATH", "CODE_DIR_PATH", "INSTANCE_LOCK_PATH", "VOCAB_PATH",
                 "CORRECTIONS_PATH", "CORRECTION_EXAMPLES_PATH", "HISTORY_PATH",
                 "STATS_PATH", "UPDATE_PATH"):
        setattr(flow, name, home / getattr(flow, name).name)
    flow.CONFIG_DIR = home


def main(argv=None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if os.environ.get("FRUTFLOW_HOME"):
        use_home(os.environ["FRUTFLOW_HOME"])
    if args.wait_pid:
        wait_for_pid(args.wait_pid)
    one_shot = bool(args.selftest or args.try_text is not None or args.transcribe)
    setup_logging(to_console=args.console or one_shot)
    platform_bind.install()
    if args.selftest:
        return run_selftest(args)
    if args.try_text is not None:
        return run_try(args)
    if args.transcribe:
        return run_transcribe(args)

    from . import winplat
    if not args.selftest_ui and not winplat.claim_single_instance():
        print("[flow] früt Flow is already running — asking it to show itself.",
              flush=True)
        from .ui import shell
        shell.signal_running_instance()
        return 0
    from .ui import shell
    return shell.run(args)


if __name__ == "__main__":
    sys.exit(main())

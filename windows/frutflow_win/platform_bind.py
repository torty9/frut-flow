"""Point flow.py's macOS-specific helpers at their Windows counterparts.

flow.py is ONE file shared by both builds: the dictation pipeline in it (the
recording lifecycle, the transcription worker, cleanup, writing styles, the
faithfulness guard, corrections, fuzzy name repair, voice undo, learning from
edits, history and stats) is platform-neutral Python. What it touches of the
OS goes through a small set of module-level helpers. install() rebinds exactly
those names, once, before anything runs — FlowApp and clean() look them up at
call time, so they reach the Windows versions without a line of flow.py
changing.

tests/test_core.py (SharedCodeStaysPortable) checks that every name rebound
here still exists in flow.py, then follows calls from every FlowApp method the
Windows build reuses and fails if anything reachable touches macOS without
being rebound here, so a Mac-side change can't silently break Windows.
"""

from __future__ import annotations

import gzip
import os
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import flow

from . import __version__, engines, hotkeys, sounds, uia, winplat

# Windows exe names for the styles Settings ▸ Apps suggests (flow.py's table
# holds macOS bundle ids; on Windows an app's id is its exe file name).
SUGGESTED_APP_STYLES = {
    "email": ("outlook.exe", "olk.exe", "thunderbird.exe", "hxoutlook.exe",
              "mailbird.exe", "emclient.exe"),
    "message": ("slack.exe", "ms-teams.exe", "teams.exe", "discord.exe",
                "whatsapp.exe", "whatsapp.root.exe", "telegram.exe", "signal.exe",
                "messenger.exe"),
    "notes": ("onenote.exe", "obsidian.exe", "notion.exe", "evernote.exe",
              "logseq.exe", "joplin.exe", "todo.exe"),
}

# Names install() replaces; the guard test checks reused code against it.
REBOUND = (
    "_focused_app_name", "_focused_app_info", "capture_dictation_context",
    "_ax_focused_element", "_ax_read_value", "_ax_read_selected_range", "_ax_trusted", "_secure_input_active",
    "_trust_probe", "_pbcopy", "_pbpaste", "_clip_set", "_clip_snapshot",
    "_clip_restore", "_clip_change_count", "_send_paste", "_send_backspaces",
    "_composed_len", "insert_text", "play", "_get_local_repairer",
    "build_transcriber", "_clear_mlx_cache", "_load_english_wordlist",
    "_relaunch_app_detached", "_display_is_awake", "relative_time",
    "_stop_hang_diagnostics",
    "ensure_microphone_access", "_load_audio_file", "_write_private_text", "_this_version",
    "_dollars_at_home",
)


def data_dir() -> Path:
    """Bundled data: next to the exe when frozen, else windows/data."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "data"
    return Path(__file__).resolve().parents[1] / "data"


def _load_english_wordlist() -> None:
    """flow._load_english_wordlist for Windows: the same web2 wordlist the Mac
    reads from /usr/share/dict (public domain), bundled because Windows has
    none. Case matters — capitalized entries are the names it knows."""
    entries: list[str] = []
    try:
        with gzip.open(data_dir() / "web2.txt.gz", "rt", encoding="utf-8",
                       errors="ignore") as fh:
            entries = [w.strip() for w in fh if w.strip()]
    except OSError as e:
        print(f"[flow] wordlist unavailable ({e}); name repair is more cautious.",
              flush=True)
    flow._ENGLISH_WORDS = frozenset(w.lower() for w in entries)
    flow._ENGLISH_PROPER_NOUNS = frozenset(w.lower() for w in entries if w[:1].isupper())
    flow._ENGLISH_ONLY_NAMES = flow._ENGLISH_PROPER_NOUNS.difference(entries)


def _dollars_at_home() -> bool:
    """flow._dollars_at_home for Windows: the currency of the region you set."""
    code = winplat.home_currency()
    return not code or code in flow._DOLLAR_COUNTRIES


def _focused_app_info():
    try:
        app = winplat.foreground_app()
    except Exception:  # noqa: BLE001
        return None, None, None
    if app is None:
        return None, None, None
    return app.name, app.app_id, app.pid


def _focused_app_name():
    return _focused_app_info()[0]


def capture_dictation_context(pid) -> dict:
    """flow.capture_dictation_context for Windows: the foreground window's
    title and the focused field's text, bounded the same way. Never raises."""
    out = {"field": "", "title": ""}
    if not pid:
        return out
    try:
        app = winplat.foreground_app()
        if app is not None and app.pid == pid:
            out["title"] = (app.title or "")[:300]
        val = uia.focused_text_for_pid(pid, flow._CONTEXT_MAX_FIELD_CHARS)
        if val:
            head, tail = flow._CONTEXT_KEEP_HEAD, flow._CONTEXT_KEEP_TAIL
            if len(val) > head + tail:
                val = val[:head] + "\n" + val[-tail:]
            out["field"] = val
    except Exception:  # noqa: BLE001  context is a bonus; never cost a dictation
        pass
    return out


def _grapheme_count(s: str) -> int:
    """Backspaces needed to delete `s`: one per user-perceived character.

    Combining marks and joiners ride on the character before them, so a
    decomposed é or a family emoji is one press. Erring low is the safe side:
    a straggler is left behind rather than a character of the user's text
    eaten (same rule as the macOS build's NSString count)."""
    n = 0
    join_next = False
    for ch in s:
        cp = ord(ch)
        if join_next:
            join_next = False
            continue
        if unicodedata.combining(ch) or 0xFE00 <= cp <= 0xFE0F or 0x1F3FB <= cp <= 0x1F3FF:
            continue
        if cp == 0x200D:            # zero-width joiner: glue the next char on
            join_next = True
            continue
        n += 1
    return n


_ORIG_INSERT_TEXT = flow.insert_text
_ORIG_RELATIVE_TIME = flow.relative_time


def insert_text(text: str, cfg: dict) -> bool:
    """flow.insert_text for Windows. "type" types Unicode key events itself
    (flow.py's branch drives pynput with macOS assumptions); "paste" and
    "clipboard" run flow.py's own logic over the rebound clipboard/keys."""
    if text and cfg.get("insert_method") == "type":
        try:
            if winplat.type_text(text):
                return True
        except Exception as e:  # noqa: BLE001
            print(f"[flow] typing failed ({e}).", flush=True)
        winplat.clip_set_text(text, transient=False)
        print("[flow] couldn't type into this window — text left on the clipboard "
              "(press Ctrl+V).", flush=True)
        return False
    return _ORIG_INSERT_TEXT(text, cfg)


def relative_time(ts, now=None) -> str:
    out = _ORIG_RELATIVE_TIME(ts, now)
    if out:
        return out
    try:   # flow.py's "%b %-d" is glibc/BSD only; Windows strftime rejects it
        b = time.localtime(float(ts))
        return f"{time.strftime('%b', b)} {b.tm_mday}"
    except Exception:  # noqa: BLE001
        return ""


def _write_private_text(path: Path, payload: str) -> None:
    """flow._write_private_text with Windows' file locking in mind.

    os.replace onto a file that another process has open (Windows Defender
    scanning the file we wrote a moment ago, a backup tool, an editor) fails
    with PermissionError on Windows, where POSIX would just swap the inode.
    The lock lasts milliseconds, so retry briefly instead of losing a history
    entry or a setting."""
    import tempfile
    flow._secure_dir()
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.025 * (attempt + 1))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _stop_hang_diagnostics() -> None:
    """flow._stop_hang_diagnostics for Windows: a microphone stop passed
    Recorder.STOP_TIMEOUT, so log every Python thread's stack. The Mac also
    has /usr/bin/sample record the native stacks; Windows has no stock twin,
    so that part is left out. Formatted in Python (not faulthandler) because
    the log stream here has no file descriptor. Never raises."""
    try:
        import threading
        import traceback
        names = {t.ident: t.name for t in threading.enumerate()}
        lines = ["[flow] thread stacks while the microphone stop hangs:"]
        for tid, frame in sys._current_frames().items():
            lines.append(f"--- thread {names.get(tid, tid)}")
            lines.append("".join(traceback.format_stack(frame)).rstrip())
        print("\n".join(lines), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[flow] couldn't dump the thread stacks ({e}).", flush=True)


def relaunch_detached(delay: float = 1.0) -> None:
    """Start a fresh früt Flow once this process has exited."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
    else:
        cmd = [sys.executable, "-X", "utf8", "-m", "frutflow_win"]
    cmd += ["--wait-pid", str(os.getpid()), "--relaunch"]
    flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    env = dict(os.environ)
    if not getattr(sys, "frozen", False):
        env["PYTHONPATH"] = os.pathsep.join(
            [str(Path(__file__).resolve().parents[1])]
            + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
    subprocess.Popen(cmd, creationflags=flags, close_fds=True, env=env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


_INSTALLED = False


def install() -> None:
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    f = flow
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        # flow.py reads its JSON with Path.read_text() and no encoding, which on
        # Windows means the legacy ANSI code page: "früt" in a config written
        # as UTF-8 would come back garbled and be saved that way. The installed
        # app runs in UTF-8 mode (packaging/frutflow.spec); a source run must
        # too: python -X utf8 -m frutflow_win.
        raise SystemExit("früt Flow needs Python's UTF-8 mode on Windows: "
                         "run it with  python -X utf8 -m frutflow_win")
    hotkeys.install(f)
    f._write_private_text = _write_private_text
    # Hold Ctrl + Windows: both keys are on every keyboard (many new laptops
    # replaced Right Ctrl with a Copilot key), the pair does nothing by itself
    # in Windows, and it isn't AltGr — Right Alt types @ € { on most non-US
    # layouts. Wispr Flow chose the same default. Settings can change it.
    f.DEFAULT_CONFIG["hotkey"] = "ctrl+cmd"
    f._SUGGESTED_APP_STYLES = SUGGESTED_APP_STYLES

    f._dollars_at_home = _dollars_at_home
    f._focused_app_name = _focused_app_name
    f._focused_app_info = _focused_app_info
    f.capture_dictation_context = capture_dictation_context
    f._ax_focused_element = uia.focused_element
    f._ax_read_value = uia.read_value
    f._ax_read_selected_range = lambda el: None   # unknown: undo keeps its tail check
    # Windows needs no permission to send keys or read UI Automation. The one
    # thing it refuses is typing into an app running as administrator, and it
    # refuses silently — so "may we send keys here?" (what _ax_trusted answers
    # for paste and voice undo) asks about the focused app's integrity level.
    # A refusal leaves the text on the clipboard, exactly like the Mac without
    # Accessibility.
    f._ax_trusted = lambda: not winplat.foreground_elevated()
    f._secure_input_active = lambda: False
    f._trust_probe = lambda: None
    f.ensure_microphone_access = lambda: None

    f._pbcopy = lambda text: winplat.clip_set_text(text, transient=False)
    f._pbpaste = winplat.clip_get_text
    f._clip_set = winplat.clip_set_text
    f._clip_snapshot = winplat.clip_snapshot
    f._clip_restore = winplat.clip_restore
    f._clip_change_count = winplat.clip_sequence
    f._send_paste = winplat.send_paste
    f._send_backspaces = winplat.send_backspaces
    f._composed_len = _grapheme_count
    f.insert_text = insert_text

    f.play = sounds.play
    f._get_local_repairer = engines.get_local_repairer
    f.build_transcriber = engines.build_transcriber
    f._clear_mlx_cache = lambda: 0
    f._load_english_wordlist = _load_english_wordlist
    f._relaunch_app_detached = relaunch_detached
    f._display_is_awake = lambda: True
    # Only the installed app looks for a newer version, not a run from the source.
    f._this_version = lambda: __version__ if getattr(sys, "frozen", False) else ""
    f._stop_hang_diagnostics = _stop_hang_diagnostics
    f.relative_time = relative_time
    from . import audiofile
    f._load_audio_file = audiofile.load

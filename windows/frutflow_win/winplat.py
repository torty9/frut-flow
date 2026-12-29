"""Windows system plumbing for früt Flow, through ctypes only.

Everything the macOS build gets from Quartz / AppKit / ApplicationServices has
its Windows counterpart here:

    Quartz CGEventTap          -> KeyboardHook (a WH_KEYBOARD_LL hook)
    CGEventPost Cmd-V / Delete -> send_paste() / send_backspaces() (SendInput)
    NSPasteboard               -> clip_* (the Win32 clipboard)
    NSWorkspace frontmost app  -> foreground_app()
    LaunchAgent                -> autostart_* (the HKCU Run key)

No third-party package is needed, so a missing wheel can never take the hotkey
or the paste down. Importing this module on another OS is harmless (the tests
run the pure-Python parts on macOS); calling into it there raises OSError.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    version = ctypes.WinDLL("version", use_last_error=True)
else:  # pragma: no cover - lets the pure helpers import on macOS
    user32 = kernel32 = version = None

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
# stdcall callbacks on Windows; CFUNCTYPE elsewhere so the module imports (tests).
WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

# --------------------------------------------------------------------------
# Virtual-key codes (winuser.h)
# --------------------------------------------------------------------------

VK_BACK, VK_TAB, VK_RETURN = 0x08, 0x09, 0x0D
VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
VK_CAPITAL, VK_ESCAPE, VK_SPACE = 0x14, 0x1B, 0x20
VK_LWIN, VK_RWIN, VK_APPS = 0x5B, 0x5C, 0x5D
VK_LSHIFT, VK_RSHIFT = 0xA0, 0xA1
VK_LCONTROL, VK_RCONTROL = 0xA2, 0xA3
VK_LMENU, VK_RMENU = 0xA4, 0xA5
VK_OEM_3 = 0xC0            # ` ~ on US layouts — the hands-free lock key
VK_V = 0x56
# An unassigned virtual key. Pressing it while Alt or Win is down "uses" that
# modifier, so releasing it no longer opens the app's menu bar (Alt) or the
# Start menu (Win). AutoHotkey calls this the menu mask key.
VK_MASK = 0xE8

MODIFIER_VKS = frozenset({
    VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU,
    VK_LWIN, VK_RWIN, VK_SHIFT, VK_CONTROL, VK_MENU,
})
# Alt and Win do something on a lone press-and-release; Ctrl and Shift do not.
MASK_NEEDED_VKS = frozenset({VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN, VK_MENU})

# --------------------------------------------------------------------------
# Low-level keyboard hook
# --------------------------------------------------------------------------

WH_KEYBOARD_LL = 13
HC_ACTION = 0
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
WM_QUIT = 0x0012
LLKHF_EXTENDED, LLKHF_LOWER_IL_INJECTED = 0x01, 0x02
LLKHF_INJECTED, LLKHF_ALTDOWN, LLKHF_UP = 0x10, 0x20, 0x80
# Tags every event this process injects (dwExtraInfo of every SendInput key),
# so the hook can tell our own Ctrl-V, Backspaces and mask key from the user's
# keys — including keys OTHER software injects for the user (PowerToys
# Keyboard Manager, AutoHotkey, Remote Desktop, macro pads), which count.
FRUT_INJECT_TAG = 0x46525554   # "FRUT"
# On a layout with AltGr (German, French, Polish, ...) Windows turns one press
# of Right Alt into a fake Left Ctrl followed by Right Alt. The low-level hook
# sees that fake Left Ctrl with this scan code (0x1D with bit 9 set); a real
# Left Ctrl is plain 0x1D.
ALTGR_FAKE_LCTRL_SCAN = 0x21D


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


HOOKPROC = WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

if IS_WINDOWS:
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC,
                                         wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int,
                                      wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                   wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT,
                                          wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetTickCount.restype = wintypes.DWORD
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD


class KeyEvent:
    """One decoded key event, as the hook hands it to früt Flow."""

    __slots__ = ("vk", "scan", "down", "injected", "ours", "extended", "repeat",
                 "time")

    def __init__(self, vk, scan, down, injected, ours, extended, repeat, time=0):
        self.vk, self.scan, self.down = vk, scan, down
        self.injected, self.ours, self.extended = injected, ours, extended
        self.repeat = repeat
        self.time = time            # the event's own timestamp (ms, GetTickCount)

    def __repr__(self):  # flow.log debug lines
        return (f"KeyEvent(vk=0x{self.vk:02X} scan=0x{self.scan:X} "
                f"{'down' if self.down else 'up'}{' repeat' if self.repeat else ''}"
                f"{' injected' if self.injected else ''}{' ours' if self.ours else ''})")


class KeyboardHook:
    """A WH_KEYBOARD_LL hook on its own thread with its own message loop.

    `handler(event) -> bool` runs on that thread for every key event in the
    session; returning True swallows the event. It must return fast: Windows
    skips a hook that takes longer than LowLevelHooksTimeout (a few hundred ms)
    and, after repeated timeouts, silently removes it. früt Flow's handler only
    flips flags and queues work, and the watchdog reinstalls a hook that has
    gone quiet (see `last_event_tick`).
    """

    def __init__(self, handler):
        self._handler = handler
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._hook = None
        self._proc = HOOKPROC(self._callback)   # keep a reference for the hook's life
        self._ready = threading.Event()
        self._down: set[int] = set()            # physical keys held, for repeat detection
        self.installed = False
        self.last_event_tick = 0                # GetTickCount() of the last event seen
        self.error = ""

    def start(self, timeout: float = 3.0) -> bool:
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="frutflow-keyhook",
                                        daemon=True)
        self._thread.start()
        self._ready.wait(timeout)
        return self.installed

    def stop(self) -> None:
        tid = self._thread_id
        if tid:
            user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(2.0)
        self._thread = None
        self._thread_id = 0

    def _run(self) -> None:
        try:
            self._thread_id = kernel32.GetCurrentThreadId()
            hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc,
                                            kernel32.GetModuleHandleW(None), 0)
        except Exception as e:  # noqa: BLE001  (e.g. not on Windows)
            hook = None
            self.error = str(e)
        if not hook:
            self.error = self.error or (
                f"SetWindowsHookExW failed (error {ctypes.get_last_error()})")
            self.installed = False
            self._ready.set()
            return
        self._hook = hook
        self.installed = True
        self.last_event_tick = kernel32.GetTickCount()
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnhookWindowsHookEx(hook)
            self._hook = None
            self.installed = False

    def _callback(self, n_code, w_param, l_param):
        if n_code == HC_ACTION:
            try:
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                vk = int(kb.vkCode)
                flags = int(kb.flags)
                injected = bool(flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED))
                ours = injected and int(kb.dwExtraInfo) == FRUT_INJECT_TAG
                if not injected:
                    self.last_event_tick = kernel32.GetTickCount()
                repeat = False
                if not ours:      # remapped keys (injected by others) repeat too
                    if down:
                        repeat = vk in self._down
                        self._down.add(vk)
                    else:
                        self._down.discard(vk)
                ev = KeyEvent(vk, int(kb.scanCode), down, injected, ours,
                              bool(flags & LLKHF_EXTENDED), repeat, int(kb.time))
                if self._handler(ev):
                    return 1
            except Exception as e:  # noqa: BLE001  never let the hook die
                print(f"[flow] key hook error: {e}", flush=True)
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def forget_held_keys(self) -> None:
        """Drop the held-key memory (after a wake, a lock screen, or a rebind,
        when a key-up may have gone to another desktop)."""
        self._down.clear()


# --------------------------------------------------------------------------
# SendInput
# --------------------------------------------------------------------------

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x0001, 0x0002
KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x0004, 0x0008


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


if IS_WINDOWS:
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.MapVirtualKeyW.restype = wintypes.UINT
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short

# Keys whose scan code needs the E0 prefix (KEYEVENTF_EXTENDEDKEY).
_EXTENDED_VKS = frozenset({
    VK_RCONTROL, VK_RMENU, VK_LWIN, VK_RWIN, VK_APPS,
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,   # PgUp PgDn End Home arrows
    0x2D, 0x2E, 0x6F, 0x90, 0x2C,                     # Ins Del Num/ NumLock PrtSc
})


def _key_input(vk: int, up: bool = False) -> INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in _EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF   # MAPVK_VK_TO_VSC
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0,
                        dwExtraInfo=FRUT_INJECT_TAG)
    return inp


def _unicode_input(code_unit: int, up: bool = False) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=0, wScan=code_unit,
                        dwFlags=KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0),
                        time=0, dwExtraInfo=FRUT_INJECT_TAG)
    return inp


def _send(inputs: list) -> int:
    if not inputs:
        return 0
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        # 0 means another process blocked it: UIPI (the target runs as
        # administrator and we don't) or the secure desktop (UAC, lock screen).
        print(f"[flow] SendInput delivered {sent}/{len(inputs)} events "
              f"(error {ctypes.get_last_error()}).", flush=True)
    return sent


def home_currency() -> str:
    """The currency of the region set in Windows, as "USD" or "EUR"; "" if Windows doesn't say."""
    if kernel32 is None:
        return ""
    buf = ctypes.create_unicode_buffer(16)
    try:
        kernel32.GetLocaleInfoEx(None, 0x15, buf, len(buf))        # LOCALE_SINTLSYMBOL
    except Exception:  # noqa: BLE001
        return ""
    return buf.value.strip()[:3].upper()


def key_is_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _held_modifiers() -> list[int]:
    """Side-specific modifier keys physically held right now."""
    return [vk for vk in (VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL,
                          VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN)
            if key_is_down(vk)]


def send_mask_key() -> None:
    """Tap the unassigned mask key so a lone Alt/Win press is not 'lone'."""
    _send([_key_input(VK_MASK), _key_input(VK_MASK, up=True)])


def paste_blocked_reason() -> str | None:
    """Why a synthetic Ctrl+V can't reach the focused window right now, or None.

    Two things stop it, and SendInput doesn't reliably say so: the secure
    desktop (lock screen, UAC prompt, Ctrl+Alt+Del) has the input, or the
    focused window runs at a higher integrity level than us (an app started
    "as administrator" — UIPI drops our keys while SendInput reports success).
    Unsure counts as reachable: then the paste is tried."""
    try:
        if on_secure_desktop():
            return "the secure desktop (lock screen or UAC prompt) has the keyboard"
        if foreground_elevated():
            return "the focused app runs as administrator"
    except Exception:  # noqa: BLE001
        return None
    return None


def send_paste() -> bool:
    """Send exactly Ctrl+V to the focused window. True only when every key
    event went out to a window that can receive it; False when the paste was
    blocked (see paste_blocked_reason) or SendInput injected fewer events than
    asked — the caller then leaves the text on the clipboard.

    Any modifier the user is still holding (Shift, Alt, Win, the other Ctrl)
    would turn this into a different shortcut, so those are released first —
    the same thing the macOS build gets by setting ONLY the Command flag on its
    synthetic event. A released modifier is not pressed again: the user's own
    key-up lands harmlessly later."""
    blocked = paste_blocked_reason()
    if blocked:
        print(f"[flow] paste not sent: {blocked}.", flush=True)
        return False
    inputs = []
    for vk in _held_modifiers():
        if vk in (VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN):
            inputs.append(_key_input(VK_MASK))
            inputs.append(_key_input(VK_MASK, up=True))
        inputs.append(_key_input(vk, up=True))
    inputs += [_key_input(VK_LCONTROL), _key_input(VK_V),
               _key_input(VK_V, up=True), _key_input(VK_LCONTROL, up=True)]
    try:
        sent = _send(inputs)
    except Exception as e:  # noqa: BLE001
        print(f"[flow] SendInput failed: {e}", flush=True)
        return False
    return sent == len(inputs)


def send_backspaces(n: int) -> None:
    """Delete `n` characters left of the cursor. A small gap between presses
    keeps browsers and Electron apps from coalescing a long run of them."""
    for _ in range(max(0, int(n))):
        _send([_key_input(VK_BACK), _key_input(VK_BACK, up=True)])
        time.sleep(0.003)


def type_text(text: str) -> bool:
    """Type `text` as Unicode key events (the "type" insert method). Line
    breaks press Enter; everything else goes in as UTF-16 code units, so any
    character types regardless of the keyboard layout."""
    ok = True
    for mod in _held_modifiers():
        _send([_key_input(mod, up=True)])
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            batch = [_key_input(VK_RETURN), _key_input(VK_RETURN, up=True)]
        elif ch == "\t":
            batch = [_key_input(VK_TAB), _key_input(VK_TAB, up=True)]
        else:
            data = ch.encode("utf-16-le")
            units = [int.from_bytes(data[i:i + 2], "little")
                     for i in range(0, len(data), 2)]
            batch = [i for u in units
                     for i in (_unicode_input(u), _unicode_input(u, up=True))]
        ok = _send(batch) == len(batch) and ok
        time.sleep(0.001)
    return ok


# --------------------------------------------------------------------------
# Clipboard
# --------------------------------------------------------------------------

CF_TEXT, CF_BITMAP, CF_METAFILEPICT, CF_UNICODETEXT = 1, 2, 3, 13
CF_PALETTE, CF_ENHMETAFILE, CF_HDROP, CF_LOCALE = 9, 14, 15, 16
CF_OWNERDISPLAY, CF_DSPTEXT, CF_DSPBITMAP = 0x0080, 0x0081, 0x0082
CF_DSPMETAFILEPICT, CF_DSPENHMETAFILE = 0x0083, 0x008E
GMEM_MOVEABLE = 0x0002
HWND_MESSAGE = wintypes.HWND(-3)
# Formats whose data is a GDI handle rather than memory: they can't be copied
# as bytes. Windows synthesises CF_BITMAP from CF_DIB (which IS saved), so an
# image still comes back.
_HANDLE_FORMATS = frozenset({CF_BITMAP, CF_METAFILEPICT, CF_PALETTE, CF_ENHMETAFILE,
                             CF_OWNERDISPLAY, CF_DSPBITMAP, CF_DSPMETAFILEPICT,
                             CF_DSPENHMETAFILE})
# Synthesised from CF_UNICODETEXT on demand; restoring them as well would pin
# a stale ANSI copy next to the real text.
_SYNTHESISED_TEXT = frozenset({CF_TEXT, 7, CF_LOCALE})   # 7 = CF_OEMTEXT
# OLE's own bookkeeping formats point into the copying app's memory; written
# back by someone else they confuse that app (Excel, Word) on the next paste.
# The real data travels in the other formats, which are kept.
_OLE_PRIVATE = frozenset({"dataobject", "ole private data", "object descriptor",
                          "link source", "link source descriptor", "embed source",
                          "embedded object", "native", "ownerlink", "objectlink"})
_SNAPSHOT_MAX_BYTES = 64 * 1024 * 1024
_SNAPSHOT_BUDGET_S = 0.4

if IS_WINDOWS:
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardFormatNameW.argtypes = [wintypes.UINT, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClipboardFormatNameW.restype = ctypes.c_int
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL


class _OpenClipboard:
    """Open the clipboard for a message-only window of our own (SetClipboardData
    fails when the clipboard is opened without an owner window). Another app
    may hold the clipboard for a moment, so opening retries for ~0.5 s."""

    def __init__(self, attempts: int = 25):
        self.attempts = attempts
        self.hwnd = None

    def __enter__(self):
        self.hwnd = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0,
                                           HWND_MESSAGE, None, None, None)
        for _ in range(self.attempts):
            if user32.OpenClipboard(self.hwnd):
                return self
            time.sleep(0.02)
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        raise OSError(f"the clipboard is busy (error {ctypes.get_last_error()})")

    def __exit__(self, *exc):
        user32.CloseClipboard()
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
        return False


def _hglobal_from_bytes(data: bytes):
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(data)))
    if not h:
        raise MemoryError("GlobalAlloc failed")
    p = kernel32.GlobalLock(h)
    if not p:
        kernel32.GlobalFree(h)
        raise MemoryError("GlobalLock failed")
    try:
        ctypes.memmove(p, data, len(data))
    finally:
        kernel32.GlobalUnlock(h)
    return h


def _bytes_from_hglobal(h, limit: int):
    size = kernel32.GlobalSize(h)
    if not size or size > limit:
        return None
    p = kernel32.GlobalLock(h)
    if not p:
        return None
    try:
        return ctypes.string_at(p, size)
    finally:
        kernel32.GlobalUnlock(h)


_PRIVATE_FORMATS: dict[str, int] = {}


def _private_format(name: str) -> int:
    fmt = _PRIVATE_FORMATS.get(name)
    if fmt is None:
        fmt = _PRIVATE_FORMATS[name] = int(user32.RegisterClipboardFormatW(name))
    return fmt


def _format_name(fmt: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClipboardFormatNameW(fmt, buf, 256)
    return buf.value[:n] if n > 0 else ""


def _mark_transient() -> None:
    """Keep a dictation's clipboard round-trip out of Win+V history, cloud
    clipboard sync and clipboard managers (the documented opt-out formats)."""
    zero = (0).to_bytes(4, "little")
    for name, data in (("ExcludeClipboardContentFromMonitorProcessing", b"\0"),
                       ("CanIncludeInClipboardHistory", zero),
                       ("CanUploadToCloudClipboard", zero)):
        fmt = _private_format(name)
        if fmt:
            h = _hglobal_from_bytes(data)
            if not user32.SetClipboardData(fmt, h):
                kernel32.GlobalFree(h)


def clip_sequence() -> int:
    """The clipboard's change counter (NSPasteboard.changeCount's twin)."""
    try:
        return int(user32.GetClipboardSequenceNumber())
    except Exception:  # noqa: BLE001
        return -1


def clip_set_text(text: str, *, transient: bool = True) -> int:
    """Put `text` on the clipboard; returns the sequence number after the write.
    `transient` keeps it out of clipboard history (the paste path restores the
    user's clipboard two seconds later, so history would only fill with every
    dictation); text left there on purpose for the user passes False."""
    data = (text or "").replace("\r\n", "\n").replace("\n", "\r\n")
    raw = data.encode("utf-16-le") + b"\0\0"
    with _OpenClipboard():
        user32.EmptyClipboard()
        h = _hglobal_from_bytes(raw)
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            raise OSError(f"SetClipboardData failed (error {ctypes.get_last_error()})")
        if transient:
            _mark_transient()
    return clip_sequence()


def clip_get_text() -> str | None:
    try:
        with _OpenClipboard():
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return None
            raw = _bytes_from_hglobal(h, _SNAPSHOT_MAX_BYTES)
    except OSError:
        return None
    if raw is None:
        return None
    text = raw.decode("utf-16-le", errors="ignore")
    return text.split("\0", 1)[0].replace("\r\n", "\n")


def clip_snapshot():
    """Every memory-backed format on the clipboard, for restoring after a paste.

    Reading a format the owner renders lazily (Excel, Office) makes that app
    produce it now, so the walk is time-boxed: on a huge multi-format copy we
    keep what we got rather than hold up the paste."""
    saved = []
    total = 0
    deadline = time.monotonic() + _SNAPSHOT_BUDGET_S
    try:
        with _OpenClipboard():
            fmt = 0
            while True:
                fmt = user32.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                if fmt in _HANDLE_FORMATS or fmt in _SYNTHESISED_TEXT:
                    continue
                if fmt >= 0xC000 and _format_name(fmt).lower() in _OLE_PRIVATE:
                    continue
                if time.monotonic() > deadline:
                    print("[flow] clipboard snapshot hit its time budget; some "
                          "formats of a large copy won't come back.", flush=True)
                    break
                h = user32.GetClipboardData(fmt)
                if not h:
                    continue
                data = _bytes_from_hglobal(h, _SNAPSHOT_MAX_BYTES - total)
                if data is None:
                    continue
                total += len(data)
                saved.append((int(fmt), data))
    except OSError:
        return None
    return saved or None


def clip_restore(snapshot) -> int:
    if not snapshot:
        return -1
    try:
        with _OpenClipboard():
            user32.EmptyClipboard()
            for fmt, data in snapshot:
                h = _hglobal_from_bytes(data)
                if not user32.SetClipboardData(fmt, h):
                    kernel32.GlobalFree(h)
            # Our dictation came and went; the restore itself is no new copy either.
            _mark_transient()
    except (OSError, MemoryError):
        return -1
    return clip_sequence()


# --------------------------------------------------------------------------
# The frontmost app
# --------------------------------------------------------------------------

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

if IS_WINDOWS:
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    WNDENUMPROC = WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, wintypes.LPVOID]
    version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    version.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                            wintypes.DWORD, wintypes.LPVOID]
    version.GetFileVersionInfoW.restype = wintypes.BOOL
    version.VerQueryValueW.argtypes = [wintypes.LPCVOID, wintypes.LPCWSTR,
                                       ctypes.POINTER(wintypes.LPVOID),
                                       ctypes.POINTER(wintypes.UINT)]
    version.VerQueryValueW.restype = wintypes.BOOL


def _window_pid(hwnd) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _window_text(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(min(n, 1024) + 1)
    user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def _class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def process_image_path(pid: int) -> str | None:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        kernel32.CloseHandle(h)


_DESCRIPTION_CACHE: dict[str, str] = {}


def file_description(path: str) -> str:
    """The exe's FileDescription ("Microsoft Outlook", "Google Chrome") — the
    name Task Manager shows. Falls back to the file name without .exe."""
    cached = _DESCRIPTION_CACHE.get(path)
    if cached is not None:
        return cached
    fallback = os.path.splitext(os.path.basename(path))[0]
    desc = ""
    try:
        size = version.GetFileVersionInfoSizeW(path, None)
        if size:
            buf = ctypes.create_string_buffer(size)
            if version.GetFileVersionInfoW(path, 0, size, buf):
                ptr = wintypes.LPVOID()
                n = wintypes.UINT()
                langs = []
                if version.VerQueryValueW(buf, "\\VarFileInfo\\Translation",
                                          ctypes.byref(ptr), ctypes.byref(n)) and n.value >= 4:
                    arr = ctypes.cast(ptr, ctypes.POINTER(wintypes.WORD))
                    for i in range(0, n.value // 2, 2):
                        langs.append(f"{arr[i]:04x}{arr[i + 1]:04x}")
                langs += ["040904b0", "040904e4", "000004b0"]
                for lang in langs:
                    if version.VerQueryValueW(
                            buf, f"\\StringFileInfo\\{lang}\\FileDescription",
                            ctypes.byref(ptr), ctypes.byref(n)) and n.value > 1:
                        desc = ctypes.wstring_at(ptr, n.value - 1).strip()
                        if desc:
                            break
    except Exception:  # noqa: BLE001
        desc = ""
    # Some vendors ship a description that is a sentence, not a name.
    if not desc or len(desc) > 60:
        desc = fallback
    _DESCRIPTION_CACHE[path] = desc
    return desc


class ForegroundApp:
    __slots__ = ("name", "app_id", "pid", "hwnd", "title", "path")

    def __init__(self, name, app_id, pid, hwnd, title, path):
        self.name, self.app_id, self.pid = name, app_id, pid
        self.hwnd, self.title, self.path = hwnd, title, path

    def __repr__(self):
        return f"ForegroundApp({self.name!r}, {self.app_id!r}, pid={self.pid})"


GA_ROOTOWNER = 3


def foreground_app() -> ForegroundApp | None:
    """The app the user is typing into: display name, a stable id (the exe
    file name, lowercased — Windows' answer to a bundle id), pid, window and
    title. Store apps run inside ApplicationFrameHost; the real app is the
    child window that belongs to another process."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = _window_pid(hwnd)
    path = process_image_path(pid) or ""
    if os.path.basename(path).lower() == "applicationframehost.exe":
        found = []

        def _child(child, _lp):
            cpid = _window_pid(child)
            if cpid and cpid != pid:
                found.append((child, cpid))
                return False
            return True

        user32.EnumChildWindows(hwnd, WNDENUMPROC(_child), 0)
        if found:
            pid = found[0][1]
            path = process_image_path(pid) or path
    title = _window_text(hwnd)
    if not path:
        return ForegroundApp(None, None, pid or None, hwnd, title, None)
    app_id = os.path.basename(path).lower()
    return ForegroundApp(file_description(path), app_id, pid or None, hwnd, title, path)


def own_pid() -> int:
    return os.getpid()


GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
GW_OWNER = 4

if IS_WINDOWS:
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG


_SYSTEM_EXES = frozenset({"explorer.exe", "applicationframehost.exe", "textinputhost.exe",
                          "searchhost.exe", "startmenuexperiencehost.exe",
                          "shellexperiencehost.exe", "systemsettings.exe",
                          "lockapp.exe", "widgets.exe"})


def running_apps() -> list[tuple[str, str]]:
    """[(display name, app id)] of apps with a window on the taskbar, sorted —
    Settings ▸ Apps' "Add a running app…" list (the Mac lists NSWorkspace's
    regular apps)."""
    seen: dict[str, str] = {}
    me = os.getpid()

    def _visit(hwnd, _lp):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            if not _window_text(hwnd):
                return True
            pid = _window_pid(hwnd)
            if pid == me:
                return True
            path = process_image_path(pid)
            if not path:
                return True
            app_id = os.path.basename(path).lower()
            if app_id in _SYSTEM_EXES or app_id in seen:
                return True
            seen[app_id] = file_description(path)
        except Exception:  # noqa: BLE001
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(_visit), 0)
    return sorted(((name, app_id) for app_id, name in seen.items()),
                  key=lambda t: t[0].lower())


# --------------------------------------------------------------------------
# Integrity levels: Windows won't let a normal app type into an admin one
# --------------------------------------------------------------------------

TOKEN_QUERY = 0x0008
TokenIntegrityLevel = 25

if IS_WINDOWS:
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                             wintypes.LPVOID, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.GetSidSubAuthorityCount.argtypes = [wintypes.LPVOID]
    advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    advapi32.GetSidSubAuthority.argtypes = [wintypes.LPVOID, wintypes.DWORD]
    advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
else:  # pragma: no cover
    advapi32 = None


def _integrity_of_process_handle(h) -> int | None:
    tok = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(h, TOKEN_QUERY, ctypes.byref(tok)):
        return None
    try:
        need = wintypes.DWORD(0)
        advapi32.GetTokenInformation(tok, TokenIntegrityLevel, None, 0, ctypes.byref(need))
        if not need.value:
            return None
        buf = ctypes.create_string_buffer(need.value)
        if not advapi32.GetTokenInformation(tok, TokenIntegrityLevel, buf, need,
                                            ctypes.byref(need)):
            return None
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]  # Label.Sid
        count = advapi32.GetSidSubAuthorityCount(sid)[0]
        return int(advapi32.GetSidSubAuthority(sid, count - 1)[0])
    finally:
        kernel32.CloseHandle(tok)


_OWN_INTEGRITY: int | None = None


def foreground_elevated() -> bool:
    """True when the focused window belongs to a process running at a higher
    integrity level than früt Flow (an app started "as administrator").

    Windows silently drops synthetic keys sent to such a window — SendInput
    even reports success — so paste would play its success ding while nothing
    arrives and the clipboard restore then took the words away. Checking first
    lets the paste path leave the text on the clipboard instead."""
    global _OWN_INTEGRITY
    try:
        if _OWN_INTEGRITY is None:
            _OWN_INTEGRITY = _integrity_of_process_handle(kernel32.GetCurrentProcess()) or 0x2000
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = _window_pid(hwnd)
        if not pid or pid == os.getpid():
            return False
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            level = _integrity_of_process_handle(h)
        finally:
            kernel32.CloseHandle(h)
        if level is None:
            # Our token query was refused: the target is protected or elevated.
            return _OWN_INTEGRITY < 0x3000
        return level > _OWN_INTEGRITY
    except Exception:  # noqa: BLE001  when unsure, try the paste
        return False


# --------------------------------------------------------------------------
# The secure desktop (lock screen, UAC prompt, Ctrl+Alt+Del)
# --------------------------------------------------------------------------

DESKTOP_READOBJECTS = 0x0001
UOI_NAME = 2
ERROR_ACCESS_DENIED = 5

if IS_WINDOWS:
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                 wintypes.LPVOID, wintypes.DWORD,
                                                 ctypes.POINTER(wintypes.DWORD)]
    user32.GetUserObjectInformationW.restype = wintypes.BOOL
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.CloseDesktop.restype = wintypes.BOOL


def on_secure_desktop() -> bool:
    """True while the keyboard belongs to another desktop than the user's
    "Default" one: the lock screen (Win+L), a UAC prompt or the Ctrl+Alt+Del
    screen. A normal app may not open that desktop, so access denied means
    exactly that; any other failure counts as "not secure" (when unsure, act
    as usual). Keys pressed and released there never reach our hook."""
    h = user32.OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
    if not h:
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED
    try:
        buf = ctypes.create_unicode_buffer(64)
        need = wintypes.DWORD(0)
        if not user32.GetUserObjectInformationW(h, UOI_NAME, buf, ctypes.sizeof(buf),
                                                ctypes.byref(need)):
            return False
        return buf.value.lower() not in ("default", "")
    finally:
        user32.CloseDesktop(h)


# --------------------------------------------------------------------------
# Idle time, single instance, autostart, microphone privacy
# --------------------------------------------------------------------------

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def tick_count() -> int:
    return int(kernel32.GetTickCount())


def last_input_tick() -> int:
    """GetTickCount() of the last real keyboard/mouse input in the session."""
    info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if user32.GetLastInputInfo(ctypes.byref(info)):
        return int(info.dwTime)
    return 0


ERROR_ALREADY_EXISTS = 183
_INSTANCE_MUTEX = None

if IS_WINDOWS:
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE


def claim_single_instance(name: str = "Local\\frutflow-dictation") -> bool:
    """True if this is the only running früt Flow in this session."""
    global _INSTANCE_MUTEX
    h = kernel32.CreateMutexW(None, False, name)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    if h and not already:
        _INSTANCE_MUTEX = h
        return True
    if h:
        kernel32.CloseHandle(h)
    return False


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "früt Flow"


def autostart_command() -> str:
    exe = sys.executable
    if getattr(sys, "frozen", False):
        return f'"{exe}" --autostart'
    script = os.path.abspath(sys.argv[0])
    return f'"{exe}" "{script}" --autostart'


STARTUP_APPROVED_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                        r"\StartupApproved\Run")


def autostart_enabled() -> bool:
    """On when our Run value exists AND the user hasn't switched it off in
    Task Manager ▸ Startup apps (which records 03… under StartupApproved)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_VALUE)
    except OSError:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_KEY) as k:
            data, _ = winreg.QueryValueEx(k, RUN_VALUE)
            if isinstance(data, (bytes, bytearray)) and data[:1] == b"\x03":
                return False
    except OSError:
        pass
    return True


def set_autostart(enabled: bool) -> bool:
    import winreg
    try:
        if enabled:
            # CreateKeyEx opens the Run key, or creates it: a fresh profile
            # (or a stripped image like the CI runner's) may not have one yet,
            # and OpenKey would fail with "file not found".
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                    winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                    winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, RUN_VALUE)
            except FileNotFoundError:
                pass             # no Run key or no value: already off
        if enabled:
            # Turning it on here also clears a "disabled" left by Task Manager.
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_KEY, 0,
                                    winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, RUN_VALUE)
            except OSError:
                pass
        return True
    except OSError as e:
        print(f"[flow] couldn't change start-at-sign-in: {e}", flush=True)
        return False


def microphone_blocked() -> str | None:
    """Why Windows will hand this app silence instead of the microphone, or None.

    Settings ▸ Privacy & security ▸ Microphone has two switches that apply to
    a classic desktop app: microphone access for the whole device, and "Let
    desktop apps access your microphone". Either one off and the recording
    opens fine but every sample is zero."""
    import winreg
    base = (r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
            r"\ConsentStore\microphone")
    checks = ((winreg.HKEY_LOCAL_MACHINE, base, "device"),
              (winreg.HKEY_CURRENT_USER, base, "user"),
              (winreg.HKEY_CURRENT_USER, base + r"\NonPackaged", "desktop"))
    for root, path, what in checks:
        try:
            with winreg.OpenKey(root, path) as k:
                value, _ = winreg.QueryValueEx(k, "Value")
        except OSError:
            continue
        if str(value).lower() == "deny":
            return what
    return None


JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", _IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


_JOB = None

if IS_WINDOWS:
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                 wintypes.LPVOID, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL


def kill_with_this_process(popen) -> bool:
    """Tie a child process's life to ours: when früt Flow exits — even by a
    crash or Task Manager — Windows closes our job handle and ends the child,
    so no llama-server is ever left running on its own."""
    global _JOB
    try:
        if _JOB is None:
            job = kernel32.CreateJobObjectW(None, None)
            if not job:
                return False
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not kernel32.SetInformationJobObject(
                    job, JobObjectExtendedLimitInformation, ctypes.byref(info),
                    ctypes.sizeof(info)):
                kernel32.CloseHandle(job)
                return False
            _JOB = job
        return bool(kernel32.AssignProcessToJobObject(_JOB, int(popen._handle)))
    except Exception:  # noqa: BLE001
        return False


def open_uri(uri: str) -> None:
    """Open a URL, a file or an ms-settings: page with its default handler."""
    os.startfile(uri)  # noqa: S606  (Windows-only API; paths/URIs we build)

"""Reading the text field you dictate into, through Windows UI Automation.

The macOS build reads the focused field over the Accessibility API for three
features: context awareness (spell names the way the screen in front of you
does), learning from your edits, and the safety check behind "never mind"
(only backspace when the last dictation is still sitting at the cursor). UI
Automation is Windows' equivalent and needs no permission.

UIA calls cross into the target process and can stall on a busy app, so every
call runs on one dedicated COM (multi-threaded apartment) thread and the caller
waits a bounded time. A call that overruns is abandoned: the caller carries on
without the text, which every feature above already tolerates.
"""

from __future__ import annotations

import queue
import sys
import threading

UIA_ValuePatternId = 10002
UIA_TextPatternId = 10014
UIA_ProcessIdPropertyId = 30002
UIA_IsPasswordPropertyId = 30019

_CALL_TIMEOUT = 0.6       # seconds a caller waits for one UIA answer
_UIA_TIMEOUT_MS = 400     # what UIA itself allows the target app


class UiaElement:
    """A focused element, compared by UIA runtime id (two lookups of the same
    field give different COM pointers but the same runtime id)."""

    __slots__ = ("runtime_id", "pid", "_com")

    def __init__(self, runtime_id: tuple, pid: int, com):
        self.runtime_id, self.pid, self._com = runtime_id, pid, com

    def __eq__(self, other):
        return isinstance(other, UiaElement) and other.runtime_id == self.runtime_id

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.runtime_id)

    def __repr__(self):
        return f"UiaElement(pid={self.pid}, id={self.runtime_id})"


class _Worker:
    def __init__(self):
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._auto = None
        self._mod = None
        self.available = True
        self.error = ""
        self._lock = threading.Lock()

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._q = queue.Queue()
            self._thread = threading.Thread(target=self._run, args=(self._q,),
                                            name="frutflow-uia", daemon=True)
            self._thread.start()

    def _run(self, q: queue.Queue) -> None:
        try:
            # MTA, so the element pointers we hand back stay usable on this
            # thread whichever thread asked for them.
            sys.coinit_flags = 0   # COINIT_MULTITHREADED, read by comtypes at import
            import comtypes
            import comtypes.client
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            mod = comtypes.client.GetModule("UIAutomationCore.dll")
            auto = comtypes.client.CreateObject(mod.CUIAutomation,
                                                interface=mod.IUIAutomation)
            try:
                auto2 = auto.QueryInterface(mod.IUIAutomation2)
                auto2.ConnectionTimeout = _UIA_TIMEOUT_MS
                auto2.TransactionTimeout = _UIA_TIMEOUT_MS
                auto = auto2
            except Exception:  # noqa: BLE001  Windows 7: no timeouts to set
                pass
            self._mod, self._auto = mod, auto
        except Exception as e:  # noqa: BLE001
            self.available = False
            self.error = str(e)
            print(f"[flow] UI Automation unavailable ({e}); context awareness, "
                  "learning from edits and voice undo are off.", flush=True)
        while True:
            job = q.get()
            if job is None:
                return
            fn, box, done = job
            try:
                box["value"] = fn(self._auto, self._mod) if self._auto else None
            except Exception as e:  # noqa: BLE001
                box["error"] = e
            finally:
                done.set()

    def call(self, fn, timeout: float = _CALL_TIMEOUT):
        if not self.available:
            return None
        self._ensure_thread()
        box: dict = {}
        done = threading.Event()
        self._q.put((fn, box, done))
        if not done.wait(timeout):
            # The UIA thread is stuck inside a slow app. Abandon it: the next
            # call starts a fresh thread instead of queueing behind this one.
            with self._lock:
                self._thread = None
            return None
        return box.get("value")


_WORKER = _Worker()


def _wrap(auto, mod, com) -> UiaElement | None:
    if com is None:
        return None
    try:
        rid = tuple(com.GetRuntimeId() or ())
    except Exception:  # noqa: BLE001
        rid = ()
    try:
        pid = int(com.CurrentProcessId)
    except Exception:  # noqa: BLE001
        pid = 0
    return UiaElement(rid, pid, com)


def _read(com, max_chars: int) -> str | None:
    """The element's text: its Value when it has one (edit boxes, most web
    inputs), else its whole TextPattern document (rich editors, Word, the new
    Notepad). None when it exposes neither or is a password box."""
    try:
        if com.GetCurrentPropertyValue(UIA_IsPasswordPropertyId):
            return None
    except Exception:  # noqa: BLE001
        pass
    from comtypes.gen.UIAutomationClient import (  # noqa: PLC0415
        IUIAutomationTextPattern, IUIAutomationValuePattern)
    try:
        pat = com.GetCurrentPattern(UIA_ValuePatternId)
        if pat:
            vp = pat.QueryInterface(IUIAutomationValuePattern)
            val = vp.CurrentValue
            if isinstance(val, str):
                return val if len(val) <= max_chars else None
    except Exception:  # noqa: BLE001
        pass
    try:
        pat = com.GetCurrentPattern(UIA_TextPatternId)
        if pat:
            tp = pat.QueryInterface(IUIAutomationTextPattern)
            txt = tp.DocumentRange.GetText(max_chars + 1)
            if isinstance(txt, str):
                return txt if len(txt) <= max_chars else None
    except Exception:  # noqa: BLE001
        pass
    return None


def focused_element() -> UiaElement | None:
    def job(auto, mod):
        return _wrap(auto, mod, auto.GetFocusedElement())
    return _WORKER.call(job)


def read_value(el: UiaElement | None, max_chars: int = 60_000) -> str | None:
    if el is None:
        return None

    def job(auto, mod):
        return _read(el._com, max_chars)
    return _WORKER.call(job)


def focused_text_for_pid(pid: int, max_chars: int) -> str:
    """The focused field's text if focus is in process `pid`, else ""."""
    def job(auto, mod):
        el = auto.GetFocusedElement()
        if el is None:
            return ""
        try:
            if int(el.CurrentProcessId) != int(pid):
                return ""
        except Exception:  # noqa: BLE001
            return ""
        return _read(el, max_chars) or ""
    return _WORKER.call(job) or ""


def available() -> bool:
    return _WORKER.available

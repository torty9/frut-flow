"""früt Flow for Windows: the dictation app (FlowApp on a keyboard hook).

WinFlowApp IS flow.FlowApp — recording lifecycle, the transcription worker,
_process (cleanup, styles, corrections, voice undo, history, learning) — with
the macOS event-tap layer swapped for a Windows low-level keyboard hook and the
menu bar swapped for the Qt shell (ui/). See platform_bind.py for how the rest
of flow.py reaches Windows.
"""

from __future__ import annotations

import queue
import threading
import time

import numpy as np

import flow

from . import hotkeys, winplat
from .winplat import KeyEvent


class WinFlowApp(flow.FlowApp):

    def __init__(self, cfg: dict, transcriber, shell=None):
        super().__init__(cfg, transcriber)
        self._app_mode = True
        self.shell = shell
        self._hook: winplat.KeyboardHook | None = None
        self._hook_lock = threading.Lock()
        self._modifier_hotkey = hotkeys.is_modifier_binding(self.target_vks)
        self._groups = hotkeys.combo_groups(self.hotkey_name)   # None: single key
        self._held: set[int] = set()    # hotkey keys physically down (hook view)
        self._discard_capture = False   # this press turned out to be a shortcut
        self._press_started_capture = False
        self._mask_q: queue.SimpleQueue = queue.SimpleQueue()
        self._stopping = False
        self._unseen_streak = 0
        self._warned_silent_mic = False
        self._prev_key = None           # (vk, down, time, monotonic) of the last event
        self._on_secure_desktop = False # lock screen / UAC had the keyboard last check
        self._capture_cb = None         # Settings is recording a new hotkey
        self._capture_down: set[int] = set()
        self._capture_all: list[int] = []

    # -- status → Qt shell --------------------------------------------------

    def _set_status(self, glyph: str, label: str) -> None:
        self._last_glyph = glyph
        shell = self.shell
        if shell is None:
            return
        try:
            shell.post_status(glyph, label)
        except Exception:  # noqa: BLE001  cosmetic; never break dictation
            pass

    def _start_the_press_that_waited(self) -> None:
        """Not on Windows: a press this soon may be the start of a shortcut
        (Ctrl+Win+Right), and one that comes while the microphone still closes is
        not marked as having started the capture, so it could not be discarded.
        A ` pressed with it must not stay behind and lock the next recording."""
        with self._state_lock:
            if not self._capture_requested:
                self._locked = False

    def _hud_apply(self, glyph: str) -> None:
        """The shell drives the HUD from the same status signal."""

    def _invalidate_popover(self) -> None:
        shell = self.shell
        if shell is not None:
            try:
                shell.invalidate_popover()
            except Exception:  # noqa: BLE001
                pass

    def notify(self, title: str, message: str) -> None:
        shell = self.shell
        if shell is not None:
            try:
                shell.post_notification(title, message)
            except Exception:  # noqa: BLE001
                pass

    def apply_hotkey(self, name: str) -> bool:
        ok = super().apply_hotkey(name)
        if ok:
            self._modifier_hotkey = hotkeys.is_modifier_binding(self.target_vks)
            self._groups = hotkeys.combo_groups(self.hotkey_name)
            self._held = set()
            hook = self._hook
            if hook is not None:
                hook.forget_held_keys()
        return ok

    def toggle_from_ui(self) -> None:
        """The popover's Start/Stop and the HUD's stop button."""
        with self._state_lock:
            active = self._capture_requested or self.recorder.recording
            self._discard_capture = False
        self._request_capture(not active)

    # -- hotkey capture (Settings ▸ Dictation ▸ Change) -------------------------

    def begin_hotkey_capture(self, on_done) -> None:
        """Route the next key press to `on_done(name, problem)` instead of
        dictation. The hook sees left/right modifiers apart and catches chords,
        which a focused Qt window can't. Keys pressed during the capture are
        swallowed; Esc cancels (name None, problem None). `on_done` runs on the
        hook thread — marshal to the GUI thread before touching widgets."""
        self._capture_down = set()
        self._capture_all = []
        self._capture_cb = on_done

    def cancel_hotkey_capture(self) -> None:
        self._capture_cb = None

    def _capture_key(self, ev: KeyEvent) -> bool:
        cb = self._capture_cb
        if ev.down:
            if ev.vk == winplat.VK_ESCAPE and not self._capture_all:
                self._capture_cb = None
                cb(None, None)
                return True
            if ev.vk not in self._capture_down:
                self._capture_down.add(ev.vk)
                if ev.vk not in self._capture_all:
                    self._capture_all.append(ev.vk)
            return True
        self._capture_down.discard(ev.vk)
        if self._capture_down:
            return True
        keys = self._capture_all
        self._capture_cb = None
        mods = [vk for vk in keys if vk in winplat.MODIFIER_VKS]
        if len(keys) == 1:
            vk = keys[0]
            cb(hotkeys.hotkey_name_for_vk(vk), hotkeys.hotkey_capture_problem(vk))
        elif len(mods) == len(keys):
            name = hotkeys.combo_name(keys)
            if "+" in name:
                cb(name, None)
            else:      # both Ctrl keys, say: that's just "Ctrl"
                cb(hotkeys.hotkey_name_for_vk(keys[0]), None)
        else:
            cb(None, "Use one key, or modifier keys only")
        return True

    # -- the keyboard hook ----------------------------------------------------

    # The fake Left Ctrl of an AltGr press and its Right Alt arrive back to
    # back. A person pressing both "at once" is tens of ms apart.
    _ALTGR_GAP_S = 0.004

    def _on_key(self, ev: KeyEvent) -> bool:
        """Runs on the hook thread for every key event; True swallows it.
        Only flips flags and queues work, like the Mac's tap callback."""
        if ev.ours:
            # Our own Ctrl+V, Backspaces and mask key (tagged FRUT_INJECT_TAG).
            # Keys other software injects DO count: PowerToys Keyboard Manager,
            # AutoHotkey, Remote Desktop and macro pads deliver a remapped
            # hotkey that way.
            return False
        if self._altgr_fake_ctrl(ev):
            return False
        if self._capture_cb is not None:
            try:
                return self._capture_key(ev)
            except Exception as e:  # noqa: BLE001
                self._capture_cb = None
                print(f"[flow] hotkey capture failed: {e}", flush=True)
                return False
        if self.debug:
            print(f"[flow][debug] {ev!r} target_vks={sorted(self.target_vks)}",
                  flush=True)
        if ev.vk in self.target_vks:
            return self._on_hotkey_event(ev)
        if ev.scan == hotkeys.LOCK_SCAN_CODE and not ev.extended:
            return bool(ev.down) and self._on_lock_key(ev.repeat)
        if (ev.down and self._key_down and self._modifier_hotkey
                and ev.vk not in winplat.MODIFIER_VKS):
            # Another key while the (modifier) hotkey is held: this press is a
            # shortcut — Ctrl+C, AltGr+Q for @ — not a dictation.
            self._cancel_shortcut_capture()
        return False

    def _altgr_fake_ctrl(self, ev: KeyEvent) -> bool:
        """True for the Left Ctrl Windows invents when AltGr is pressed (on
        layouts that have AltGr). It must neither start a Ctrl hotkey nor
        complete a Ctrl+Alt one; it still passes through to the system.

        The fake carries scan code 0x21D. Where it doesn't (some remote and
        virtual keyboards send a plain Left Ctrl), it is recognised after the
        fact: a Left Ctrl down immediately followed by Right Alt down with the
        same timestamp, within a few ms — and taken back."""
        now = time.monotonic()
        prev, self._prev_key = self._prev_key, (ev.vk, ev.down, ev.time, now)
        if ev.vk == winplat.VK_LCONTROL and ev.scan == winplat.ALTGR_FAKE_LCTRL_SCAN:
            return True
        if (ev.vk == winplat.VK_RMENU and ev.down and not ev.repeat and ev.time
                and prev is not None and prev[0] == winplat.VK_LCONTROL and prev[1]
                and prev[2] == ev.time and now - prev[3] < self._ALTGR_GAP_S):
            self._forget_fake_lctrl()
        return False

    def _forget_fake_lctrl(self) -> None:
        vk = winplat.VK_LCONTROL
        if self._capture_cb is not None:
            self._capture_down.discard(vk)
            if vk in self._capture_all:
                self._capture_all.remove(vk)
            return
        if vk not in self._held:
            return
        self._held.discard(vk)
        if self._key_down and not self._combo_active(self._held):
            self._key_down = False
            self._cancel_shortcut_capture()

    def _prune_released(self, keep: int) -> set[int]:
        """The held hotkey keys minus those Windows says are up now. A key
        released on the secure desktop (Win+L, Ctrl+Alt+Del, a UAC prompt)
        never sends this hook its key-up, so it would otherwise stay "held"
        and the next press of the other key would start a dictation alone.
        `keep` is the key of the current event (its state isn't updated yet
        while the hook runs). When Windows can't be asked, nothing is dropped."""
        kept = set()
        for vk in self._held:
            if vk != keep:
                try:
                    if not winplat.key_is_down(vk):
                        continue
                except Exception:  # noqa: BLE001
                    pass
            kept.add(vk)
        return kept

    def _release_all_held(self, reason: str) -> None:
        """Forget every held key (the secure desktop took the keyboard, or
        gave it back) and end a hold that was in progress."""
        print(f"[flow] {reason} — forgetting held keys.", flush=True)
        self._held = set()
        hook = self._hook
        if hook is not None:
            hook.forget_held_keys()
        if self._key_down:
            self._key_down = False
            self._on_key_up()

    def _check_secure_desktop(self) -> None:
        secure = winplat.on_secure_desktop()
        if secure == self._on_secure_desktop:
            return
        self._on_secure_desktop = secure
        self._release_all_held("the lock screen or a UAC prompt took the keyboard"
                               if secure else "back from the lock screen or UAC prompt")

    def _combo_active(self, held) -> bool:
        groups = self._groups
        if groups is None:
            return bool(held)
        return all(held & g for g in groups)

    def _on_hotkey_event(self, ev: KeyEvent) -> bool:
        # A regular key used as the hotkey is swallowed so it doesn't type; a
        # modifier passes through so it still works in shortcuts (macOS rule).
        consume = not self._modifier_hotkey
        if ev.down:
            self._held.add(ev.vk)
        else:
            self._held.discard(ev.vk)
        active = self._combo_active(self._held)
        if active and not self._key_down and len(self._held) > 1:
            self._held = self._prune_released(ev.vk)
            active = self._combo_active(self._held)
        if active and not self._key_down:
            with self._state_lock:
                self._discard_capture = False
                self._press_started_capture = not (self._capture_requested
                                                   or self.recorder.recording)
            self._key_down = True
            if self._modifier_hotkey and self._held & winplat.MASK_NEEDED_VKS:
                # Alt alone opens the app's menu on release and Win opens Start;
                # a masked press is no longer "alone". Sent from another thread
                # so this callback returns at once.
                self._mask_q.put(True)
            self._on_key_down()
        elif not active and self._key_down:
            self._key_down = False
            self._on_key_up()
        return consume

    def _cancel_shortcut_capture(self) -> None:
        with self._state_lock:
            if self._discard_capture or not self._press_started_capture:
                return
            if not (self._capture_requested or self.recorder.recording):
                return
            self._discard_capture = True
        self._request_capture(False)

    def _mask_worker(self) -> None:
        while not self._stopping:
            item = self._mask_q.get()
            if item is None:
                return
            try:
                winplat.send_mask_key()
            except Exception:  # noqa: BLE001
                pass

    def _install_tap(self) -> bool:
        hook = winplat.KeyboardHook(self._on_key)
        ok = hook.start()
        self._hook = hook if ok else None
        if not ok:
            print(f"[flow] keyboard hook failed: {hook.error}", flush=True)
        return ok

    def _teardown_tap(self) -> None:
        hook, self._hook = self._hook, None
        if hook is not None:
            hook.stop()

    def _teardown_lock_tap(self) -> None:
        """The lock key shares the main hook on Windows."""

    def _install_lock_tap(self) -> bool:
        return True

    def _arm_lock_tap(self) -> None:
        """Nothing to switch on or off: the hook is there either way."""

    def _tap_enabled(self) -> bool:
        hook = self._hook
        return bool(hook is not None and hook.installed)

    def _hotkey_physically_down(self) -> bool:
        """FlowApp's lost-key-up backstop asks whether any hotkey key is
        really held; the Mac asks Quartz, Windows GetAsyncKeyState. A failed
        query counts as down (never stop a dictation on a guess)."""
        try:
            return any(winplat.key_is_down(vk) for vk in self.target_vks)
        except Exception:  # noqa: BLE001
            return True

    def _check_lost_key_up_win(self) -> bool:
        """The Mac's lost-key-up backstop, one watchdog tick: in hold mode,
        once this capture's hotkey has been seen physically down, two
        consecutive "up" reads stop the capture (FlowApp._check_lost_key_up,
        asking _hotkey_physically_down above). A key-up the hook never got —
        a hook Windows skipped for being slow, a release in another session —
        would otherwise record until the cap. When it fires, the hook's view
        of held keys is stale too, so it is dropped.

        A regular (non-modifier) hotkey is swallowed by the hook, so Windows
        never marks it down: the backstop then simply never arms."""
        stopped = self._check_lost_key_up()
        if stopped:
            self._held = set()
            hook = self._hook
            if hook is not None:
                hook.forget_held_keys()
        return stopped

    def _reinstall_hook(self, reason: str) -> bool:
        if self._stopping or not self._hook_lock.acquire(blocking=False):
            return False
        try:
            print(f"[flow] {reason} — reinstalling the keyboard hook.", flush=True)
            self._teardown_tap()
            ok = self._install_tap()
            self._tap_ok = ok
            if not ok:
                self._set_status("⚠️", "● Hotkey unavailable — Restart früt Flow")
            elif getattr(self, "_last_glyph", None) == "⚠️":
                self._reflect_pipeline_status()
            return ok
        finally:
            self._hook_lock.release()

    # -- captures that should not reach the transcriber -----------------------

    def _finish_capture(self, audio) -> None:
        with self._state_lock:
            discard = self._discard_capture
            self._discard_capture = False
        if discard:
            print("[flow] (the hotkey was part of a shortcut — recording discarded)",
                  flush=True)
            self._reflect_pipeline_status()
            return
        if (audio is not None and len(audio) / flow.SAMPLE_RATE >= 0.5
                and float(np.max(np.abs(audio))) == 0.0):
            # Exact digital silence: Windows' microphone privacy switch hands
            # desktop apps zeros instead of refusing to open the device.
            print("[flow] the microphone delivered pure silence — Windows "
                  "privacy settings are probably blocking it.", flush=True)
            flow.play("Basso", self.cfg)
            if not self._warned_silent_mic:
                self._warned_silent_mic = True
                self.notify("früt Flow can't hear you",
                            "Windows is blocking the microphone. Open Settings ▸ "
                            "Privacy & security ▸ Microphone and turn on "
                            "\"Let desktop apps access your microphone\".")
            self._reflect_pipeline_status()
            return
        super()._finish_capture(audio)

    # -- watchdog / recovery ----------------------------------------------------

    def _watchdog_loop(self) -> None:
        """Windows twin of FlowApp._watchdog_loop: the record cap, the stuck-
        transcription warning and sleep detection are the same; the hook check
        replaces the event-tap check (Windows removes a low-level hook that
        answers too slowly, without telling it)."""
        prev_wall, prev_mono = time.time(), time.monotonic()
        while not self._stopping:
            time.sleep(1.0)
            now = time.monotonic()
            wall = time.time()
            skew = (wall - prev_wall) - (now - prev_mono)
            prev_wall, prev_mono = wall, now
            if skew > 15.0:
                self._recover_after_wake(f"system slept ~{skew:.0f}s")
            with self._state_lock:
                held = (self.recorder.recording and self._record_started) or None
                elapsed = (now - self._record_started) if held else 0.0
                warn = (held and not self._warned_capture and self._warn_before > 0
                        and elapsed > self._MAX_RECORD_SECONDS - self._warn_before)
                if warn:
                    self._warned_capture = True
                runaway = bool(held and elapsed > self._MAX_RECORD_SECONDS)
            if warn:
                print(f"[flow] heads up: {self._warn_before:.0f}s until the "
                      f"{self._MAX_RECORD_SECONDS:.0f}s record cap.", flush=True)
                flow.play("Submarine", self.cfg)
            if runaway:
                print(f"[flow] recording exceeded {self._MAX_RECORD_SECONDS:.0f}s "
                      "— auto-stopping.", flush=True)
                self._key_down = False
                self._locked = False
                self._request_capture(False)
            if self._stopping:
                return
            try:
                self._check_hook_health()
            except Exception:  # noqa: BLE001  never let the watchdog die
                pass
            try:
                self._check_secure_desktop()
            except Exception:  # noqa: BLE001
                pass
            try:
                self._check_lost_key_up_win()
            except Exception:  # noqa: BLE001
                pass
            with self._state_lock:
                started = self._processing_started
                stuck = (started is not None and now - started > self._max_processing
                         and not self._proc_warned)
                if stuck:
                    self._proc_warned = True
            if stuck:
                print("[flow] WARNING: a transcription has been running for "
                      f">{self._max_processing:.0f}s — it may be stuck. New "
                      "dictations are still recorded and queued.", flush=True)

    def _check_hook_health(self) -> None:
        hook = self._hook
        if hook is None or not hook.installed:
            self._reinstall_hook("keyboard hook missing")
            return
        # The hotkey is physically down but the hook never saw it go down: the
        # hook is dead. (Keys pressed in an app running as administrator never
        # reach a normal app's hook, so those don't count.)
        down = self._combo_active({vk for vk in self.target_vks
                                   if winplat.key_is_down(vk)})
        if down and not self._key_down and not winplat.foreground_elevated():
            self._unseen_streak += 1
        else:
            self._unseen_streak = 0
        if self._unseen_streak >= 2:
            self._unseen_streak = 0
            if self._reinstall_hook("hotkey held but the hook saw nothing"):
                held = {vk for vk in self.target_vks if winplat.key_is_down(vk)}
                if self._combo_active(held):
                    self._held = held
                    self._key_down = True
                    self._on_key_down()

    def _recover_after_wake(self, reason: str, *, visible: bool = False,
                            runtime: bool = True) -> bool:
        now_wall = time.time()
        with self._state_lock:
            if now_wall - self._last_recover_wall < 5.0:
                return False
            self._last_recover_wall = now_wall
            self._key_down = False
            self._held = set()
            self._locked = False
        if self.recorder.recording or self._capture_requested:
            self._request_capture(False)
        self._reinstall_hook(reason)
        if runtime:
            self._perform_runtime_recovery(reason)
        return True

    # -- lifecycle --------------------------------------------------------------

    def _mac_only(self, *_a, **_k):
        raise NotImplementedError("macOS only — the Windows build never calls this")

    # FlowApp's event taps, AppKit windows, menu bar and NSWorkspace wake
    # handling. Overridden so an accidental call fails loudly instead of
    # importing AppKit (tests/test_core.py checks nothing else reaches macOS).
    run = _tap_callback = _lock_tap_callback = _run_menubar = _mac_only
    _after_display_only_wake = _needs_onboarding_permissions = _mac_only
    _settle_in_after_install = _mac_only
    _apply_saved_appearance = _show_history_window = _show_settings_window = _mac_only
    _show_transcribe_window = _show_onboarding_window = _show_teach_window = _mac_only
    _show_update_window = _mac_only              # the shell says it with a balloon

    def _shutdown_runtime(self) -> None:
        """FlowApp._shutdown_runtime minus the macOS wake observers and App Nap
        token: stop timers and workers, release the mic, remove the hook."""
        timer = self._learn_timer
        self._learn_timer = None
        if timer is not None:
            timer.cancel()
        with self._state_lock:
            audio_timer = self._audio_refresh_timer
            self._audio_refresh_timer = None
            self._audio_refresh_pending = False
            self._audio_refresh_generation += 1
        if audio_timer is not None:
            audio_timer.cancel()
        if self.recorder.recording or self._capture_requested:
            self._request_capture(False)
        self._capture_q.put(None)
        try:
            self._work_q.put_nowait(None)
        except queue.Full:
            pass
        self._teardown_tap()

    def start(self) -> None:
        """FlowApp.run() for Windows, minus the run loop (Qt owns that)."""
        verb = "Hold" if self.cfg["mode"] == "hold" else "Tap"
        print("=" * 60)
        print("  früt Flow is running.")
        print(f"  {verb} [{flow._hotkey_display_name(self.hotkey_name)}] to dictate.")
        strength = (f" ({self.cfg.get('local_repair_strength', 'full')})"
                    if self.cfg["cleanup"] == "local" else "")
        print(f"  model={self.transcriber.model_name} cleanup={self.cfg['cleanup']}"
              f"{strength} style={self.cfg.get('style', 'verbatim')}")
        feats = []
        if self.cfg.get("learn_vocab", True):
            feats.append("vocab-learning=on")
        if self.cfg.get("fuzzy_correct", True):
            feats.append("fuzzy-correct=on" + ("" if flow.FUZZY_AVAILABLE
                                                 else " (libs missing!)"))
        if self.cfg.get("learn_from_edits", True):
            feats.append("auto-learn=on")
        if self.cfg.get("fuzzy_correct", True) and self.cfg.get("context_awareness", True):
            feats.append("screen-names=on")
        print("  accuracy: " + "  ".join(feats))
        print("=" * 60, flush=True)

        self._capture_thread = threading.Thread(
            target=self._capture_worker, name="frutflow-capture", daemon=True)
        self._capture_thread.start()
        self._transcription_thread = threading.Thread(
            target=self._transcription_worker, name="frutflow-transcription",
            daemon=True)
        self._transcription_thread.start()
        threading.Thread(target=self._mask_worker, name="frutflow-mask",
                         daemon=True).start()
        self._tap_ok = self._install_tap()
        print(f"[flow] keyboard hook installed={self._tap_ok}", flush=True)
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop, name="frutflow-watchdog", daemon=True)
        self._watchdog_thread.start()
        if self._tap_ok:
            self._set_status("🎙️", "● Idle")
        else:
            self._set_status("⚠️", "● Hotkey unavailable — Restart früt Flow")

    def stop(self) -> None:
        self._stopping = True
        self._mask_q.put(None)
        try:
            self._shutdown_runtime()
        except Exception as e:  # noqa: BLE001
            print(f"[flow] shutdown: {e}", flush=True)

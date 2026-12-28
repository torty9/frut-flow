"""The Qt side of früt Flow for Windows: tray icon, pop-up, HUD, windows, and
the startup sequence (models → engine → dictation app).

Threading: the dictation app calls post_*() from its worker threads; those
emit Qt signals, which Qt delivers on the GUI thread. Nothing here may block
the GUI thread on a model download or load — those run on worker threads and
report progress through the same signals.

The contract the windows (settings.py, history.py, transcribe.py,
onboarding.py) rely on:

    shell.cfg                  live config dict (the app's own, once running)
    shell.app                  the WinFlowApp, or None while starting up
    shell.save_setting(k, v)   persist one key + apply it live (like the Mac's _save)
    shell.bridge.*             signals: status, setup, models_changed, history_changed
    shell.model_state()        what's installed / downloading, for Settings ▸ Model
    shell.download_model(spec) fetch a model in the background
    shell.update_title()       the menu's line about a newer version, or ""
    shell.restart(), shell.quit(), shell.show_*()
"""

from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import flow

from .. import __version__, engines, models, winplat
from . import theme as T

SERVER_NAME = "frutflow-dictation-" + (os.environ.get("USERNAME") or "user")


class Bridge(QObject):
    status = Signal(str, str)                  # glyph, label
    setup = Signal(str, float, float, str)     # stage, done, total, message
    ready = Signal()
    failed = Signal(str)
    notification = Signal(str, str)
    invalidate = Signal()
    models_changed = Signal()
    history_changed = Signal()
    update_news = Signal()                     # flow._Updates has something to show


def signal_running_instance(command: str = "show") -> None:
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if sock.waitForConnected(1500):
        sock.write(command.encode("utf-8"))
        sock.flush()
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()


class Shell(QObject):

    def __init__(self, qapp: QApplication, args):
        super().__init__()
        self.qapp = qapp
        self.args = args
        self.bridge = Bridge()
        self.app = None                     # WinFlowApp once the engine is up
        self.cfg = flow.load_config()
        if getattr(args, "debug", False):
            self.cfg["debug"] = True
        self.first_run = not flow.CONFIG_PATH.exists()
        self.last_glyph: str | None = None
        self.last_label = ""
        self.setup_label = ""
        self.error = ""
        self._downloads: dict[str, dict] = {}   # spec.key -> {"done", "total", "error"}
        self._dl_lock = threading.Lock()
        self._windows: dict[str, object] = {}
        self._popover = None
        self._hud = None
        self._last_external_hwnd = None
        self._quitting = False
        self._updates = None                # flow._Updates, once the app runs
        self._balloon = ""                  # what a click on the last one is about

        b = self.bridge
        b.status.connect(self._on_status)
        b.setup.connect(self._on_setup)
        b.ready.connect(self._on_ready)
        b.failed.connect(self._on_failed)
        b.notification.connect(self._on_notification)
        b.invalidate.connect(self._on_invalidate)
        b.update_news.connect(self._on_update_news)
        engines.on_model_missing = self.download_model

        T.set_preference(self.cfg.get("appearance", "dark"))
        self._build_tray()
        self._server = QLocalServer(self)
        QLocalServer.removeServer(SERVER_NAME)
        self._server.newConnection.connect(self._on_instance_message)
        self._server.listen(SERVER_NAME)
        self._fg_timer = QTimer(self)
        self._fg_timer.setInterval(400)
        self._fg_timer.timeout.connect(self._track_foreground)
        self._fg_timer.start()

    # ===================================================================== startup

    def start(self) -> None:
        if self.first_run:
            # A fresh install gets on-device cleanup, like the Mac installer
            # sets up for a friend (the model downloads with the speech model).
            flow._settings_config_save("cleanup", "local")
            self.cfg["cleanup"] = "local"
        self._set_setup("⏬", "Starting…")
        asr = models.asr_spec(flow._resolve_parakeet_model(self.cfg))
        if self.first_run or not self.cfg.get("onboarding_done") or not models.is_installed(asr):
            QTimer.singleShot(0, self.show_onboarding)
        threading.Thread(target=self._prepare, name="frutflow-startup", daemon=True).start()
        if getattr(self.args, "settings", False):
            QTimer.singleShot(300, self.show_settings)

    def _prepare(self) -> None:
        b = self.bridge
        try:
            asr = models.asr_spec(flow._resolve_parakeet_model(self.cfg))
            if not models.is_installed(asr):
                self._download_blocking(asr, "speech")
            b.setup.emit("loading", 0, 0, "Loading the speech model…")
            transcriber = engines.build_transcriber(self.cfg)
            from ..app import WinFlowApp
            self.app = WinFlowApp(self.cfg, transcriber, shell=self)
            self.cfg = self.app.cfg
            b.ready.emit()
            # Dictation works from here; the cleanup model (1.1 GB) follows in
            # the background, and until it lands cleanup falls back to basic.
            if flow.needs_local_model(self.cfg):
                llm = models.llm_spec(self.cfg.get("local_repair_model", ""))
                if not models.is_installed(llm):
                    self.download_model(llm)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            b.failed.emit(f"{type(e).__name__}: {e}")

    def _download_blocking(self, spec, stage: str) -> None:
        label = "speech model" if stage == "speech" else "cleanup model"

        def progress(done, total):
            with self._dl_lock:
                self._downloads[spec.key] = {"done": done, "total": total, "error": ""}
            self.bridge.setup.emit(stage, float(done), float(total),
                                   f"Downloading the {label}…")

        with self._dl_lock:
            self._downloads[spec.key] = {"done": models.installed_bytes(spec),
                                         "total": spec.size, "error": ""}
        try:
            models.ensure(spec, progress=progress)
        except Exception as e:
            with self._dl_lock:
                self._downloads[spec.key] = {"done": 0, "total": spec.size, "error": str(e)}
            self.bridge.models_changed.emit()
            raise
        with self._dl_lock:
            self._downloads.pop(spec.key, None)
        self.bridge.models_changed.emit()

    def download_model(self, spec) -> None:
        """Fetch a model in the background (Settings, or a dictation that found
        the cleanup model missing). No-op if it's already downloading."""
        with self._dl_lock:
            cur = self._downloads.get(spec.key)
            if cur and not cur.get("error"):
                return
            self._downloads[spec.key] = {"done": models.installed_bytes(spec),
                                         "total": spec.size, "error": ""}
        self.bridge.models_changed.emit()

        def run():
            try:
                self._download_blocking(spec, "speech" if spec.kind == "asr" else "cleanup")
                if spec.kind == "llm" and self.app is not None:
                    self.app.request_repair_preload()
                self.bridge.setup.emit("done", 0, 0, "")
            except Exception as e:  # noqa: BLE001
                self.bridge.notification.emit("Download failed",
                                              f"{spec.label}: {e}. Check your connection; "
                                              "früt Flow will try again.")
        threading.Thread(target=run, name="frutflow-download", daemon=True).start()

    def model_state(self) -> dict:
        """{spec.key: {"installed", "done", "total", "error"}} for every model."""
        out = {}
        with self._dl_lock:
            for spec in list(models.ASR_MODELS.values()) + list(models.LLM_MODELS.values()):
                d = self._downloads.get(spec.key)
                out[spec.key] = {
                    "installed": models.is_installed(spec),
                    "downloading": bool(d and not d.get("error")),
                    "done": (d or {}).get("done", 0), "total": spec.size,
                    "error": (d or {}).get("error", ""),
                }
        return out

    def _on_ready(self) -> None:
        self.setup_label = ""
        app = self.app
        try:
            app.start()
        except Exception as e:  # noqa: BLE001
            self._on_failed(f"couldn't start the dictation hotkey: {e}")
            return
        if flow._this_version():
            self._updates = flow._Updates(app, self.bridge.update_news.emit).start()
            self._show_update_line()        # what it found before the last restart
        self.bridge.models_changed.emit()
        ob = self._windows.get("onboarding")
        if ob is not None and hasattr(ob, "on_ready"):
            ob.on_ready()

    def _on_failed(self, message: str) -> None:
        self.error = message
        self._set_setup("⚠️", "Couldn't start")
        print(f"[flow] startup failed: {message}", flush=True)
        self.tray.showMessage("früt Flow couldn't start",
                              f"{message}\n\nCheck your internet connection for the "
                              "one-time model download, then choose Restart.",
                              QSystemTrayIcon.MessageIcon.Warning, 15000)
        ob = self._windows.get("onboarding")
        if ob is not None and hasattr(ob, "on_failed"):
            ob.on_failed(message)

    def _set_setup(self, glyph: str, label: str) -> None:
        self.setup_label = label
        self._on_status(glyph, label)

    def _on_setup(self, stage: str, done: float, total: float, message: str) -> None:
        if stage == "done":
            self.bridge.models_changed.emit()
            return
        if self.app is None:
            pct = f" {int(100 * done / total)}%" if total else ""
            self._set_setup("⏬", (message.rstrip("…") + pct) if pct else message)
        ob = self._windows.get("onboarding")
        if ob is not None and hasattr(ob, "on_setup"):
            ob.on_setup(stage, done, total, message)

    # ===================================================================== status

    def post_status(self, glyph: str, label: str) -> None:       # any thread
        self.bridge.status.emit(glyph, label)

    def post_notification(self, title: str, message: str) -> None:   # any thread
        self.bridge.notification.emit(title, message)

    def invalidate_popover(self) -> None:                         # any thread
        self.bridge.invalidate.emit()

    def _on_status(self, glyph: str, label: str) -> None:
        self.last_glyph = glyph
        self.last_label = label
        self.tray.setIcon(self._tray_icon(glyph))
        tip = {"🔴": "Listening…", "⏳": "Transcribing…", "⏬": label or "Setting up…",
               "⚠️": label.lstrip("● ") or "Needs attention"}.get(glyph, "Idle")
        self.tray.setToolTip(f"früt Flow — {tip}")
        if self.app is not None:
            self.hud().apply_glyph(glyph)
        if self._popover is not None and self._popover.isVisible():
            self._popover.refresh()
        if glyph == "🎙️":
            self.bridge.history_changed.emit()

    def update_title(self) -> str:
        """The line about a newer version in the menu and the pop-up; "" for none."""
        newest = self._updates.newest if self._updates is not None else ""
        return f"Download früt Flow {newest}…" if newest else ""

    def _show_update_line(self) -> None:
        title = self.update_title()
        self._update_action.setText(title)
        self._update_action.setVisible(bool(title))

    def _on_update_news(self) -> None:
        """There is a newer version: a line in the menu, and one balloon. The installer
        isn't signed, so nothing here could tell a real one from a false one: the
        download is left to the browser and to you."""
        up = self._updates
        self._show_update_line()
        if up.notice_due():
            self._on_notification(f"früt Flow {up.newest} is here",
                                  "Click here to download it. Your settings stay.")
            self._balloon = "update"
            up.was_told()

    def _on_balloon_clicked(self) -> None:
        if self._balloon == "update":
            self.open_download_page()

    def open_download_page(self) -> None:
        try:
            winplat.open_uri(flow._DOWNLOAD_PAGE)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't open the download page: {e}", flush=True)

    def _on_notification(self, title: str, message: str) -> None:
        self._balloon = ""
        self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 12000)

    def _on_invalidate(self) -> None:
        if self._popover is not None:
            self._popover.hide()
            self._popover.deleteLater()
            self._popover = None

    def hud(self):
        if self._hud is None:
            from .hud import Hud
            self._hud = Hud(self)
        return self._hud

    # ===================================================================== tray

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._tray_icon("⏬"), self)
        self.tray.setToolTip("früt Flow — starting…")
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.messageClicked.connect(self._on_balloon_clicked)
        menu = QMenu()
        self._menu = menu
        self._update_action = QAction("", menu)
        self._update_action.triggered.connect(self.open_download_page)
        self._update_action.setVisible(False)       # until there is one
        menu.addAction(self._update_action)
        for title, fn in (("History…", self.show_history),
                          ("Transcribe Audio File…", self.show_transcribe),
                          ("Teach a Word…", self.teach_word),
                          ("Settings…", self.show_settings),
                          ("Welcome / Setup…", self.show_onboarding),
                          (None, None),
                          ("Restart", self.restart),
                          ("Open Log", self.open_log),
                          ("Microphone Privacy Settings…", self.open_mic_privacy),
                          (None, None),
                          ("Quit früt Flow", self.quit)):
            if title is None:
                menu.addSeparator()
                continue
            act = QAction(title, menu)
            act.triggered.connect(fn)
            menu.addAction(act)
        self.tray.setContextMenu(menu)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.toggle_popover()

    def toggle_popover(self) -> None:
        pop = self._popover
        if pop is not None and pop.isVisible():
            pop.hide()
            return
        if pop is not None and time.monotonic() - pop.closed_at < 0.25:
            return    # this click is the one that just closed it
        try:
            if pop is None:
                from .popover import Popover
                pop = self._popover = Popover(self)
            pop.popup_near(self.tray.geometry())
        except Exception as e:  # noqa: BLE001  never leave the app uncontrollable
            print(f"[flow] pop-up failed ({e}); showing the menu.", flush=True)
            from PySide6.QtGui import QCursor
            self._menu.popup(QCursor.pos())

    _ICON_CACHE: dict = {}

    def _tray_icon(self, glyph: str) -> QIcon:
        """A microphone that changes colour with the state (the Mac shows a
        🎙️/🔴/⏳/⚠️ in the menu bar). White on a dark taskbar, black on a light one."""
        dark_bar = T.taskbar_is_dark()
        key = (glyph, dark_bar)
        ic = self._ICON_CACHE.get(key)
        if ic is not None:
            return ic
        base = QColor(255, 255, 255) if dark_bar else QColor(20, 20, 20)
        accent = T.ACCENT if dark_bar else QColor("#57851A")
        color = {"🔴": accent, "⏳": T.AMBER, "⏬": base, "⚠️": T.RED}.get(glyph, base)
        ic = QIcon()
        for px in (16, 20, 24, 32, 40, 48, 64):
            img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            name = "microphone-fill" if glyph in ("🔴", "⏳") else "microphone"
            pm = T.glyph(name, px, color, 1.0)
            p.drawPixmap(0, 0, pm)
            if glyph == "⏬":
                d = max(4, px // 3)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.AMBER)
                p.drawEllipse(px - d, px - d, d, d)
            p.end()
            ic.addPixmap(QPixmap.fromImage(img))
        self._ICON_CACHE[key] = ic
        return ic

    # ===================================================================== actions

    def _window(self, key: str, factory):
        w = self._windows.get(key)
        if w is None:
            w = factory()
            self._windows[key] = w
        try:
            w.show_and_raise()
        except AttributeError:
            w.show()
            w.raise_()
            w.activateWindow()
        return w

    def show_history(self):
        from .history import HistoryWindow
        return self._window("history", lambda: HistoryWindow(self))

    def show_settings(self, pane: str | None = None):
        from .settings import SettingsWindow
        w = self._window("settings", lambda: SettingsWindow(self))
        if pane and hasattr(w, "show_pane"):
            w.show_pane(pane)
        return w

    def show_transcribe(self):
        from .transcribe import TranscribeWindow
        return self._window("transcribe", lambda: TranscribeWindow(self))

    def show_onboarding(self):
        from .onboarding import OnboardingWindow
        return self._window("onboarding", lambda: OnboardingWindow(self))

    def forget_window(self, key: str) -> None:
        """Windows call this from closeEvent; the next open builds a fresh one
        (picks up a theme change). Deferred a tick: dropping the last reference
        inside the widget's own closeEvent would delete it mid-event. Only the
        window registered right now is dropped, so a theme rebuild's fresh
        window survives its predecessor's close."""
        w = self._windows.get(key)
        if w is None:
            return

        def drop():
            if self._windows.get(key) is w:
                self._windows.pop(key, None)
        QTimer.singleShot(0, drop)

    def rebuild_windows(self) -> None:
        """Theme changed: close and reopen every open themed window."""
        for key in ("settings", "history", "onboarding"):
            w = self._windows.pop(key, None)
            if w is not None and w.isVisible():
                geo = w.geometry()
                pane = getattr(w, "current_pane", None)
                w.close()
                nw = {"settings": self.show_settings, "history": self.show_history,
                      "onboarding": self.show_onboarding}[key]()
                nw.setGeometry(geo)
                if pane and hasattr(nw, "show_pane"):
                    nw.show_pane(pane)

    def teach_word(self):
        """Teach a Word from the tray: the app field starts with the app you
        were in before clicking the tray (the Mac pre-fills the frontmost app)."""
        from .dialogs import teach_word
        hint = ""
        try:
            hwnd = self._last_external_hwnd
            if hwnd:
                path = winplat.process_image_path(winplat._window_pid(hwnd))
                hint = winplat.file_description(path) if path else ""
        except Exception:  # noqa: BLE001
            hint = ""
        teach_word(None, app_hint=hint)

    def toggle_record_from_ui(self) -> None:
        """The pop-up's Start/Stop: hand focus back to the app the user was in
        (clicking the tray took it), then start or stop like the hotkey."""
        app = self.app
        if app is None:
            return
        hwnd = self._last_external_hwnd
        if hwnd:
            try:
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:  # noqa: BLE001
                pass
        app.toggle_from_ui()

    def _track_foreground(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            if not hwnd:
                return
            pid = ctypes.c_ulong(0)
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                return
            buf = ctypes.create_unicode_buffer(64)
            ctypes.windll.user32.GetClassNameW(hwnd, buf, 64)
            if buf.value in ("Shell_TrayWnd", "NotifyIconOverflowWindow",
                             "TopLevelWindowForOverflowXamlIsland", "Shell_SecondaryTrayWnd",
                             "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow"):
                return
            self._last_external_hwnd = hwnd
        except Exception:  # noqa: BLE001
            pass

    def save_setting(self, key: str, value) -> bool:
        """Settings' _save: write one key to config.json, update the live
        config, and apply what applies live."""
        app = self.app
        if key == "hotkey" and app is not None and not app.apply_hotkey(value):
            return False                   # like the Mac: only a hotkey that applied is saved
        ok = flow._settings_config_save(key, value)
        try:
            norm = flow._normalize_config({**self.cfg, key: value})
            value = norm.get(key, value)
        except Exception:  # noqa: BLE001
            pass
        if not (key == "hotkey" and app is not None):   # apply_hotkey set it already
            self.cfg[key] = value
        if key == "mode":
            self.invalidate_popover()
        elif key == "appearance":
            T.set_preference(value)
            QTimer.singleShot(0, self.rebuild_windows)
        elif key == "show_hud" and not value and self._hud is not None:
            self._hud.hide_hud()
        elif key == "debug" and app is not None:
            app.debug = bool(value)
        elif key in ("max_record_seconds", "warn_before_max_seconds",
                     "max_processing_seconds") and app is not None:
            app._MAX_RECORD_SECONDS = float(self.cfg.get("max_record_seconds", 120))
            app._warn_before = float(self.cfg.get("warn_before_max_seconds", 10))
            app._max_processing = float(self.cfg.get("max_processing_seconds", 120))
        if key in ("cleanup", "style", "app_profiles", "local_repair_model") \
                and flow.needs_local_model(self.cfg):
            spec = models.llm_spec(self.cfg.get("local_repair_model", ""))
            if not models.is_installed(spec):
                self.download_model(spec)
            elif app is not None:
                app.request_repair_preload()
        return ok

    def restart(self) -> None:
        print("[flow] restart requested.", flush=True)
        try:
            flow._relaunch_app_detached()
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't schedule the relaunch ({e}).", flush=True)
        self.quit()

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        print("[flow] quitting.", flush=True)
        if self._updates is not None:
            self._updates.stop()
        try:
            if self.app is not None:
                self.app.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            rep = flow._LOCAL_REPAIRER
            if rep is not None:
                rep.close()
        except Exception:  # noqa: BLE001
            pass
        self.tray.hide()
        self.qapp.quit()
        # PortAudio's exit handler can hang on a stuck audio device; a quit
        # must always quit.
        threading.Timer(3.0, lambda: os._exit(0)).start()

    def open_log(self) -> None:
        try:
            winplat.open_uri(str(flow.CONFIG_DIR / "flow.log"))
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't open the log: {e}", flush=True)

    def open_mic_privacy(self) -> None:
        try:
            winplat.open_uri("ms-settings:privacy-microphone")
        except Exception:  # noqa: BLE001
            pass

    def _on_instance_message(self) -> None:
        sock = self._server.nextPendingConnection()
        if sock is None:
            return
        sock.waitForReadyRead(500)
        msg = bytes(sock.readAll()).decode("utf-8", "ignore").strip() or "show"
        sock.disconnectFromServer()
        print(f"[flow] another launch asked to '{msg}'.", flush=True)
        if msg == "settings":
            self.show_settings()
        else:
            self.show_history()


def run(args) -> int:
    if sys.platform == "win32":
        try:
            import ctypes
            # Our own taskbar identity (icon, grouping) instead of python.exe's.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("frutflow.dictation")
        except Exception:  # noqa: BLE001
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication(sys.argv[:1])
    qapp.setApplicationName("früt Flow")
    qapp.setApplicationDisplayName("früt Flow")
    qapp.setApplicationVersion(__version__)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(T.app_icon())
    if args.selftest_ui:
        from . import preview
        return preview.render_all(qapp, args.selftest_ui)
    shell = Shell(qapp, args)
    shell.start()
    if args.relaunch:
        print("[flow] restarted.", flush=True)
    return qapp.exec()

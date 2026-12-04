"""The recording HUD: the floating waveform pill near the bottom of the screen.

A one-to-one port of the macOS _HudController (see the Mac reference renders):
a 280×44 charcoal capsule with a breathing lime dot, 25 bars that follow the
live microphone level, an m:ss clock and a round Stop button, plus a one-line
hint under it. While a clip is transcribed it goes still and grey with the word
"Transcribing" in place of the bars.

It must never take focus — the paste has to land in the app you were typing
into — so it is a frameless tool window that doesn't accept focus and is shown
without activating. Clicking Stop doesn't activate it either. Every method
swallows its own errors: a HUD problem can never break a dictation.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QCursor, QGuiApplication, QImage, QPainter, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import QWidget

import flow

from ..meter import recorder_level
from . import theme as T

D = T.DARK

PILL_W, PILL_H, HINT_H, GAP_V = 280.0, 44.0, 16.0, 8.0
SHADOW = 14.0                       # room around the pill for the drop shadow
PANEL_W = PILL_W + 2 * SHADOW
PANEL_H = PILL_H + GAP_V + HINT_H + 2 * SHADOW
DOT, STOP, CLOCK_W = 8.0, 28.0, 36.0
PAD_L, PAD_R, GAP = 16.0, (PILL_H - STOP) / 2.0, 12.0
WAVE_H, BAR_W, BAR_PITCH = 20.0, 2.0, 6.0
BAR_MIN, WAVE_DT = 0.14, 0.05
STOP_X = PILL_W - PAD_R - STOP
CLOCK_X = STOP_X - GAP - CLOCK_W
WAVE_X = PAD_L + DOT + GAP
WAVE_W = CLOCK_X - GAP - WAVE_X
NBARS = int((WAVE_W - BAR_W) // BAR_PITCH) + 1
WAVE_INSET = (WAVE_W - ((NBARS - 1) * BAR_PITCH + BAR_W)) / 2.0
PILL_BG = QColor.fromRgbF(0.110, 0.110, 0.118, 0.94)


class Hud(QWidget):

    def __init__(self, controller):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.NoDropShadowWindowHint)
        self._ctl = controller            # the shell: .app, .cfg
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.setFixedSize(int(PANEL_W), int(PANEL_H))
        self.setMouseTracking(True)
        self.state = "hidden"             # hidden | listening | transcribing
        self._t0 = time.monotonic()
        self._clock = "0:00"
        self._hint = ""
        self._hist = [0.0] * NBARS
        self._shown = [0.0] * NBARS        # eased bar heights actually drawn
        self._env = 0.0
        self._stop_hover = False
        self._stop_down = False
        self._phase0 = time.monotonic()
        self._wave = QTimer(self)
        self._wave.setInterval(int(WAVE_DT * 1000))
        self._wave.timeout.connect(self._wave_tick)
        self._anim = QTimer(self)          # 60 Hz repaint for the breathing dot / easing
        self._anim.setInterval(16)
        self._anim.timeout.connect(self._anim_tick)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._clock_tick)

    # -- geometry ---------------------------------------------------------------

    def _pill_rect(self) -> QRectF:
        return QRectF(SHADOW, SHADOW, PILL_W, PILL_H)

    def _stop_rect(self) -> QRectF:
        return QRectF(SHADOW + STOP_X, SHADOW + PAD_R, STOP, STOP)

    def _position(self) -> None:
        """Centred, 24 px above the bottom of the work area (the taskbar's top)
        of the screen you're working on."""
        screen = None
        try:
            from .. import winplat
            app = winplat.foreground_app()
            if app is not None and app.hwnd:
                screen = _screen_of_hwnd(app.hwnd)
        except Exception:  # noqa: BLE001
            screen = None
        screen = screen or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        g = screen.availableGeometry()
        x = g.x() + (g.width() - PANEL_W) / 2
        y = g.y() + g.height() - 24 - (PANEL_H - SHADOW)
        self.move(int(round(x)), int(round(y)))

    # -- state ----------------------------------------------------------------------

    def _hint_text(self) -> str:
        app = getattr(self._ctl, "app", None)
        name = getattr(app, "hotkey_name", None) or self._ctl.cfg.get("hotkey", "")
        sym = flow._hotkey_glyph(str(name))
        if self._ctl.cfg.get("mode") == "hold":
            if app is not None and getattr(app, "_locked", False):
                return "Press ` again to stop"
            return f"Release {sym} to insert"
        return f"Tap {sym} to stop"

    def show_listening(self) -> None:
        try:
            fresh = self.state == "hidden"
            new_capture = self.state != "listening"
            self.state = "listening"
            if new_capture:
                self._t0 = time.monotonic()
                self._clock = "0:00"
                self._hist = [0.0] * NBARS
                self._shown = [0.0] * NBARS
                self._env = 0.0
                rec = getattr(getattr(self._ctl, "app", None), "recorder", None)
                if rec is not None and hasattr(rec, "level"):
                    rec.level = 0.0
            self._hint = self._hint_text()
            if fresh:
                self._position()
                self.show()
                self.raise_()
            self._phase0 = time.monotonic() if new_capture else self._phase0
            if not self._wave.isActive():
                self._wave.start()
            if not self._anim.isActive():
                self._anim.start()
            if not self._tick.isActive():
                self._tick.start()
            self.update()
        except Exception:  # noqa: BLE001
            pass

    def show_transcribing(self) -> None:
        try:
            if self.state == "hidden":
                self._t0 = time.monotonic()
                self._clock = "0:00"
                self._position()
                self.show()
                self.raise_()
            self.state = "transcribing"
            self._wave.stop()
            self._anim.stop()
            if not self._tick.isActive():
                self._tick.start()
            self.update()
        except Exception:  # noqa: BLE001
            pass

    def hide_hud(self) -> None:
        try:
            self.state = "hidden"
            self._wave.stop()
            self._anim.stop()
            self._tick.stop()
            self.hide()
        except Exception:  # noqa: BLE001
            pass

    def apply_glyph(self, glyph: str) -> None:
        if not self._ctl.cfg.get("show_hud", True):
            self.hide_hud()
            return
        if glyph == "🔴":
            self.show_listening()
        elif glyph == "⏳":
            self.show_transcribing()
        else:
            self.hide_hud()

    # -- timers ---------------------------------------------------------------------

    def _clock_tick(self) -> None:
        secs = max(0, int(time.monotonic() - self._t0))
        self._clock = "%d:%02d" % (secs // 60, secs % 60)
        self.update()

    def _wave_tick(self) -> None:
        try:
            rec = getattr(getattr(self._ctl, "app", None), "recorder", None)
            # recorder.level if flow.Recorder still writes it, else the RMS of
            # the newest recorded block (meter.py explains why both).
            raw = recorder_level(rec) if rec is not None else 0.0
            db = 20.0 * math.log10(max(raw, 1e-6))
            x = min(1.0, max(0.0, (db + 52.0) / 36.0))
            self._env = x if x > self._env else self._env * 0.6 + x * 0.4
            self._hist.pop(0)
            self._hist.append(self._env)
        except Exception:  # noqa: BLE001
            pass

    def _anim_tick(self) -> None:
        # Ease each bar toward its target over ~50 ms, like the Mac's implicit
        # CALayer animation between the 20 Hz level samples.
        self._shown = [s + (h - s) * 0.45 for s, h in zip(self._shown, self._hist)]
        self.update()

    # -- mouse (the Stop button) ------------------------------------------------------

    def mouseMoveEvent(self, e):
        hov = self.state == "listening" and self._stop_rect().contains(e.position())
        if hov != self._stop_hover:
            self._stop_hover = hov
            self.setCursor(Qt.CursorShape.PointingHandCursor if hov else Qt.CursorShape.ArrowCursor)
            self.setToolTip("Stop" if hov else "")
            self.update()

    def leaveEvent(self, _e):
        if self._stop_hover:
            self._stop_hover = False
            self.update()

    def mousePressEvent(self, e):
        if self.state == "listening" and self._stop_rect().contains(e.position()):
            self._stop_down = True
            self.update()

    def mouseReleaseEvent(self, e):
        down, self._stop_down = self._stop_down, False
        if down and self._stop_rect().contains(e.position()):
            try:
                app = getattr(self._ctl, "app", None)
                if app is not None:
                    app._request_capture(False)
            except Exception:  # noqa: BLE001
                pass
        self.update()

    # -- painting ---------------------------------------------------------------------------

    def _hint_shadow(self, hint_r: QRectF) -> QImage:
        key = (self._hint, self.devicePixelRatioF())
        if getattr(self, "_shadow_key", None) != key:
            self._shadow_key = key
            self._shadow_img = _blurred_text(self._hint, int(PILL_W), int(HINT_H + 12),
                                             self.devicePixelRatioF())
        return self._shadow_img

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pill = self._pill_rect()
        # soft drop shadow (the macOS window-server shadow)
        for i in range(10, 0, -1):
            a = 0.018 * (11 - i) / 10
            r = pill.adjusted(-i, -i + 3, i, i + 3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor.fromRgbF(0, 0, 0, a))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setBrush(PILL_BG)
        p.setPen(QPen(D.white(0.12), 1.0))
        p.drawRoundedRect(pill.adjusted(0.5, 0.5, -0.5, -0.5), PILL_H / 2 - 0.5, PILL_H / 2 - 0.5)
        ox, oy = pill.x(), pill.y()
        listening = self.state == "listening"
        # status dot (breathing 0.5 → 1.0 → 0.5 over 1.5 s while listening)
        dot = QRectF(ox + PAD_L, oy + (PILL_H - DOT) / 2, DOT, DOT)
        if listening:
            t = (time.monotonic() - self._phase0) % 1.5
            k = t / 0.75 if t < 0.75 else (1.5 - t) / 0.75
            op = 0.5 + 0.5 * k
            # glow: the Mac's 6 px lime layer shadow at 0.8, breathing with the dot
            grad = QRadialGradient(dot.center(), DOT / 2 + 6)
            inner = QColor(T.ACCENT)
            inner.setAlphaF(0.55 * op)
            outer = QColor(T.ACCENT)
            outer.setAlphaF(0.0)
            grad.setColorAt(0.0, inner)
            grad.setColorAt(0.45, inner)
            grad.setColorAt(1.0, outer)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawEllipse(dot.center(), DOT / 2 + 6, DOT / 2 + 6)
            c = QColor(T.ACCENT)
            c.setAlphaF(op)
            p.setBrush(c)
        else:
            p.setBrush(D.white(0.45))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(dot)
        if listening:
            bar = QColor(T.ACCENT)
            bar.setAlphaF(0.85)
            p.setBrush(bar)
            wy = oy + (PILL_H - WAVE_H) / 2
            for i, v in enumerate(self._shown):
                s = BAR_MIN + (1 - BAR_MIN) * max(0.0, min(1.0, v))
                h = WAVE_H * s
                x = ox + WAVE_X + WAVE_INSET + i * BAR_PITCH
                p.drawRoundedRect(QRectF(x, wy + (WAVE_H - h) / 2, BAR_W, h), 1.0, 1.0)
        else:
            p.setFont(T.font(T.BODY, T.REGULAR))
            p.setPen(D.white(0.72))
            p.drawText(QRectF(ox + WAVE_X, oy, WAVE_W, PILL_H),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Transcribing")
        # clock
        p.setFont(T.font(T.CAPTION, T.MEDIUM, tabular=True))
        p.setPen(D.white(0.72) if listening else D.white(0.45))
        right = (CLOCK_X + CLOCK_W) if listening else (PILL_W - PAD_L)
        p.drawText(QRectF(ox + right - CLOCK_W - 10, oy, CLOCK_W + 10, PILL_H),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._clock)
        if listening:
            sr = self._stop_rect()
            fill = D.white(0.18 if self._stop_down else 0.14 if self._stop_hover else 0.10)
            p.setBrush(fill)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(sr)
            pm = T.glyph("stop-fill", 10, D.white(0.80), self.devicePixelRatioF())
            p.drawPixmap(QPointF(sr.center().x() - 5, sr.center().y() - 5), pm)
            # hint under the pill, over a soft dark shadow so it reads over any
            # app (the Mac's NSShadow: black 0.6, blur 3)
            hint_r = QRectF(SHADOW, oy + PILL_H + GAP_V, PILL_W, HINT_H)
            p.setFont(T.font(T.CAPTION, T.REGULAR))
            p.drawImage(QPointF(hint_r.x(), hint_r.y() - 6), self._hint_shadow(hint_r))
            # White 0.62 rather than the Mac's 0.42: Windows has no blurred
            # text shadow to lift a fainter hint off a bright window.
            p.setPen(D.white(0.62))
            p.drawText(hint_r, Qt.AlignmentFlag.AlignCenter, self._hint)
        p.end()


def _blurred_text(text: str, width: int, height: int, dpr: float) -> QImage:
    """`text` in black, centred exactly where the hint draws it, blurred like
    a 3 px shadow (three box-blur passes ≈ a Gaussian)."""
    import numpy as np
    w, h = max(1, int(width * dpr)), max(1, int(height * dpr))
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    img.setDevicePixelRatio(dpr)      # before the painter, so it draws in logical px
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setFont(T.font(T.CAPTION, T.REGULAR))
    p.setPen(QColor(0, 0, 0, 255))
    p.drawText(QRectF(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    ptr = img.constBits()
    a = np.frombuffer(ptr, np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
    alpha = a[:, : w * 4].reshape(h, w, 4)[:, :, 3].astype(np.float32)
    r = max(1, int(round(1.6 * dpr)))
    for _ in range(3):
        for axis in (0, 1):
            pad = [(0, 0), (0, 0)]
            pad[axis] = (r + 1, r)
            c = np.cumsum(np.pad(alpha, pad), axis=axis)
            if axis == 0:
                alpha = (c[2 * r + 1:, :] - c[:-2 * r - 1, :]) / (2 * r + 1)
            else:
                alpha = (c[:, 2 * r + 1:] - c[:, :-2 * r - 1]) / (2 * r + 1)
    alpha = np.clip(alpha * 0.75, 0, 255).astype(np.uint8)
    out = np.zeros((h, w, 4), np.uint8)
    out[:, :, 3] = alpha      # black, premultiplied: colour channels stay 0
    shadow = QImage(out.tobytes(), w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
    shadow.setDevicePixelRatio(dpr)
    return shadow


def _screen_of_hwnd(hwnd):
    """The QScreen holding most of a window (the HUD goes where you type)."""
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        if not ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return None
        cx = (rect.left + rect.right) // 2
        cy = (rect.top + rect.bottom) // 2
        for s in QGuiApplication.screens():
            g = s.geometry()
            dpr = s.devicePixelRatio()
            # GetWindowRect is in physical pixels; screen geometry is logical.
            phys = QRectF(g.x() * dpr, g.y() * dpr, g.width() * dpr, g.height() * dpr)
            if phys.contains(QPointF(cx, cy)):
                return s
    except Exception:  # noqa: BLE001
        return None
    return None

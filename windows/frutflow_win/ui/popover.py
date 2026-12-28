"""The tray pop-up: the macOS menu-bar popover, one to one.

326 px wide, always dark: the app badge, "früt Flow" and a status capsule; the
push-to-talk card (key chip + "Hold Ctrl + Win to dictate", and a Start/Stop
button in toggle mode); Download früt Flow X… while there is a newer version;
History, Transcribe Audio File…, Teach a Word…, Settings…; then Restart and
Quit früt Flow. It opens above the tray icon and closes on any click outside,
like the Mac popover closes on a click elsewhere.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

import flow

from . import theme as T
from .widgets import AccentButton, Hairline, HoverRow, Keycap, Text, text_width

D = T.DARK
PW = 326
RADIUS = 10


class _StatusCapsule(QWidget):
    TEXTS = {"🔴": "Listening…", "⏳": "Transcribing…", "⚠️": "Hotkey unavailable"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._glyph = "🎙️"
        self._text = "Idle"
        self.setFixedHeight(18)
        self._fit()

    def _fit(self):
        self.setFixedWidth(int(17 + text_width(self._text, T.CAPTION, T.REGULAR) + 9))

    def set_glyph(self, glyph: str, label: str = "") -> None:
        self._glyph = glyph
        if glyph == "⏬":
            self._text = label or "Setting up…"
        else:
            self._text = self.TEXTS.get(glyph, "Idle")
        self._fit()
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(D.HOVER_FILL)
        p.drawRoundedRect(r, 9, 9)
        dot_c, glow = {"🔴": (T.ACCENT, 0.9), "⏳": (T.AMBER, 0.8), "⏬": (T.AMBER, 0.8),
                       "⚠️": (T.RED, 0.0)}.get(self._glyph, (D.white(0.40), 0.0))
        dot = QRectF(7, 6, 6, 6)
        if glow:
            g = QColor(dot_c)
            for i in range(4, 0, -1):
                g.setAlphaF(glow * 0.12 * (5 - i) / 4)
                p.setBrush(g)
                p.drawEllipse(dot.adjusted(-i, -i, i, i))
        p.setBrush(dot_c)
        p.drawEllipse(dot)
        p.setFont(T.font(T.CAPTION, T.REGULAR))
        p.setPen(D.TEXT_2)
        p.drawText(QRectF(17, 0, r.width() - 17, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)
        p.end()


class _Card(QWidget):
    def paintEvent(self, _e):
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTAINER, D.CARD_FILL)
        p.end()


class _Icon(QWidget):
    def __init__(self, size: int, parent=None):
        super().__init__(parent)
        self._pm = T.app_pixmap(size)
        self.setFixedSize(size, size)

    def paintEvent(self, _e):
        if not self._pm.isNull():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), self._pm)
            p.end()


class Popover(QWidget):

    def __init__(self, shell):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self._shell = shell
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.closed_at = 0.0
        self._build()

    # -- build -------------------------------------------------------------------

    def _build(self) -> None:
        cfg = self._shell.cfg
        app = self._shell.app
        hotkey = getattr(app, "hotkey_name", None) or cfg.get("hotkey", "")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 8, 0, 8)
        root.setSpacing(0)

        header = QWidget()
        header.setFixedHeight(42)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(11, 0, 14, 0)
        hl.setSpacing(7)
        hl.addWidget(_Icon(32))
        hl.addWidget(Text("früt Flow", T.BODY, T.SEMIBOLD, D.TEXT_1))
        hl.addStretch(1)
        self.status = _StatusCapsule()
        hl.addWidget(self.status, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(header)

        card_wrap = QWidget()
        cw = QHBoxLayout(card_wrap)
        cw.setContentsMargins(8, 0, 8, 0)
        card = _Card()
        card.setFixedHeight(42)
        cl = QHBoxLayout(card)
        cl.setContentsMargins(12, 0, 10, 0)
        cl.setSpacing(10)
        cap = Keycap(flow._hotkey_glyph(str(hotkey)), D)
        cl.addWidget(cap)
        toggle = cfg.get("mode") == "toggle"
        words = flow._hotkey_display_name(str(hotkey))
        avail = PW - 16 - 12 - cap.width() - 10 - 12 - (66 if toggle else 0)
        cands = ([f"Tap {words} to start and stop", "Tap to start and stop"] if toggle
                 else [f"Hold {words} to dictate", "Hold to dictate"])
        hint = next((c for c in cands if text_width(c, T.BODY, T.REGULAR) + 4 <= avail), cands[-1])
        cl.addWidget(Text(hint, T.BODY, T.REGULAR, D.white(0.75)), 1)
        self.toggle_btn = None
        if toggle:
            self.toggle_btn = AccentButton("Start", D)
            self.toggle_btn.setFixedSize(58, 24)
            self.toggle_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.toggle_btn.clicked.connect(self._toggle_record)
            cl.addWidget(self.toggle_btn)
        cw.addWidget(card)
        root.addWidget(card_wrap)
        root.addSpacing(8)
        root.addWidget(Hairline(D.DIVIDER))
        root.addSpacing(6)

        def row(title, glyph, action, **kw):
            wrap = QWidget()
            lay = QHBoxLayout(wrap)
            lay.setContentsMargins(8, 0, 8, 0)
            r = HoverRow(title, glyph, D, **kw)
            r.clicked.connect(lambda: self._run(action))
            lay.addWidget(r)
            root.addWidget(wrap)
            return r

        self.update_row = row("", "tray-arrow-down", self._shell.open_download_page)
        row("History", "clock-counter-clockwise", self._shell.show_history, chevron=True)
        row("Transcribe Audio File…", "waveform", self._shell.show_transcribe)
        row("Teach a Word…", "graduation-cap", self._shell.teach_word)
        row("Settings…", "gear-six", self._shell.show_settings)
        root.addSpacing(6)
        root.addWidget(Hairline(D.DIVIDER))
        root.addSpacing(6)
        row("Restart", "arrow-clockwise", self._shell.restart, height=28, quiet=True)
        row("Quit früt Flow", "power", self._shell.quit, height=28, quiet=True, danger=True)
        self.setFixedWidth(PW)
        self.refresh()
        self.adjustSize()

    # -- behaviour ----------------------------------------------------------------

    def refresh(self) -> None:
        shell = self._shell
        glyph = shell.last_glyph or "🎙️"
        self.status.set_glyph(glyph, shell.setup_label)
        if self.toggle_btn is not None:
            rec = getattr(getattr(shell.app, "recorder", None), "recording", False)
            self.toggle_btn.setText("Stop" if rec else "Start")
            self.toggle_btn.setEnabled(shell.app is not None)
            self.toggle_btn.update()
        if not self.isVisible():     # while it is open, no row moves under the mouse
            title = shell.update_title()
            self.update_row.set_title(title)
            self.update_row.parentWidget().setVisible(bool(title))

    def _run(self, action) -> None:
        # Close first, so a window the action opens isn't fighting the popup.
        self.hide()
        try:
            action()
        except Exception as e:  # noqa: BLE001
            print(f"[flow] popover action failed: {e}", flush=True)

    def _toggle_record(self) -> None:
        self.hide()
        self._shell.toggle_record_from_ui()

    def hideEvent(self, e):
        self.closed_at = time.monotonic()
        super().hideEvent(e)

    def popup_near(self, anchor: QRect | None) -> None:
        """Open next to the tray icon (or the mouse, when Windows tucked the
        icon into the overflow area), inside the screen's work area."""
        self.refresh()
        self.adjustSize()
        pos = anchor.center() if anchor is not None and anchor.isValid() and \
            not anchor.isEmpty() else QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        full = screen.geometry()
        w, h = self.width(), self.height()
        gap = 8
        # The taskbar is wherever the work area stops short of the screen.
        if avail.bottom() < full.bottom():          # bottom (the default)
            x, y = pos.x() - w // 2, avail.bottom() - h - gap
        elif avail.top() > full.top():               # top
            x, y = pos.x() - w // 2, avail.top() + gap
        elif avail.left() > full.left():             # left
            x, y = avail.left() + gap, pos.y() - h // 2
        elif avail.right() < full.right():           # right
            x, y = avail.right() - w - gap, pos.y() - h // 2
        else:                                        # auto-hidden taskbar
            x, y = pos.x() - w // 2, pos.y() - h - gap
        x = max(avail.left() + gap, min(x, avail.right() - w - gap))
        y = max(avail.top() + gap, min(y, avail.bottom() - h - gap))
        self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(D.white(0.10), 1.0))
        p.setBrush(QColor.fromRgbF(0.118, 0.118, 0.125, 0.985))
        p.drawRoundedRect(r, RADIUS, RADIUS)
        p.end()

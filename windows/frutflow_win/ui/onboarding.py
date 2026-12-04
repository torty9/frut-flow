"""The Welcome window: first-run setup, the macOS onboarding re-thought for Windows.

The Mac's Welcome window walks through Welcome → Permissions → All set. On
Windows the first launch also has to fetch the models (661 MB for speech, plus
1.1 GB for on-device cleanup), and the only permission is the microphone
privacy switch, so the steps become:

    1 Welcome      the Mac's welcome: app icon, headline, three feature rows
    2 Setting up   the model downloads with live progress, and the microphone
                   (with the exact name of the Windows switch that is off)
    3 Try it       the hotkey as key caps, live Listening / Transcribing, and a
                   real "Try typing with your voice" box the first dictation
                   lands in: "It works!"
    4 All set      where früt Flow lives (the tray, by the clock) and what's there

The look is the Mac's, token for token: 500 wide, each step's block centred
above a 64 px bottom bar with Back, the step dots and ONE lime primary; grey
glyphs on hairlines, cards for the setup rows, no tiles, no shadows. The Mac's
28 pt title-bar strip is dropped — Windows draws its title bar outside the
client area — so the client is 500×532.

The shell drives it from the GUI thread (see shell.py): on_setup() with
download progress, on_ready() once dictation works, on_failed() when startup
stopped. Closing the window never stops setup; that runs on the shell's thread.
"""

from __future__ import annotations

import math
import sys

from PySide6.QtCore import QDate, QEvent, QLocale, QPointF, QRectF, Qt, QTime, QTimer
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPalette,
                           QPen, QTextCursor, QTextLayout, QTextOption)
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QPlainTextEdit,
                               QStackedWidget, QVBoxLayout, QWidget)

import flow

from .. import models, winplat
from . import theme as T
from .widgets import AccentButton, Hairline, QuietButton, css_color, text_width

WIN_W, WIN_H = 500, 532
BAR_H = 64
BODY_H = WIN_H - BAR_H      # 468: the band a step is centred in (the Mac's 28..496)
PARA_W = 320                # a step's paragraph: 320 wide, centred
PARA_GAP = 4.5              # its extra line spacing ("line-height 1.55")
ROW_W = 388                 # feature rows: 500 − 2 × 56
CARD_W = 432                # setup cards: 500 − 2 × 34
FIELD_W = 330               # the try-it field / tray picture
SIDE = 20                   # bottom-bar side margin
STEPS = 4

# The Mac onboarding's own dynamic colours: (dark, light).
_DOT_ON = ((1, 1, 1, 0.85), (0, 0, 0, 0.75))
_DOT_OFF = ((1, 1, 1, 0.22), (0, 0, 0, 0.20))
_FIELD_BG = ((0, 0, 0, 0.26), (0, 0, 0, 0.06))
_FIELD_RIM = ((1, 1, 1, 0.08), (0, 0, 0, 0.12))


def _dyn(pal: T.Palette, pair) -> QColor:
    return QColor.fromRgbF(*(pair[0] if pal.is_dark else pair[1]))


# ---- text -----------------------------------------------------------------------


def _slice16(s: str, start: int, n: int) -> str:
    """s[start:start+n] in UTF-16 code units (what QTextLayout counts in)."""
    if len(s.encode("utf-16-le")) == 2 * len(s):
        return s[start:start + n]
    b = s.encode("utf-16-le")
    return b[2 * start:2 * (start + n)].decode("utf-16-le", "ignore")


def _wrap(text: str, font: QFont, width: float, max_lines: int = 0) -> list[str]:
    """Break `text` into lines no wider than `width` (word boundaries, a long
    word anywhere); with `max_lines`, the last line ends in an ellipsis."""
    spans: list[tuple[str, int, int]] = []
    for para in text.split("\n"):
        if not para:
            spans.append((para, 0, 0))
            continue
        lay = QTextLayout(para, font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        lay.setTextOption(opt)
        lay.beginLayout()
        while True:
            line = lay.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1.0, width))
            spans.append((para, line.textStart(), line.textLength()))
        lay.endLayout()
    lines = [_slice16(p, s, n).rstrip() for p, s, n in spans]
    if max_lines and len(lines) > max_lines:
        rest = " ".join(x for x in lines[max_lines - 1:] if x)
        fm = QFontMetricsF(font)
        lines = lines[:max_lines - 1] + [fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)]
    return lines


class _Para(QWidget):
    """Wrapped text at a fixed width on the Mac's line pitch (LINE_H plus extra
    spacing), drawn line by line: QLabel can't space lines. Its height follows
    the text, so the step's column re-centres when the text changes."""

    def __init__(self, text: str, size: int, weight, color: QColor, *, width: int,
                 align=Qt.AlignmentFlag.AlignLeft, gap: float = 0.0, tracking: float = 0.0,
                 max_lines: int = 0, parent=None):
        super().__init__(parent)
        f = T.font(size, weight)
        if tracking:
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking)
        self._font = f
        self._line_h = T.LINE_H.get(size, size + 3)
        self._gap = gap
        self._align = align
        self._color = QColor(color)
        self._max = max_lines
        self._text = text
        self._lines: list[str] = []
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedWidth(max(1, int(width)))
        self._relayout()

    def text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self._relayout()

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    def set_width(self, width: int) -> None:
        width = max(1, int(width))
        if width != self.width():
            self.setFixedWidth(width)
            self._relayout()

    def natural_width(self) -> float:
        fm = QFontMetricsF(self._font)
        return max((fm.horizontalAdvance(x) for x in self._lines), default=0.0)

    def _relayout(self) -> None:
        self._lines = _wrap(self._text, self._font, self.width(), self._max) if self._text else []
        n = len(self._lines)
        self.setFixedHeight(int(math.ceil(n * self._line_h + max(0, n - 1) * self._gap)))
        self.setAccessibleName(self._text)
        self.update()

    def paintEvent(self, _e):
        if not self._lines:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(self._font)
        p.setPen(self._color)
        y = 0.0
        for line in self._lines:
            p.drawText(QRectF(0, y, self.width(), self._line_h),
                       self._align | Qt.AlignmentFlag.AlignVCenter, line)
            y += self._line_h + self._gap
        p.end()


class _Link(QAbstractButton):
    """A quiet text link: TEXT_2, underlined and TEXT_1 under the mouse."""

    def __init__(self, text: str, pal: T.Palette, size: int = T.CAPTION, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._size = size
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.set_text(text)

    def set_text(self, text: str) -> None:
        self.setText(text)
        self.setFixedSize(int(math.ceil(text_width(text, self._size, T.REGULAR))) + 2,
                          T.LINE_H.get(self._size, self._size + 3))
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        f = T.font(self._size, T.REGULAR)
        f.setUnderline(self._hover or self.hasFocus())
        p.setFont(f)
        p.setPen(self._pal.TEXT_1 if self._hover else self._pal.TEXT_2)
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


# ---- small painted pieces ---------------------------------------------------------


class _Glyph(QWidget):
    """A tinted Phosphor glyph (optionally turned, e.g. caret-right → caret-up)."""

    def __init__(self, name: str, size: int, color: QColor, *, rotate: float = 0.0,
                 parent=None):
        super().__init__(parent)
        self._name = name
        self._size = size
        self._color = QColor(color)
        self._rotate = rotate
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._rotate:
            c = self._size / 2
            p.translate(c, c)
            p.rotate(self._rotate)
            p.translate(-c, -c)
        p.drawPixmap(QPointF(0, 0), T.glyph(self._name, self._size, self._color,
                                            self.devicePixelRatioF()))
        p.end()


class _AppIcon(QWidget):
    """The app badge, bare: the artwork carries its own shape (no tile)."""

    def __init__(self, size: int, parent=None):
        super().__init__(parent)
        self._pm = T.app_pixmap(size)
        self.setFixedSize(size, size)

    def paintEvent(self, _e):
        if self._pm.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(self.rect(), self._pm)
        p.end()


class _Dots(QWidget):
    """Step dots: 6 px, 6 apart, only the colour changes ("progress is not an
    action", so they aren't clickable)."""

    def __init__(self, pal: T.Palette, count: int, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._n = count
        self._cur = 0
        self.setFixedSize(count * 12 - 6, 6)

    def set_current(self, i: int) -> None:
        self._cur = i
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self._n):
            p.setBrush(_dyn(self._pal, _DOT_ON if i == self._cur else _DOT_OFF))
            p.drawEllipse(QRectF(i * 12, 0, 6, 6))
        p.end()


class _Bar(QWidget):
    """A thin download bar: lime fill on a CONTROL_FILL track, radius 3."""

    H = 6

    def __init__(self, pal: T.Palette, width: int, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._f = 0.0
        self.setFixedSize(width, self.H)

    def set_fraction(self, f: float) -> None:
        f = max(0.0, min(1.0, float(f)))
        if abs(f - self._f) > 1e-4:
            self._f = f
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect())
        T.fill_round(p, r, 3, self._pal.CONTROL_FILL)
        if self._f > 0:
            T.fill_round(p, QRectF(0, 0, max(float(self.H), r.width() * self._f), r.height()),
                         3, T.ACCENT)
        p.end()


class _FeatureRow(QWidget):
    """A feature: a 16 px grey glyph, a 12 px gutter, a title and a line under
    it (the Mac's _feature_row: glyph at +14, title at +11, subtitle at +30)."""

    def __init__(self, pal: T.Palette, glyph: str, title: str, subtitle: str, *,
                 rotate: float = 0.0, width: int = ROW_W, parent=None):
        super().__init__(parent)
        self.setFixedWidth(width)
        g = _Glyph(glyph, 16, pal.white(0.60), rotate=rotate, parent=self)
        g.move(0, 14)
        self.title = _Para(title, T.BODY, T.MEDIUM, pal.white(0.90), width=width - 28,
                           max_lines=1, parent=self)
        self.title.move(28, 11)
        self.sub = _Para(subtitle, T.SECONDARY, T.REGULAR, pal.white(0.50),
                         width=width - 28, parent=self)
        self.sub.move(28, 30)
        self._fit()

    def set_text(self, title: str, subtitle: str) -> None:
        self.title.set_text(title)
        self.sub.set_text(subtitle)
        self._fit()

    def _fit(self) -> None:
        self.setFixedHeight(30 + self.sub.height() + 14)     # 59 for one line


def _feature_list(pal: T.Palette, rows: list[_FeatureRow]) -> QWidget:
    """Rows on 1 px SEPARATOR hairlines — none above the first or below the last."""
    box = QWidget()
    box.setFixedWidth(ROW_W)
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for i, row in enumerate(rows):
        if i:
            lay.addWidget(Hairline(pal.SEPARATOR))
        lay.addWidget(row)
    return box


class _SetupRow(QWidget):
    """One setup card (the Mac's permission card, 432×60): glyph, title and
    subtitle on the left; on the right a status ("Ready"), a status over a
    download bar, or a quiet button."""

    RIGHT = 150

    def __init__(self, pal: T.Palette, glyph: str, title: str, subtitle: str = "",
                 parent=None):
        super().__init__(parent)
        self._pal = pal
        self.setFixedWidth(CARD_W)
        self._glyph = _Glyph(glyph, 16, pal.white(0.60), parent=self)
        self.title = _Para(title, T.BODY, T.MEDIUM, pal.white(0.90), width=200,
                           max_lines=1, parent=self)
        self.sub = _Para(subtitle, T.SECONDARY, T.REGULAR, pal.white(0.50), width=200,
                         max_lines=3, parent=self)
        self.status = _Para("", T.SECONDARY, T.REGULAR, pal.TEXT_2, width=self.RIGHT,
                            align=Qt.AlignmentFlag.AlignRight, max_lines=1, parent=self)
        self.bar = _Bar(pal, self.RIGHT, self)
        self.button: QuietButton | None = None
        self._has_bar = False
        self._has_button = False
        self._relayout()

    def add_button(self, title: str, slot) -> QuietButton:
        b = QuietButton(title, self._pal, parent=self)
        b.setFixedSize(int(math.ceil(text_width(title, T.BODY, T.REGULAR))) + 28, 26)
        b.clicked.connect(slot)
        self.button = b
        self._relayout()
        return b

    def set_state(self, status: str = "", fraction: float | None = None, *,
                  subtitle: str | None = None, button: bool = False) -> None:
        self.status.set_text(status)
        self._has_bar = fraction is not None
        if fraction is not None:
            self.bar.set_fraction(fraction)
        if subtitle is not None:
            self.sub.set_text(subtitle)
        self._has_button = bool(button and self.button is not None)
        self._relayout()

    def _relayout(self) -> None:
        if self._has_button:
            rw = self.button.width()
        elif self._has_bar:
            rw = self.RIGHT
        else:
            rw = int(math.ceil(self.status.natural_width())) + 2
        text_w = CARD_W - 44 - 16 - 12 - rw
        self.title.set_width(text_w)
        self.sub.set_width(text_w)
        th = self.title.height() + (3 + self.sub.height() if self.sub.text() else 0)
        h = max(60, th + 26)
        self.setFixedHeight(h)
        ty = round((h - th) / 2)
        self.title.move(44, ty)
        self.sub.move(44, ty + self.title.height() + 3)
        self._glyph.move(16, round((h - 16) / 2))
        right = CARD_W - 16
        if self.button is not None:
            self.button.setVisible(self._has_button)
            self.button.move(right - self.button.width(), round((h - self.button.height()) / 2))
        self.status.setVisible(not self._has_button)
        self.bar.setVisible(self._has_bar and not self._has_button)
        if self._has_bar:
            sy = round((h - (15 + 6 + _Bar.H)) / 2)
            self.status.move(right - self.RIGHT, sy)
            self.bar.move(right - self.RIGHT, sy + 15 + 6)
        else:
            self.status.move(right - self.RIGHT, round((h - 15) / 2))

    def paintEvent(self, _e):
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTAINER, self._pal.CARD_FILL, self._pal.RIM)
        p.end()


class _ProblemCard(QWidget):
    """Setup stopped: what happened, what to do, the error, and Try again."""

    def __init__(self, pal: T.Palette, on_retry, parent=None):
        super().__init__(parent)
        self._pal = pal
        self.setFixedWidth(CARD_W)
        self.button = QuietButton("Try again", pal, parent=self)
        self.button.setFixedSize(int(math.ceil(text_width("Try again", T.BODY, T.REGULAR))) + 28,
                                 26)
        self.button.clicked.connect(on_retry)
        tw = CARD_W - 44 - 16 - 12 - self.button.width()
        self.title = _Para("", T.BODY, T.MEDIUM, pal.white(0.90), width=tw, max_lines=1,
                           parent=self)
        self.body = _Para("", T.SECONDARY, T.REGULAR, pal.white(0.50), width=tw,
                          max_lines=3, parent=self)
        self.detail = _Para("", T.CAPTION, T.REGULAR, pal.TEXT_3, width=tw, max_lines=1,
                            parent=self)

    def set_problem(self, title: str, body: str, detail: str) -> None:
        self.title.set_text(title)
        self.body.set_text(body)
        self.detail.set_text(detail)
        y = 13
        self.title.move(44, y)
        y += self.title.height() + 3
        self.body.move(44, y)
        y += self.body.height()
        if detail:
            y += 5
            self.detail.move(44, y)
            y += self.detail.height()
        self.detail.setVisible(bool(detail))
        self.setToolTip(detail)                 # the whole error, when it's elided
        h = max(60, y + 13)
        self.setFixedHeight(h)
        self.button.move(CARD_W - 16 - self.button.width(), round((h - self.button.height()) / 2))

    def paintEvent(self, _e):
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTAINER, self._pal.CARD_FILL, self._pal.RIM)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.RED)                       # the needs-attention dot
        p.drawEllipse(QRectF(21, 13 + 5, 6, 6))
        p.end()


class _KeyCaps(QWidget):
    """The hotkey as key caps, one per key of a combo: [Ctrl] + [Win]. They
    light up lime while früt Flow is listening (lime's "recording" job)."""

    H, PAD, GAP = 34, 14, 9

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._parts: list[str] = []
        self._active = False
        self.setFixedHeight(self.H)

    def _cap_w(self, part: str) -> float:
        return max(40.0, math.ceil(text_width(part, T.TITLE, T.MEDIUM)) + 2 * self.PAD)

    def set_keys(self, parts: list[str]) -> None:
        self._parts = parts
        plus = text_width("+", T.TITLE, T.REGULAR)
        w = sum(self._cap_w(x) for x in parts) + (len(parts) - 1) * (2 * self.GAP + plus)
        self.setFixedWidth(int(math.ceil(w)) + 1)
        self.update()

    def set_active(self, on: bool) -> None:
        if on != self._active:
            self._active = on
            self.update()

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        plus_w = text_width("+", T.TITLE, T.REGULAR)
        x = 0.5
        for i, part in enumerate(self._parts):
            w = self._cap_w(part)
            r = QRectF(x, 0.5, w, self.H - 1)
            if self._active:
                T.fill_round(p, r, T.R_CONTROL, T.ACCENT)
                fg = T.INK
            elif pal.is_dark:
                T.fill_round(p, r, T.R_CONTROL, pal.white(0.10), pal.white(0.12))
                fg = pal.TEXT_1
            else:
                T.fill_round(p, r, T.R_CONTROL, QColor(255, 255, 255), QColor(0, 0, 0, 36))
                fg = pal.TEXT_1
            p.setFont(T.font(T.TITLE, T.MEDIUM))
            p.setPen(fg)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, part)
            x += w
            if i < len(self._parts) - 1:
                p.setFont(T.font(T.TITLE, T.REGULAR))
                p.setPen(pal.TEXT_3)
                p.drawText(QRectF(x + self.GAP, 0, plus_w, self.H), Qt.AlignmentFlag.AlignCenter,
                           "+")
                x += 2 * self.GAP + plus_w
        p.end()


class _LiveStatus(QWidget):
    """What the dictation is doing right now: a dot (lime while listening,
    amber while transcribing, grey waiting) or a check, and a word or two."""

    H = 18

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._kind = "idle"
        self._text = ""
        self.setFixedHeight(self.H)

    def set_state(self, kind: str, text: str) -> None:
        self._kind, self._text = kind, text
        lead = 14 if kind == "done" else 6
        w = lead + 8 + text_width(text, T.BODY, T.MEDIUM if kind == "done" else T.REGULAR)
        self.setFixedWidth(int(math.ceil(w)) + 8)       # +8: room for the glow
        self.setAccessibleName(text)
        self.update()

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.H
        x = 4.0
        if self._kind == "done":
            p.drawPixmap(QPointF(x, (h - 14) / 2),
                         T.glyph("check", 14, pal.ICON_ACTIVE, self.devicePixelRatioF()))
            x += 14 + 8
            weight, color = T.MEDIUM, pal.TEXT_1
        else:
            dot_c, glow = {"listening": (T.ACCENT, 0.9), "transcribing": (T.AMBER, 0.8),
                           "error": (T.RED, 0.0), "wait": (pal.TEXT_4, 0.0)}.get(
                               self._kind, (pal.white(0.40), 0.0))
            dot = QRectF(x, (h - 6) / 2, 6, 6)
            p.setPen(Qt.PenStyle.NoPen)
            if glow and pal.is_dark:
                g = QColor(dot_c)
                for i in range(4, 0, -1):
                    g.setAlphaF(glow * 0.12 * (5 - i) / 4)
                    p.setBrush(g)
                    p.drawEllipse(dot.adjusted(-i, -i, i, i))
            p.setBrush(dot_c)
            p.drawEllipse(dot)
            x += 6 + 8
            weight, color = T.REGULAR, pal.TEXT_2
        p.setFont(T.font(T.BODY, weight))
        p.setPen(color)
        p.drawText(QRectF(x, 0, self.width() - x, h),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)
        p.end()


class _TryField(QWidget):
    """The Mac's "Try typing with your voice" field — a real one here. It has
    the focus on the Try it step, so the first dictation is typed right into
    it; when it went elsewhere, the window puts it here too."""

    MAX_LINES = 4

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self.setFixedWidth(FIELD_W)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        e = self.edit = QPlainTextEdit(self)
        e.setFont(T.font(T.BODY, T.REGULAR))
        e.setFrameShape(QFrame.Shape.NoFrame)
        e.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        e.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        e.setTabChangesFocus(True)
        e.document().setDocumentMargin(0)
        e.setPlaceholderText("Try typing with your voice")
        e.setAccessibleName("Try typing with your voice")
        e.setStyleSheet(
            "QPlainTextEdit { background: transparent; border: none; "
            f"color: {css_color(pal.TEXT_1)}; "
            f"selection-background-color: {css_color(T.ACCENT)}; "
            f"selection-color: {css_color(T.INK)}; }}")
        qp = e.palette()
        qp.setColor(QPalette.ColorRole.PlaceholderText, pal.white(0.50))
        e.setPalette(qp)
        e.viewport().setAutoFillBackground(False)
        e.installEventFilter(self)
        e.textChanged.connect(self._fit)
        self._line_h = T.LINE_H[T.BODY]
        self._fit()

    def text(self) -> str:
        return self.edit.toPlainText()

    def show_text(self, text: str) -> None:
        """Make sure the dictation is in the box (it is already when it was
        typed here)."""
        text = (text or "").strip()
        have = " ".join(self.text().split())
        if not text or " ".join(text.split()) in have:
            return
        if have:
            self.edit.appendPlainText(text)
        else:
            self.edit.setPlainText(text)
        self.edit.moveCursor(QTextCursor.MoveOperation.End)

    def _fit(self) -> None:
        inner = FIELD_W - 32
        n = len(_wrap(self.text(), self.edit.font(), inner - 4)) if self.text() else 1
        n = max(1, min(self.MAX_LINES, n))
        eh = n * self._line_h
        self.edit.setGeometry(16, 15, inner, eh + 2)
        self.setFixedHeight(32 + eh)
        self.edit.ensureCursorVisible()

    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.update()
        return False

    def mousePressEvent(self, e):
        self.edit.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        rim = T.ACCENT if self.edit.hasFocus() else _dyn(self._pal, _FIELD_RIM)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTAINER, _dyn(self._pal, _FIELD_BG), rim)
        p.end()


class _TrayPicture(QWidget):
    """A sketch of the taskbar's right end — ^, the früt Flow microphone, the
    clock — so "in the tray, by the clock" has a picture. Like the Mac's faux
    text field, the one place a fake control earns its place."""

    H = 48

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self.setFixedSize(FIELD_W, self.H)
        loc = QLocale.system()
        self._time = loc.toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        self._date = loc.toString(QDate.currentDate(), QLocale.FormatType.ShortFormat)
        self.setAccessibleName("The früt Flow microphone in the system tray, next to the clock")

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        T.fill_round(p, r, T.R_CONTAINER, _dyn(pal, _FIELD_BG), _dyn(pal, _FIELD_RIM))
        h = r.height()
        # Taskbar buttons on the left, as plain tiles.
        for i in range(3):
            T.fill_round(p, QRectF(14 + i * 30, (h - 22) / 2, 22, 22), 5, pal.HOVER_FILL)
        # The clock: time over date, right-aligned.
        f = T.font(T.CAPTION, T.REGULAR)
        fm = QFontMetricsF(f)
        cw = max(fm.horizontalAdvance(self._time), fm.horizontalAdvance(self._date))
        cx = r.width() - 14 - cw
        p.setFont(f)
        p.setPen(pal.white(0.80))
        p.drawText(QRectF(cx, h / 2 - 15, cw, 14),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._time)
        p.setPen(pal.TEXT_3)
        p.drawText(QRectF(cx, h / 2 + 1, cw, 14),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._date)
        # früt Flow's microphone, picked out.
        mx = cx - 14 - 28
        T.fill_round(p, QRectF(mx, (h - 28) / 2, 28, 28), T.R_CONTROL, pal.SELECTED_FILL,
                     pal.white(0.14))
        p.drawPixmap(QPointF(mx + 6, (h - 16) / 2),
                     T.glyph("microphone", 16, pal.TEXT_1, self.devicePixelRatioF()))
        # ^ — "Show hidden icons".
        ax, ay = mx - 14 - 4, h / 2
        p.setPen(QPen(pal.ICON, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline([QPointF(ax - 4, ay + 2), QPointF(ax, ay - 2), QPointF(ax + 4, ay + 2)])
        p.end()


# ---- helpers ------------------------------------------------------------------------


def _size_label(nbytes: float) -> str:
    return f"{nbytes / 1e9:.1f} GB" if nbytes >= 1e9 else f"{nbytes / 1e6:.0f} MB"


def _progress_label(done: float, total: float) -> str:
    """"42% · 278 of 661 MB" (or "· 0.5 of 1.1 GB" for the big model)."""
    if total <= 0:
        return "Downloading…"
    pct = max(0, min(100, int(100 * done / total + 1e-6)))
    if total >= 1e9:
        return f"{pct}% · {done / 1e9:.1f} of {total / 1e9:.1f} GB"
    return f"{pct}% · {done / 1e6:.0f} of {total / 1e6:.0f} MB"


def _mic_blocked() -> str | None:
    try:
        return winplat.microphone_blocked()
    except Exception:  # noqa: BLE001  not Windows, or the registry is unreadable
        return None


def _mic_switch(what: str) -> str:
    """The exact label of the Settings ▸ Privacy ▸ Microphone switch that's off."""
    win10 = False
    if sys.platform == "win32":
        try:
            win10 = sys.getwindowsversion().build < 22000
        except Exception:  # noqa: BLE001
            pass
    if what == "device":
        return "Microphone access for this device" if win10 else "Microphone access"
    if what == "user":
        return ("Allow apps to access your microphone" if win10
                else "Let apps access your microphone")
    return ("Allow desktop apps to access your microphone" if win10
            else "Let desktop apps access your microphone")


def _autostart_on() -> bool | None:
    try:
        return bool(winplat.autostart_enabled())
    except Exception:  # noqa: BLE001  not Windows
        return None


def _newest_dictation() -> dict | None:
    try:
        hist = flow.load_history()          # newest first
    except Exception:  # noqa: BLE001
        return None
    return hist[0] if hist else None


def _hist_key(entry: dict | None):
    return None if entry is None else (float(entry.get("ts") or 0), entry.get("text", ""))


# ---- the window -----------------------------------------------------------------------


class OnboardingWindow(QWidget):

    def __init__(self, shell):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint
                         | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint
                         | Qt.WindowType.WindowMinimizeButtonHint
                         | Qt.WindowType.WindowCloseButtonHint)
        self._shell = shell
        self.pal = T.current()
        self.setWindowTitle("Welcome — früt Flow")
        self.setWindowIcon(T.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setFixedSize(WIN_W, WIN_H)
        self._step = 0
        self._placed = False
        self._finished = False
        self._failed = shell.error or ""
        self._stage = ""                     # last setup stage the shell reported
        self._stage_msg = ""
        self._mic = None                     # None | "device" | "user" | "desktop"
        self._mic_shown = False
        self._dl = {k: {"ready": False, "active": False, "done": 0.0, "total": 0.0,
                        "error": ""} for k in ("speech", "cleanup")}
        self._asr = self._llm = None
        self._need_llm = False
        # Try it: idle | listening | transcribing | checking | result | missed | problem
        self._live = "idle"
        self._glyph = getattr(shell, "last_glyph", None) or ""
        self._glyph_label = getattr(shell, "last_label", "") or ""
        self._hist_seen = _hist_key(_newest_dictation())
        self._field_before = ""
        self._tried = False

        self._mic_timer = QTimer(self)
        self._mic_timer.setInterval(1500)
        self._mic_timer.timeout.connect(self._check_mic)
        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.setInterval(1500)
        self._settle_timer.timeout.connect(self._settle)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._stack = QStackedWidget()
        self._stack.setFixedSize(WIN_W, BODY_H)
        for build in (self._build_welcome, self._build_setup, self._build_try,
                      self._build_ready):
            self._stack.addWidget(build())
        root.addWidget(self._stack)
        root.addWidget(self._build_bar())

        b = shell.bridge
        b.status.connect(self._on_status)
        b.history_changed.connect(self._on_history)
        b.models_changed.connect(self._on_models_changed)

        self._sync_models()
        self._check_mic()
        self._refresh_hotkey()
        self._render_setup()
        self._render_live()
        self._apply_step()

    # ===================================================================== build

    def _page(self) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addStretch(1)
        return page, lay

    @staticmethod
    def _add(lay: QVBoxLayout, w: QWidget) -> QWidget:
        lay.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        return w

    def _heading(self, lay: QVBoxLayout, headline: str, paragraph: str) -> _Para:
        """A step's DISPLAY headline with its paragraph 10 px under it."""
        pal = self.pal
        self._add(lay, _Para(headline, T.DISPLAY, T.SEMIBOLD, pal.white(0.95), width=WIN_W - 40,
                             align=Qt.AlignmentFlag.AlignHCenter, tracking=-0.22, max_lines=1))
        lay.addSpacing(10)
        para = _Para(paragraph, T.BODY, T.REGULAR, pal.TEXT_2, width=PARA_W,
                     align=Qt.AlignmentFlag.AlignHCenter, gap=PARA_GAP)
        self._add(lay, para)
        return para

    def _build_welcome(self) -> QWidget:
        # icon · 20 · headline + paragraph · 36 · three feature rows
        pal = self.pal
        page, lay = self._page()
        self._add(lay, _AppIcon(80))
        lay.addSpacing(20)
        self._welcome_para = self._heading(lay, "Welcome to früt Flow", "")
        lay.addSpacing(36)
        self._add(lay, _feature_list(pal, [
            _FeatureRow(pal, "shield-check-fill", "On-device and private",
                        "Runs entirely on this PC. No account needed."),
            _FeatureRow(pal, "brain-fill", "Learns your words",
                        "Fixes names automatically from your edits."),
            _FeatureRow(pal, "arrow-counter-clockwise-fill", "Say “never mind” to undo",
                        "Deletes the last dictation you inserted."),
        ]))
        lay.addStretch(1)
        return page

    def _build_setup(self) -> QWidget:
        # headline + paragraph · 24 · the setup cards, 10 apart · 16 · note or problem
        pal = self.pal
        page, lay = self._page()
        self._setup_para = self._heading(lay, "Setting things up", "")
        lay.addSpacing(24)
        self._speech_row = self._add(lay, _SetupRow(pal, "waveform", "Speech model"))
        self._cleanup_gap = QWidget()
        self._cleanup_gap.setFixedHeight(10)
        lay.addWidget(self._cleanup_gap)
        self._cleanup_row = self._add(lay, _SetupRow(pal, "brain-fill", "Cleanup model"))
        lay.addSpacing(10)
        self._mic_row = self._add(lay, _SetupRow(pal, "microphone-fill", "Microphone",
                                                 "Hear what you dictate"))
        self._mic_row.add_button("Open Settings", self._open_mic_settings)
        lay.addSpacing(16)
        self._setup_note = self._add(lay, _Para("", T.CAPTION, T.REGULAR, pal.TEXT_3,
                                                width=CARD_W,
                                                align=Qt.AlignmentFlag.AlignHCenter))
        self._problem = self._add(lay, _ProblemCard(pal, self._try_again))
        self._problem.hide()
        lay.addStretch(1)
        return page

    def _build_try(self) -> QWidget:
        # key caps · 20 · headline + paragraph · 24 · field · 14 · status (· note) · 18 · footnote
        pal = self.pal
        page, lay = self._page()
        self._caps = self._add(lay, _KeyCaps(pal))
        lay.addSpacing(20)
        self._try_para = self._heading(lay, "Give it a try", "")
        lay.addSpacing(24)
        self._field = self._add(lay, _TryField(pal))
        lay.addSpacing(14)
        self._status = self._add(lay, _LiveStatus(pal))
        self._try_note_gap = QWidget()
        self._try_note_gap.setFixedHeight(6)
        lay.addWidget(self._try_note_gap)
        self._try_note = self._add(lay, _Para("", T.CAPTION, T.REGULAR, pal.TEXT_3, width=CARD_W,
                                              align=Qt.AlignmentFlag.AlignHCenter))
        lay.addSpacing(18)
        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(4)
        self._foot_lead = _Para("", T.CAPTION, T.REGULAR, pal.TEXT_3, width=1)
        fl.addWidget(self._foot_lead)
        self._foot_link = _Link("", pal)
        self._foot_link.clicked.connect(lambda: self._foot_action())
        fl.addWidget(self._foot_link)
        self._foot_action = self._change_key
        self._add(lay, foot)
        lay.addStretch(1)
        return page

    def _set_foot(self, lead: str, link: str, action) -> None:
        """The line under Try it: "Prefer another key? Change key…", or the
        way out when the hotkey or setup failed."""
        self._foot_lead.set_width(int(math.ceil(text_width(lead, T.CAPTION, T.REGULAR))) + 2)
        self._foot_lead.set_text(lead)
        self._foot_link.set_text(link)
        self._foot_action = action

    def _build_ready(self) -> QWidget:
        # tray picture · 24 · headline + paragraph · 30 · three feature rows
        pal = self.pal
        page, lay = self._page()
        self._add(lay, _TrayPicture(pal))
        lay.addSpacing(24)
        self._heading(lay, "You're all set",
                      "früt Flow lives in the system tray, by the clock. Click "
                      "its microphone for History and Settings.")
        lay.addSpacing(30)
        self._autostart_row = _FeatureRow(pal, "power", "", "")
        self._add(lay, _feature_list(pal, [
            _FeatureRow(pal, "caret-right", "Don't see the microphone?",
                        "Click ^ by the clock, then drag it onto the taskbar.", rotate=-90),
            _FeatureRow(pal, "gear-six", "Make it yours",
                        "Change the hotkey, cleanup and writing styles in Settings."),
            self._autostart_row,
        ]))
        lay.addStretch(1)
        self._render_autostart()
        return page

    def _build_bar(self) -> QWidget:
        """Back on the left, the step dots in the middle, the ONE lime primary
        right-pinned; a full-width DIVIDER hairline on top."""
        pal = self.pal
        bar = _BarBackground(pal)
        bar.setFixedSize(WIN_W, BAR_H)
        self._back = QuietButton("Back", pal, parent=bar)
        self._back.setFixedSize(int(math.ceil(text_width("Back", T.BODY, T.REGULAR))) + 32, 28)
        self._back.move(SIDE, 18)
        self._back.clicked.connect(lambda: self.go_to(self._step - 1))
        self._dots = _Dots(pal, STEPS, bar)
        self._dots.move((WIN_W - self._dots.width()) // 2, 29)
        self._primary = AccentButton("Continue", pal, parent=bar)
        self._primary.clicked.connect(self._primary_clicked)
        return bar

    # ===================================================================== steps

    def step_count(self) -> int:
        return STEPS

    def go_to(self, i: int) -> None:
        self._step = max(0, min(STEPS - 1, int(i)))
        self._stack.setCurrentIndex(self._step)
        self._apply_step()

    # Settings-style hooks, so Shell.rebuild_windows() reopens on the same step.
    @property
    def current_pane(self) -> int:
        return self._step

    def show_pane(self, pane) -> None:
        if isinstance(pane, int):
            self.go_to(pane)

    def _apply_step(self) -> None:
        i = self._step
        self._back.setVisible(i > 0)
        self._dots.set_current(i)
        if i == 1:
            self._check_mic()
            if self.isVisible():
                self._mic_timer.start()
        else:
            self._mic_timer.stop()
        if i == 2:
            self._refresh_hotkey()
            self._field.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        if i == 3:
            self._render_autostart()
        self._update_primary()

    def _update_primary(self) -> None:
        i = self._step
        if i == 1:
            title, enabled = "Continue", self._can_continue()
        elif i == 2:
            title, enabled = ("Continue" if self._tried else "Skip"), True
        elif i == 3:
            title, enabled = "Done", True
        else:
            title, enabled = "Continue", True
        b = self._primary
        if b.text() != title:
            b.setText(title)
        w = int(math.ceil(text_width(title, T.BODY, T.MEDIUM))) + 36
        b.setFixedSize(w, 28)
        b.move(WIN_W - SIDE - w, 18)
        b.setEnabled(enabled)
        b.update()

    def _primary_clicked(self) -> None:
        if self._step < STEPS - 1:
            if self._step == 1 and not self._can_continue():
                return
            self.go_to(self._step + 1)
        else:
            self._finished = True
            self.close()

    # ===================================================================== setup state

    def _specs(self) -> None:
        cfg = self._shell.cfg
        try:
            self._asr = models.asr_spec(flow._resolve_parakeet_model(cfg))
        except Exception:  # noqa: BLE001
            self._asr = models.asr_spec("")
        self._llm = models.llm_spec(cfg.get("local_repair_model", ""))
        try:
            self._need_llm = bool(flow.needs_local_model(cfg))
        except Exception:  # noqa: BLE001
            self._need_llm = False

    def _sync_models(self) -> None:
        """Re-read what's installed / downloading from the shell."""
        self._specs()
        try:
            state = self._shell.model_state()
        except Exception:  # noqa: BLE001
            state = {}
        for kind, spec in (("speech", self._asr), ("cleanup", self._llm)):
            s = state.get(spec.key) or {}
            r = self._dl[kind]
            r["ready"] = bool(s.get("installed"))
            r["active"] = bool(s.get("downloading")) and not r["ready"]
            r["total"] = float(s.get("total") or spec.size)
            if r["active"]:
                r["done"] = max(r["done"], float(s.get("done") or 0))
            r["error"] = "" if r["ready"] else str(s.get("error") or "")

    def _speech_ready(self) -> bool:
        return self._dl["speech"]["ready"] or self._shell.app is not None

    def _can_continue(self) -> bool:
        return self._speech_ready() and not self._failed

    def _render_setup(self) -> None:
        sp, cl = self._dl["speech"], self._dl["cleanup"]
        asr, llm = self._asr, self._llm
        show_llm = self._need_llm or cl["active"]
        self._setup_para.set_text(
            "früt Flow downloads its models once. After that, everything runs on "
            "this PC, even offline." if show_llm else
            "früt Flow downloads its speech model once. Then everything runs on "
            "this PC, even offline.")

        def row_state(row: _SetupRow, r: dict, spec, waiting: str) -> None:
            sub = f"{spec.label} · {_size_label(spec.size)}"
            if r["ready"]:
                row.set_state("Ready", subtitle=sub)
            elif r["active"] and not self._failed:
                total = r["total"] or spec.size
                row.set_state(_progress_label(r["done"], total), r["done"] / total if total else 0,
                              subtitle=sub)
            elif self._failed:
                total = r["total"] or spec.size
                pct = int(100 * r["done"] / total + 1e-6) if total else 0
                row.set_state(f"Stopped at {pct}%" if pct else "Not started", subtitle=sub)
            elif r["error"]:
                row.set_state("Not downloaded", subtitle=sub)
            else:
                row.set_state(waiting, subtitle=sub)

        row_state(self._speech_row, sp, asr, "Starting…")
        row_state(self._cleanup_row, cl, llm, "Waiting…")
        self._cleanup_row.setVisible(show_llm)
        self._cleanup_gap.setVisible(show_llm)

        if self._failed:
            self._setup_note.hide()
            if sp["ready"]:
                self._problem.set_problem(
                    "früt Flow couldn't start",
                    "Try again, or see Open Log in the tray menu.", self._failed)
            else:
                self._problem.set_problem(
                    "The download stopped",
                    "Check your connection, then try again.", self._failed)
            self._problem.show()
        else:
            self._problem.hide()
            if not self._speech_ready():
                note = ("One-time download. You can close this window; it carries on in "
                        "the background.")
            elif show_llm and cl["active"]:
                note = ("You can continue — the cleanup model finishes downloading in "
                        "the background.")
            elif show_llm and cl["error"] and not cl["ready"]:
                note = ("The cleanup model will download later. Dictation works "
                        "without it.")
            elif self._shell.app is None:
                note = self._stage_msg if self._stage == "loading" and self._stage_msg \
                    else "Loading the speech model…"
            else:
                note = "Done — früt Flow is running."
            self._setup_note.set_text(note)
            self._setup_note.show()
        self._update_primary()

    def _render_mic(self) -> None:
        what = self._mic
        if what is None:
            self._mic_row.set_state("Allowed", subtitle="Hear what you dictate")
        else:
            self._mic_row.set_state(
                subtitle=f"Blocked. In Settings, turn on “{_mic_switch(what)}”.", button=True)

    def _check_mic(self) -> None:
        what = _mic_blocked()
        if what != self._mic or not self._mic_shown:
            self._mic, self._mic_shown = what, True
            self._render_mic()

    def _open_mic_settings(self) -> None:
        opener = getattr(self._shell, "open_mic_privacy", None)
        try:
            if opener is not None:
                opener()
            else:
                winplat.open_uri("ms-settings:privacy-microphone")
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't open the microphone settings: {e}", flush=True)

    def _try_again(self) -> None:
        self._shell.restart()

    # ===================================================================== shell → window

    def on_setup(self, stage: str, done: float, total: float, message: str) -> None:
        if stage in ("speech", "cleanup"):
            r = self._dl[stage]
            r["active"] = True
            r["error"] = ""
            r["done"], r["total"] = float(done), float(total or r["total"])
            if total and done >= total:
                r["ready"], r["active"] = True, False
            if stage == "cleanup":
                self._dl["speech"]["ready"] = True   # the shell fetches speech first
        elif stage == "loading":
            self._dl["speech"]["ready"] = True
            self._dl["speech"]["active"] = False
        elif stage == "done":
            self._sync_models()
        self._stage, self._stage_msg = stage, message
        self._render_setup()
        if self._shell.app is None:
            self._render_live()

    def on_ready(self) -> None:
        self._failed = ""
        self._sync_models()
        self._render_setup()
        self._render_live()

    def on_failed(self, message: str) -> None:
        self._failed = str(message or "Something went wrong.")
        self._sync_models()
        for r in self._dl.values():
            r["active"] = False
        self._render_setup()
        self._render_live()

    def _on_models_changed(self) -> None:
        self._sync_models()
        self._render_setup()

    # ===================================================================== try it

    def _hotkey(self) -> str:
        app = self._shell.app
        return str(getattr(app, "hotkey_name", None) or self._shell.cfg.get("hotkey", ""))

    def _refresh_hotkey(self) -> None:
        name = self._hotkey()
        try:
            words = flow._hotkey_display_name(name)
        except Exception:  # noqa: BLE001
            words = name
        words = words or "your hotkey"
        toggle = self._shell.cfg.get("mode") == "toggle"
        self._caps.set_keys([x for x in words.split(" + ") if x] or [words])
        if toggle:
            self._try_para.set_text(f"Press {words}, say something, then press it again. "
                                    "Your words appear wherever your cursor is.")
            verb = "Press"
        else:
            self._try_para.set_text(f"Hold {words}, say something, then let go. "
                                    "Your words appear wherever your cursor is.")
            verb = "Hold"
        # The Mac says "Hold a key"; name the key when it still fits on two lines.
        welcome = (f"Private, on-device dictation. {verb} {words}, speak, and your words "
                   "appear in whatever app you're using.")
        if len(_wrap(welcome, T.font(T.BODY, T.REGULAR), PARA_W)) > 2:
            welcome = (f"Private, on-device dictation. {verb} a key, speak, and your words "
                       "appear in whatever app you're using.")
        self._welcome_para.set_text(welcome)
        self._words = words

    def _on_status(self, glyph: str, label: str) -> None:
        self._glyph, self._glyph_label = glyph, label
        if glyph == "🔴":
            if self._live not in ("listening", "transcribing"):
                self._field_before = self._field.text()
            self._live = "listening"
            self._settle_timer.stop()
        elif glyph == "⏳":
            self._live = "transcribing"
        elif glyph == "🎙️":
            if self._live in ("listening", "transcribing"):
                self._live = "checking"          # did it land? History tells us
                self._settle_timer.start()
                self._on_history()
            elif self._live not in ("checking", "result", "missed"):
                self._live = "idle"
        elif glyph == "⚠️":
            self._live = "problem"
        self._render_live()

    def _on_history(self) -> None:
        entry = _newest_dictation()
        key = _hist_key(entry)
        if entry is None or key == self._hist_seen:
            return
        if self._hist_seen is not None and key[0] < self._hist_seen[0]:
            return                               # history cleared / rewritten, not a dictation
        self._hist_seen = key
        self._show_result(entry.get("text", ""))

    def _settle(self) -> None:
        """A dictation ended with nothing in History: either the clip had no
        speech, or History is off and it was typed into the box."""
        if self._live != "checking":
            return
        typed = self._field.text()
        if typed != self._field_before and typed.strip():
            self._show_result("")
        else:
            self._live = "missed"
            self._render_live()

    def _show_result(self, text: str) -> None:
        self._settle_timer.stop()
        self._field.show_text(text)
        self._live = "result"
        self._tried = True
        self._render_live()
        self._update_primary()

    def _render_live(self) -> None:
        app = self._shell.app
        note = ""
        active = False
        if self._failed:
            kind, text = "error", "früt Flow couldn't start"
        elif app is None:
            kind = "wait"
            if self._stage == "cleanup" and self._dl["cleanup"]["active"]:
                r = self._dl["cleanup"]
                pct = int(100 * r["done"] / r["total"]) if r["total"] else 0
                text = f"Almost ready — finishing the cleanup model ({pct}%)"
            elif self._speech_ready():
                text = "Almost ready — loading the speech model…"
            else:
                text = "Waiting for the speech model to download…"
        elif self._live == "problem" or self._glyph == "⚠️":
            kind = "error"
            # "● Hotkey unavailable — Restart früt Flow": the way out is the link below.
            text = (self._glyph_label or "").replace("●", "").split(" — ")[0].strip() \
                or "Hotkey unavailable"
        elif self._live == "listening":
            kind, text, active = "listening", "Listening…", True
        elif self._live in ("transcribing", "checking"):
            kind, text = "transcribing", "Transcribing…"
        elif self._live == "result":
            kind, text = "done", "It works!"
            note = "That's früt Flow typing for you. It works the same in any app."
        elif self._live == "missed":
            kind, text = "idle", "Didn't catch that — try again"
            note = ("Hold the keys the whole time you speak, then let go."
                    if self._shell.cfg.get("mode") != "toggle"
                    else "Press the keys, speak, then press them again.")
        else:
            kind, text = "idle", "Waiting…"
        self._status.set_state(kind, text)
        if self._failed or (app is not None and kind == "error"):
            self._set_foot("The details are one step back." if self._failed
                           else "The hotkey didn't start.",
                           "Try again" if self._failed else "Restart früt Flow", self._try_again)
        else:
            self._set_foot("Prefer another key?", "Change key…", self._change_key)
        self._caps.set_active(active)
        self._try_note.set_text(note)
        self._try_note.setVisible(bool(note))
        self._try_note_gap.setVisible(bool(note))

    def _change_key(self) -> None:
        try:
            self._shell.show_settings("Dictation")
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't open Settings: {e}", flush=True)

    def _render_autostart(self) -> None:
        on = _autostart_on()
        if on is False:
            self._autostart_row.set_text(
                "Start it with Windows",
                "Turn it on in Settings ▸ General to have it ready at sign-in.")
        else:
            self._autostart_row.set_text(
                "Starts with Windows",
                "Ready each time you sign in. Change that in Settings ▸ General.")

    # ===================================================================== window

    def show_and_raise(self) -> None:
        if not self._placed:
            self._placed = True
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                g = screen.availableGeometry()
                self.move(g.x() + (g.width() - WIN_W) // 2, g.y() + (g.height() - WIN_H) // 2)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, e):
        super().showEvent(e)
        T.apply_dark_title_bar(self, self.pal.is_dark)
        if self._step == 1:
            self._mic_timer.start()

    def hideEvent(self, e):
        self._mic_timer.stop()
        super().hideEvent(e)

    def changeEvent(self, e):
        # Back from Settings (the microphone switch, a new hotkey): re-check.
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._check_mic()
            self._refresh_hotkey()
        super().changeEvent(e)

    def closeEvent(self, e):
        self._mic_timer.stop()
        self._settle_timer.stop()
        shell = self._shell
        if (self._finished or shell.app is not None) and not shell.cfg.get("onboarding_done"):
            try:
                shell.save_setting("onboarding_done", True)
            except Exception as ex:  # noqa: BLE001
                print(f"[flow] couldn't save onboarding_done: {ex}", flush=True)
        b = shell.bridge
        for sig, slot in ((b.status, self._on_status), (b.history_changed, self._on_history),
                          (b.models_changed, self._on_models_changed)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        shell.forget_window("onboarding")
        super().closeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.pal.WINDOW_BG)
        p.end()


class _BarBackground(QWidget):
    """The bottom bar: no fill of its own, a full-width DIVIDER rule on top."""

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(QRectF(0, 0, self.width(), 1), self._pal.DIVIDER)
        p.end()

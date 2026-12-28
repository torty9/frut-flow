"""Settings: the macOS Settings window, one to one, for Windows.

600×472 (the Mac's 600×500 less its 28 pt transparent title strip — the native
Windows title bar sits above the client area instead), not resizable, themed.
A 184 px sidebar lists the seven panes in the Mac's order — General, Dictation,
Model, Apps, Corrections, Privacy, Help — over the "Runs entirely on this PC"
trust mark; the content column has a fixed pane title and the pane scrolling
under it. Every control saves the moment it changes (shell.save_setting, the
Mac's _save): there is no Apply button.

Geometry, copy and behaviour follow the Mac controller (flow.py's
_settings_controller_class): cards of rows with a title, a caption only where
it says something the title doesn't, and a control right-aligned and centred;
Apps and Corrections are rebuilt from live state on every visit; the Teach a
word card sits ABOVE the corrections list so it never scrolls away.

Where Windows differs, the window does too:
  * "Launch at login" is a real switch, "Start with Windows" (the Run key) —
    the Mac row is read-only because it mirrors the installer's LaunchAgent.
  * The hotkey is captured by the app's keyboard hook (it sees Left/Right
    modifiers apart and two-modifier chords like Ctrl + Win); the hook calls
    back on its own thread, so the result is marshalled through a Qt signal.
  * Model has no engine choice (faster-whisper isn't shipped), lets you pick
    the cleanup model, lists every model with its download state, and offers
    "Restart now" when a change needs one.
  * Privacy keeps one permission row, Microphone: Windows asks for nothing
    else. Help is reworded for Windows and gains a Troubleshooting card.
"""

from __future__ import annotations

import math
import sys

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QScrollArea, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

import flow

from .. import hotkeys, models, winplat
from . import dialogs
from . import theme as T
from .widgets import (AccentButton, PopupButton, QuietButton, Segmented, Switch, css_color,
                      text_width)

WIN_W, WIN_H = 600, 472
SIDEBAR_W = 184
PANE_W = WIN_W - SIDEBAR_W
PAD = 20
CONTENT_W = PANE_W - 2 * PAD
TOP = 16                    # the first sidebar row / pane title (Mac: 44 under the lights)
HEADER_H = 38               # the fixed pane title; panes scroll beneath it
PANE_TOP, PANE_BOTTOM = 13, 16
ROW_PAD_X, ROW_PAD_Y = 14, 11
SECTION_GAP = 20
CONTROL_H = 22
SIDE_ROW, SIDE_GAP, SIDE_INSET = 28, 1, 10

TABS = ("General", "Dictation", "Model", "Apps", "Corrections", "Privacy", "Help")
TAB_GLYPHS = {
    "General": "gear-six", "Dictation": "microphone", "Model": "brain-fill",
    "Apps": "squares-four", "Corrections": "graduation-cap", "Privacy": "lock-simple",
    "Help": "file-text",
}
STYLE_ORDER = ("verbatim", "polish", "email", "message", "notes")
PK_V2 = "mlx-community/parakeet-tdt-0.6b-v2"
PK_V3 = "mlx-community/parakeet-tdt-0.6b-v3"
MIC_URI = "ms-settings:privacy-microphone"
LOG_DISPLAY = "%USERPROFILE%\\.flowdictate\\flow.log"

_MIC_BLOCKED = {
    "device": "Turned off for this PC",
    "user": "Turned off for your account",
    "desktop": "Turned off for desktop apps",
}


# ---- text measuring ---------------------------------------------------------------

def _wrap_height(text: str, size: int, width: float, weight=T.REGULAR) -> int:
    """Height of `text` word-wrapped into `width`, plus the Mac's 3 px of slack
    (its _wrap_height), so a paragraph never loses its last line."""
    fm = QFontMetricsF(T.font(size, weight))
    flags = Qt.AlignmentFlag.AlignLeft.value | Qt.TextFlag.TextWordWrap.value
    r = fm.boundingRect(QRectF(0, 0, width, 1e6), flags, text)
    return max(T.LINE_H[size], math.ceil(r.height())) + 3


def _caption_height(text: str, width: float) -> int:
    """A row caption: one line is exactly a caption line; more get the slack."""
    fm = QFontMetricsF(T.font(T.CAPTION))
    one = fm.horizontalAdvance(text) <= width
    return T.LINE_H[T.CAPTION] if one else _wrap_height(text, T.CAPTION, width)


def _speech_model(cfg: dict) -> str:
    """The checkpoint the engine will load: flow._resolve_parakeet_model's rule
    (anything but English needs v3) without its log line — Settings asks twice
    a second while a model downloads."""
    model = str(cfg.get("parakeet_model", PK_V2))
    lang = str(cfg.get("language", "en") or "en").strip().lower()
    return PK_V3 if lang not in ("", "en") and model.endswith("-v2") else model


def _cleanup_choice(cfg: dict) -> str:
    """The Cleanup segment's value: cleanup "local" shows as Light or Full by
    local_repair_strength (default Full), like the Mac's Settings."""
    cur = str(cfg.get("cleanup", "basic"))
    if cur == "local":
        return "light" if cfg.get("local_repair_strength", "full") == "light" else "full"
    return cur


def _fmt_size(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{round(n / 1e6)} MB"


def _fmt_maxrec(v: int) -> str:
    """The max-recording label: 45 → 45s, 120 → 2m, 90 → 1m30s (the Mac's)."""
    return f"{v}s" if v < 60 else (f"{v // 60}m" if v % 60 == 0 else f"{v // 60}m{v % 60:02d}s")


# ---- building blocks --------------------------------------------------------------

class _Label(QWidget):
    """A painted label: one line, elided like the Mac's truncating labels (the
    full text becomes the tooltip), or a word-wrapped paragraph. Painting it
    keeps the text exactly where the row measured it."""

    def __init__(self, text: str, size: int = T.BODY, weight=T.REGULAR,
                 color: QColor | None = None, *, wrap: bool = False,
                 elide=Qt.TextElideMode.ElideMiddle, align=Qt.AlignmentFlag.AlignLeft,
                 font: QFont | None = None, parent=None):
        super().__init__(parent)
        self._font = font or T.font(size, weight)
        self._color = QColor(color or T.current().TEXT_1)
        self._wrap = wrap
        self._elide = elide
        self._align = align
        self._tip = ""
        self._text = ""
        self.set_text(text)

    def set_text(self, text: str) -> None:
        self._text = str(text)
        self.setAccessibleName(self._text)
        self._sync_tip()
        self.update()

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    def set_tip(self, tip: str) -> None:
        self._tip = tip
        self._sync_tip()

    def _shown(self) -> str:
        if self._wrap:
            return self._text
        return QFontMetricsF(self._font).elidedText(self._text, self._elide, self.width())

    def _sync_tip(self) -> None:
        elided = not self._wrap and self._shown() != self._text
        self.setToolTip(self._tip or (self._text if elided else ""))

    def resizeEvent(self, e):
        self._sync_tip()
        super().resizeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setFont(self._font)
        p.setPen(self._color)
        r = QRectF(self.rect())
        if self._wrap:
            flags = (self._align.value | Qt.AlignmentFlag.AlignTop.value
                     | Qt.TextFlag.TextWordWrap.value)
            p.drawText(r, flags, self._text)
        else:
            p.drawText(r, self._align | Qt.AlignmentFlag.AlignVCenter, self._shown())
        p.end()


def _place_line(label: QWidget, x: float, top: float, width: float, line: int) -> None:
    """Put a one-line label on a Mac line box (top, `line` tall). The widget is
    2 px taller each side so a taller Windows font never clips a descender;
    the text stays centred on the same line."""
    label.setGeometry(int(round(x)), int(round(top)) - 2, int(width), line + 4)


def _value_label(text: str, pal: T.Palette, width: int | None = None) -> _Label:
    """A right-aligned secondary-size value beside a control (the Mac's _value_label)."""
    lbl = _Label(text, T.SECONDARY, T.REGULAR, pal.TEXT_2, align=Qt.AlignmentFlag.AlignRight)
    w = width if width is not None else math.ceil(text_width(text, T.SECONDARY, T.REGULAR)) + 2
    lbl.setFixedSize(w, T.LINE_H[T.SECONDARY] + 4)
    return lbl


def _group(*widgets: QWidget, gap: int = 8) -> QWidget:
    """Sized widgets side by side, centred on one line, as one control."""
    box = QWidget()
    w = sum(wd.width() for wd in widgets) + gap * (len(widgets) - 1)
    h = max(wd.height() for wd in widgets)
    box.setFixedSize(w, h)
    x = 0
    for wd in widgets:
        wd.setParent(box)
        wd.move(x, (h - wd.height()) // 2)
        x += wd.width() + gap
    return box


class _Popup(PopupButton):
    """PopupButton at the Settings control size."""

    def __init__(self, options, value, palette, width: int):
        super().__init__(options, value, palette)
        self.setFixedSize(width, CONTROL_H)


class _Slider(QSlider):
    """NSSlider's look: a 4 px track, a round white knob, no tick marks (58
    ten-second stops would fuse into a solid bar). The wheel scrolls the pane."""

    def __init__(self, pal: T.Palette, lo: int, hi: int, value: int):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(lo, hi)
        self.setValue(value)
        self.setPageStep(6)
        self.setFixedSize(124, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        track = pal.white(0.10) if pal.is_dark else QColor.fromRgbF(0, 0, 0, 0.10)
        done = pal.white(0.18) if pal.is_dark else QColor.fromRgbF(0, 0, 0, 0.16)
        rim = "rgba(0,0,0,0.10)" if pal.is_dark else "rgba(0,0,0,0.16)"
        self.setStyleSheet(f"""
            QSlider {{ background: transparent; }}
            QSlider::groove:horizontal {{ height: 4px; margin: 0 2px; border-radius: 2px;
                                          background: {css_color(track)}; }}
            QSlider::sub-page:horizontal {{ margin: 0 2px; border-radius: 2px;
                                            background: {css_color(done)}; }}
            QSlider::add-page:horizontal {{ margin: 0 2px; border-radius: 2px;
                                            background: {css_color(track)}; }}
            QSlider::handle:horizontal {{ width: 18px; height: 18px; margin: -8px 0;
                                          border-radius: 10px; background: #ffffff;
                                          border: 1px solid {rim}; }}
        """)

    def wheelEvent(self, e):
        e.ignore()


class _Card(QWidget):
    """G.card: CARD_FILL, 1 px RIM, radius 10, rows stacked top-down. The
    hairline between two rows is drawn over the lower row's top edge, inset 14
    on the left, so each row is exactly as tall as its content (as on the Mac)."""

    def __init__(self, pal: T.Palette):
        super().__init__()
        self._pal = pal
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self.setFixedWidth(CONTENT_W)
        self._rows: list[QWidget] = []

    def add(self, row: QWidget) -> QWidget:
        self._lay.addWidget(row)
        self._rows.append(row)
        return row

    def replace(self, old: QWidget, new: QWidget) -> None:
        i = self._rows.index(old)
        self._lay.insertWidget(self._lay.indexOf(old), new)
        self._lay.removeWidget(old)
        old.hide()
        old.deleteLater()
        self._rows[i] = new
        self.update()

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        r = QRectF(self.rect())
        T.fill_round(p, r, T.R_CONTAINER, pal.CARD_FILL)
        for row in self._rows[1:]:
            p.fillRect(QRectF(ROW_PAD_X, row.y(), r.width() - ROW_PAD_X, 1), pal.SEPARATOR)
        T.fill_round(p, r, T.R_CONTAINER, None, pal.RIM)
        p.end()


class _Row(QWidget):
    """One setting (the Mac's _row): a title, an optional caption, an optional
    15 px glyph, and a control right-aligned 14 px in and centred. As tall as
    its content plus `pad_y` above and below; a caption wraps unless `wrap` is
    off, when it is elided per `elide` instead."""

    def __init__(self, pal: T.Palette, title: str, subtitle: str = "",
                 control: QWidget | None = None, *, glyph: str | None = None,
                 wrap: bool = True, pad_y: int = ROW_PAD_Y,
                 elide=Qt.TextElideMode.ElideMiddle):
        super().__init__()
        self._pal = pal
        self._glyph = glyph
        cw, ch = (control.width(), control.height()) if control is not None else (0, 0)
        text_x = ROW_PAD_X + (25 if glyph else 0)
        # The Mac's label frames overhang the text column by a 2 px bearing; Qt
        # sets text a hair wider, so the text gets that bearing before it wraps.
        text_w = CONTENT_W - text_x - ROW_PAD_X - ((cw + 12) if control is not None else 0) + 2
        line = T.LINE_H[T.BODY]
        sub_h = 0
        if subtitle:
            sub_h = _caption_height(subtitle, text_w) if wrap else T.LINE_H[T.CAPTION]
        text_h = line + ((2 + sub_h) if subtitle else 0)
        content_h = max(text_h, ch)
        self.setFixedSize(CONTENT_W, int(round(2 * pad_y + content_h)))
        mid = pad_y + content_h / 2
        top = mid - text_h / 2
        self._glyph_y = mid - 7.5

        self.title = _Label(title, T.BODY, T.REGULAR, pal.TEXT_1, parent=self)
        _place_line(self.title, text_x, top, text_w, line)
        self.subtitle = None
        if subtitle:
            self.subtitle = _Label(subtitle, T.CAPTION, T.REGULAR, pal.TEXT_2, wrap=wrap,
                                   elide=elide, parent=self)
            if wrap:
                self.subtitle.setGeometry(text_x, int(round(top + line + 2)), text_w, sub_h + 2)
            else:
                _place_line(self.subtitle, text_x, top + line + 2, text_w, sub_h)
        if control is not None:
            control.setParent(self)
            control.move(CONTENT_W - ROW_PAD_X - cw, int(round(mid - ch / 2)))
            control.setAccessibleName(title)

    def paintEvent(self, _e):
        if self._glyph:
            p = QPainter(self)
            pm = T.glyph(self._glyph, 15, self._pal.ICON, self.devicePixelRatioF())
            p.drawPixmap(QPointF(ROW_PAD_X, self._glyph_y), pm)
            p.end()


class _HelpCard(QWidget):
    """A Help card (the Mac's _help_card): each entry a medium title and a
    wrapping description 4 px under it, 16 px between entries with a hairline
    centred in the gap, 11 px padding top and bottom."""

    GAP, TITLE_GAP = 16, 4

    def __init__(self, pal: T.Palette, entries):
        super().__init__()
        self._pal = pal
        self._lines: list[float] = []
        w = CONTENT_W - 2 * ROW_PAD_X
        line = T.LINE_H[T.BODY]
        y = ROW_PAD_Y
        for i, (title, body) in enumerate(entries):
            if i:
                self._lines.append(y - self.GAP / 2)
            t = _Label(title, T.BODY, T.MEDIUM, pal.TEXT_1, parent=self)
            _place_line(t, ROW_PAD_X, y, w, line)
            bh = _wrap_height(body, T.SECONDARY, w)
            b = _Label(body, T.SECONDARY, T.REGULAR, pal.TEXT_2, wrap=True, parent=self)
            b.setGeometry(ROW_PAD_X, y + line + self.TITLE_GAP, w, bh)
            y += line + self.TITLE_GAP + bh + (self.GAP if i < len(entries) - 1 else 0)
        self.setFixedSize(CONTENT_W, y + ROW_PAD_Y)

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        r = QRectF(self.rect())
        T.fill_round(p, r, T.R_CONTAINER, pal.CARD_FILL)
        for y in self._lines:
            p.fillRect(QRectF(ROW_PAD_X, y, r.width() - ROW_PAD_X, 1), pal.SEPARATOR)
        T.fill_round(p, r, T.R_CONTAINER, None, pal.RIM)
        p.end()


class _Pane(QWidget):
    """A pane's document, laid out top-down with the Mac's spacing: cards and
    notes 376 px wide at the 20 px left padding. The right padding is left to
    the scroll bar, which then never narrows the cards."""

    def __init__(self, pal: T.Palette):
        super().__init__()
        self.pal = pal
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(PAD, PANE_TOP, 0, PANE_BOTTOM)
        self._lay.setSpacing(0)

    def add(self, w: QWidget, after: int = 0) -> QWidget:
        self._lay.addWidget(w, 0, Qt.AlignmentFlag.AlignLeft)
        if after:
            self._lay.addSpacing(after)
        return w

    def gap(self, n: int) -> None:
        self._lay.addSpacing(n)

    def card(self) -> _Card:
        return self.add(_Card(self.pal))

    def section(self, text: str) -> None:
        """A section header: the text in capitals, caption/medium, tracked
        0.05 em, white 0.40; 8 px above the group it heads."""
        f = T.font(T.CAPTION, T.MEDIUM)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.55)
        lbl = _Label(text.upper(), color=self.pal.white(0.40), font=f)
        lbl.setFixedSize(CONTENT_W, T.LINE_H[T.CAPTION])
        self.add(lbl, 7)

    def note(self, text: str, size: int = T.SECONDARY, color: QColor | None = None,
             after: int = 0) -> _Label:
        """A wrapping paragraph outside the cards (pane intros, footnotes)."""
        lbl = _Label(text, size, T.REGULAR, color or self.pal.TEXT_2, wrap=True)
        lbl.setFixedSize(CONTENT_W, _wrap_height(text, size, CONTENT_W))
        return self.add(lbl, after)

    def done(self) -> "_Pane":
        self._lay.addStretch(1)
        return self


class _SideRow(QWidget):
    """A sidebar row: a neutral fill when selected (a sidebar keeps the accent
    for rows that are themselves an accent affordance). Selects on press, like
    a source list."""

    def __init__(self, pal: T.Palette, name: str, on_pick, parent=None):
        super().__init__(parent)
        self._pal = pal
        self.name = name
        self._on_pick = on_pick
        self._selected = False
        self.setFixedSize(SIDEBAR_W - 2 * SIDE_INSET, SIDE_ROW)
        self.setAccessibleName(name)

    def set_selected(self, on: bool) -> None:
        self._selected = on
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._on_pick(self.name)

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        r = QRectF(self.rect())
        if self._selected:
            T.fill_round(p, r, T.R_CONTROL, pal.SELECTED_FILL)
        tint = pal.white(0.85) if self._selected else pal.ICON
        p.drawPixmap(QPointF(8, (SIDE_ROW - 15) / 2),
                     T.glyph(TAB_GLYPHS[self.name], 15, tint, self.devicePixelRatioF()))
        p.setFont(T.font(T.BODY, T.REGULAR))
        p.setPen(pal.TEXT_1 if self._selected else pal.white(0.80))
        p.drawText(QRectF(32, 0, r.width() - 40, r.height()),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.name)
        p.end()


class _Sidebar(QWidget):
    """SIDEBAR_FILL with a hairline right edge; the rows; and the footer — the
    on-device claim is true of the whole app, so it lives in the chrome, said
    once, quietly, with the one small accent glyph that marks it."""

    def __init__(self, pal: T.Palette, on_pick, parent=None):
        super().__init__(parent)
        self._pal = pal
        self.setFixedSize(SIDEBAR_W, WIN_H)
        self.rows = []
        for i, name in enumerate(TABS):
            row = _SideRow(pal, name, on_pick, self)
            row.move(SIDE_INSET, TOP + i * (SIDE_ROW + SIDE_GAP))
            self.rows.append(row)

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        p.fillRect(self.rect(), pal.SIDEBAR_FILL)
        p.fillRect(QRectF(SIDEBAR_W - 1, 0, 1, WIN_H), pal.SEPARATOR)
        p.fillRect(QRectF(SIDE_INSET, WIN_H - 43, SIDEBAR_W - 2 * SIDE_INSET, 1), pal.SEPARATOR)
        p.drawPixmap(QPointF(SIDE_INSET + 8, WIN_H - 34),
                     T.glyph("shield-check-fill", 14, pal.ACCENT_TXT, self.devicePixelRatioF()))
        p.setFont(T.font(T.CAPTION, T.REGULAR))
        p.setPen(pal.TEXT_3)
        p.drawText(QRectF(42, WIN_H - 36, SIDEBAR_W - 44, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "Runs entirely on this PC")
        p.end()


class _StateBox(QWidget):
    """Where a model row shows its download state: a plain value when there is
    nothing to do (Installed, Downloading 42%), a quiet button when there is."""

    def __init__(self, pal: T.Palette, on_click):
        super().__init__()
        self.button = QuietButton("Download", pal)
        self.button.setParent(self)
        self.button.clicked.connect(on_click)
        bw = int(text_width("Download", T.BODY, T.REGULAR)) + 20
        w = max(bw, math.ceil(text_width("Downloading 100%", T.SECONDARY, T.REGULAR)) + 2)
        self.setFixedSize(w, CONTROL_H)
        self.button.setFixedSize(bw, CONTROL_H)
        self.button.move(w - bw, 0)
        self.label = _value_label("", pal, width=w)
        self.label.setParent(self)
        self.label.move(0, (CONTROL_H - self.label.height()) // 2)

    def show_value(self, text: str) -> None:
        self.label.set_text(text)
        self.label.show()
        self.button.hide()

    def show_button(self, title: str) -> None:
        self.button.setText(title)
        self.button.show()
        self.label.hide()


class _RestartNote(QWidget):
    """The Model pane's footnote. At rest it says which changes wait for a
    restart; once one is pending it says so in primary text, with Restart now
    beside it (the Mac points at the menu bar's Restart instead)."""

    IDLE = "Language and language-model changes apply after Restart."
    FLAGGED = "Restart früt Flow to apply this change."

    def __init__(self, pal: T.Palette, on_restart):
        super().__init__()
        self._pal = pal
        self.label = _Label(self.IDLE, T.CAPTION, T.REGULAR, pal.TEXT_3, wrap=True, parent=self)
        self.button = AccentButton("Restart now", pal)
        self.button.setParent(self)
        self.button.setFixedSize(self.button.sizeHint().width(), CONTROL_H)
        self.button.clicked.connect(on_restart)
        self.setFixedWidth(CONTENT_W)
        self.set_flagged(False)

    def set_flagged(self, on: bool) -> None:
        text = self.FLAGGED if on else self.IDLE
        self.label.set_text(text)
        self.label.set_color(self._pal.TEXT_1 if on else self._pal.TEXT_3)
        bw = self.button.width()
        tw = CONTENT_W - (bw + 12 if on else 0)
        th = _wrap_height(text, T.CAPTION, tw)
        h = max(th, CONTROL_H) if on else th
        self.setFixedHeight(h)
        # Beside the button, centre the text line (not its slack) on it.
        top = (h - T.LINE_H[T.CAPTION]) // 2 if on else 0
        self.label.setGeometry(0, top, tw, th)
        self.button.move(CONTENT_W - bw, (h - CONTROL_H) // 2)
        self.button.setVisible(on)


# ---- Help --------------------------------------------------------------------------

HELP_INTRO = ("What each setting does. Your voice and your text stay on this PC, and "
              "there's no account. früt Flow goes online only to download its speech and "
              "cleanup models, and to look for new versions of itself.")

HELP_GROUPS = (
    ("General", (
        ("Start with Windows",
         "Starts früt Flow automatically when you sign in to Windows, so the hotkey "
         "just works — you never have to open the app yourself. Task Manager's "
         "Startup apps list shows it too, and can switch it off."),
        ("Play sounds",
         "Plays a soft chime when a recording starts and another when it stops, so "
         "you get an audio cue without having to watch the screen. Turn it off for "
         "silent dictation."),
        ("Show recording HUD",
         "Shows a small floating pill with a live waveform while you talk, so you can "
         "see it's listening. The pill never takes keyboard focus, so it won't "
         "interrupt whatever you're typing into."),
        ("Look for new versions",
         "Once a day früt Flow asks GitHub for the number of the newest version and "
         "tells you when there is a newer one. It sends nothing about you. A click on "
         "the message, or on “Download früt Flow…” at the tray icon, opens the download "
         "page: get the new version there and run it. Your settings, history and "
         "learned words stay."),
        ("Theme",
         "Switches früt Flow's own windows between light and dark. “System” follows "
         "the light or dark app mode chosen in Windows."),
    )),
    ("Dictation", (
        ("Push-to-talk key",
         "The key you press to dictate. It works in any app, anywhere. Ctrl + Win is "
         "the default: both keys are on every keyboard, and together they do nothing "
         "else in Windows. Click Change, then press one key — or two modifier keys "
         "together — to pick another."),
        ("Activation",
         "“Hold” records only while the key is held down — let go and the text is "
         "inserted. “Toggle” starts on one press and stops on the next, so you don't "
         "have to keep holding for a long dictation."),
        ("Insert method",
         "“Paste” drops the whole transcript in at once — fast, and what you'll "
         "usually want. “Type” simulates keystrokes one character at a time; it's "
         "slower but works in the few apps that block pasting. “Copy” only puts the "
         "text on the clipboard — you press Ctrl+V yourself. Windows won't let an app "
         "type into one running as administrator; there the text is left on the "
         "clipboard instead."),
        ("Max recording length",
         "A safety cap. If a recording ever runs this long without stopping, früt "
         "Flow ends it automatically so a stuck key can't record forever. It doesn't "
         "shorten normal dictations."),
    )),
    ("Model", (
        ("Speech engine",
         "NVIDIA's Parakeet turns speech into text on this PC's processor — fast and "
         "private. Your voice never leaves the device, and there's no account or "
         "API key."),
        ("Spoken language",
         "The language you dictate in. “Auto” lets the engine detect it per "
         "dictation — great if you mix languages. “English”/“Español” lock it in, "
         "which is a bit more accurate if you only ever use one. Anything except "
         "English needs the Multilingual model, so picking Auto or Español switches "
         "it for you. Takes effect after Restart."),
        ("Language model",
         "Which Parakeet model to load. “English” is tuned for English only; "
         "“Multilingual” understands about 25 languages, Spanish included, and "
         "detects which one you're speaking. This one takes effect after you Restart "
         "the app."),
        ("Cleanup",
         "How much früt Flow tidies the raw transcript before inserting it. “None” "
         "keeps the engine's words as-is (your taught corrections still apply). "
         "“Basic” also fixes fillers, spacing, and capitalization, and converts "
         "spoken punctuation — “quote … end quote” becomes real quotation marks, "
         "“new paragraph” a blank line, “question mark” a ?, and in Spanish “abrir "
         "comillas”, “punto y aparte”, “signo de interrogación” and friends. "
         "“Light” and “Full” add a model that runs on this PC — no cloud, no API "
         "key, still private. “Light” fixes grammar, punctuation and sound-alike "
         "words (their/there, “should of” → “should have”) and never changes, "
         "adds or drops any other word you said. “Full” also fixes a word that was "
         "misheard, when the sentence makes clear which one you said."),
        ("Cleanup model",
         "The on-device model behind Light and Full cleanup and the writing styles. "
         "Qwen2.5 1.5B is the default. The lighter Llama 3.2 1B is a smaller "
         "download and quicker on older PCs; the sharper Qwen2.5 3B is about twice "
         "the download and slower. A change applies from the next dictation."),
        ("Normalize audio",
         "Boosts quiet or whispered speech before transcription so soft talking is "
         "still picked up clearly. Leave it on unless your microphone already runs "
         "hot."),
        ("Models on this PC",
         "Each model is a one-time download from Hugging Face, checked against a "
         "fingerprint before it is used, and kept on this PC. Download one ahead of "
         "time to switch to it without waiting."),
    )),
    ("Apps", (
        ("Writing style",
         "How your dictation is written down. “Verbatim” types your words as spoken. "
         "“Polish” also drops false starts and repeated words (“I'll, I'll send it” "
         "becomes “I'll send it”) and fixes grammar slips. “Email” adds an email's "
         "layout — greeting, short paragraphs, sign-off — using only what you "
         "actually said. “Message” is Polish for chat, with no closing period. "
         "“Notes” condenses what you say into “- ” bullets. All of it runs on this "
         "PC with the same on-device model as Light and Full cleanup — no cloud, no API "
         "key."),
        ("If a rewrite goes wrong",
         "Every rewrite is checked before it is typed. If the model answered your "
         "question instead of writing it down, added or dropped a name or a number, "
         "or lost too many of your words, früt Flow types your exact words instead. "
         "When a style did change the text, History keeps the words as you spoke "
         "them."),
        ("App profiles",
         "Pick a writing style per app, and früt Flow switches by itself when you "
         "dictate there — Email in Outlook, Message in Slack, Notes in OneNote. Open "
         "the app, then choose it under “Add a running app”. Apps without a profile "
         "use the writing style at the top of the pane."),
    )),
    ("Privacy", (
        ("Microphone",
         "The one permission früt Flow needs on Windows — the hotkey and pasting need "
         "none. If Windows' privacy settings block the microphone, recordings come "
         "out silent; Open Settings in the Privacy pane goes straight to the switch, "
         "“Let desktop apps access your microphone”."),
        ("Learn from my edits",
         "When on, if you correct a word right after früt Flow pastes it (a name it "
         "misheard, say), it remembers the fix and applies it next time. Everything "
         "it learns is stored on this PC only."),
        ("Use names on screen",
         "When on, früt Flow glances at the text field you're typing in and the "
         "window's title, and spells names the way they already appear there — "
         "“Versal” becomes “Vercel” when Vercel is in the email you're answering. It "
         "only replaces words that aren't real words, and keeps nothing: the text is "
         "read for that one dictation and never stored or logged."),
        ("Dictation history",
         f"Keeps your last {flow.HISTORY_CAP} dictations on this PC so you can find "
         "and copy one again in the History window. Turn it off and new dictations "
         "aren't saved; “Clear history” removes the ones already there. The "
         "time-saved count is kept either way."),
    )),
)


# ---- the window ----------------------------------------------------------------------

class SettingsWindow(QWidget):

    # The keyboard hook reports a captured hotkey on its own thread.
    _captured = Signal(object, object)
    # The Mac reopens Settings on the pane you left; a closed window here is
    # gone, so the class remembers it.
    _last_pane = "General"

    def __init__(self, shell):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint
                         | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint
                         | Qt.WindowType.WindowMinimizeButtonHint
                         | Qt.WindowType.WindowCloseButtonHint)
        self._shell = shell
        self._pal = pal = T.current()
        self.setWindowTitle("Settings — früt Flow")
        self.setWindowIcon(T.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setFixedSize(WIN_W, WIN_H)
        self.current_pane = "General"
        self._placed = False
        self._syncing = False          # programmatic switch changes aren't the user's
        self._capturing = False
        self._speech_changed = False   # a speech change made before the engine was up
        self._addable: list[tuple[str, str]] = []
        self._model_rows: dict[str, tuple[_Row, _StateBox]] = {}
        self._mic_state = None
        self._mic_row = None
        self._mic_card = None
        self._add_menu = None
        self._captured.connect(self._on_captured)

        self._sidebar = _Sidebar(pal, self.show_pane, self)
        self._title = _Label("", T.TITLE, T.SEMIBOLD, pal.TEXT_1, parent=self)
        _place_line(self._title, SIDEBAR_W + PAD, TOP - 2, CONTENT_W, T.LINE_H[T.TITLE])
        self._stack = QStackedWidget(self)
        self._stack.setGeometry(SIDEBAR_W, HEADER_H, PANE_W, WIN_H - HEADER_H)

        self._dl_timer = QTimer(self)
        self._dl_timer.setInterval(500)
        self._dl_timer.timeout.connect(self._refresh_models)
        self._mic_timer = QTimer(self)
        self._mic_timer.setInterval(1000)
        self._mic_timer.timeout.connect(self._refresh_mic)

        self._builders = {
            "General": self._pane_general, "Dictation": self._pane_dictation,
            "Model": self._pane_model, "Apps": self._pane_apps,
            "Corrections": self._pane_corrections, "Privacy": self._pane_privacy,
            "Help": self._pane_help,
        }
        self._areas: dict[str, QScrollArea] = {}
        for name in TABS:
            area = self._scroll_area()
            self._areas[name] = area
            self._stack.addWidget(area)
            if name not in ("Apps", "Corrections"):   # rebuilt on every visit instead
                self._install(area, self._builders[name]())

        b = shell.bridge
        b.models_changed.connect(self._refresh_models)
        b.history_changed.connect(self._on_history_changed)
        b.ready.connect(self._on_app_ready)
        self._refresh_models()
        self.show_pane(SettingsWindow._last_pane)

    # ---- the Shell contract --------------------------------------------------------

    def pane_names(self) -> list[str]:
        return list(TABS)

    def show_pane(self, name: str) -> None:
        """Select a pane (re-selecting the current one is deliberate: Apps and
        Corrections rebuild from live state on every visit) and scroll to its top."""
        if name not in TABS:
            return
        if name in ("Apps", "Corrections"):
            self._rebuild(name)
        self.current_pane = SettingsWindow._last_pane = name
        self._title.set_text(name)
        for row in self._sidebar.rows:
            row.set_selected(row.name == name)
        area = self._areas[name]
        self._stack.setCurrentWidget(area)
        area.verticalScrollBar().setValue(0)

    def show_and_raise(self) -> None:
        if self.current_pane == "Corrections":
            self._rebuild("Corrections")
        if not self._placed:
            self._placed = True
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            geo = screen.availableGeometry()
            self.move(geo.center().x() - WIN_W // 2, geo.center().y() - WIN_H // 2)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    # ---- window events ------------------------------------------------------------

    def showEvent(self, e):
        super().showEvent(e)
        T.apply_dark_title_bar(self, self._pal.is_dark)
        self._sync_switch(self._autostart, self._autostart_on())
        self._refresh_mic()
        self._mic_timer.start()

    def hideEvent(self, e):
        self._mic_timer.stop()
        super().hideEvent(e)

    def changeEvent(self, e):
        if e.type() == QEvent.Type.ActivationChange:
            if not self.isActiveWindow():
                # The hook swallows every key while it listens; the Mac's capture
                # only ever heard this window. Leaving it ends the capture.
                self._end_capture(cancel=True)
            elif self.current_pane == "Apps" and self._add_menu is not None \
                    and not self._add_menu.view().isVisible():
                # "Open the app you want first, then add it here": coming back
                # from it finds it in the menu.
                self._fill_add_menu()
        super().changeEvent(e)

    def closeEvent(self, e):
        self._end_capture(cancel=True)
        self._mic_timer.stop()
        self._dl_timer.stop()
        b = self._shell.bridge
        for sig, slot in ((b.models_changed, self._refresh_models),
                          (b.history_changed, self._on_history_changed),
                          (b.ready, self._on_app_ready)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._shell.forget_window("settings")
        super().closeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), self._pal.WINDOW_BG)
        p.end()

    # ---- plumbing ---------------------------------------------------------------------

    def _cfg(self, key: str, default=None):
        # Always the shell's current dict: it becomes the app's own once the engine is up.
        return self._shell.cfg.get(key, default)

    def _save(self, key: str, value) -> None:
        self._shell.save_setting(key, value)

    def _scroll_area(self) -> QScrollArea:
        pal = self._pal
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.viewport().setAutoFillBackground(False)
        handle = pal.white(0.22) if pal.is_dark else QColor.fromRgbF(0, 0, 0, 0.25)
        area.setStyleSheet(f"""
            QScrollArea {{ background: transparent; border: none; }}
            QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 3px 2px 0; }}
            QScrollBar::handle:vertical {{ background: {css_color(handle)}; border-radius: 3px;
                                           min-height: 28px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
        """)
        return area

    def _install(self, area: QScrollArea, pane: _Pane) -> None:
        area.setWidget(pane)
        pane.setAutoFillBackground(False)     # setWidget turns it on; the window paints
        pane.layout().activate()

    def _rebuild(self, name: str, keep_scroll: bool = False) -> None:
        area = self._areas[name]
        pos = area.verticalScrollBar().value()
        old = area.takeWidget()
        if old is not None:
            old.deleteLater()     # it may be the sender of the signal being handled
        self._install(area, self._builders[name]())
        if keep_scroll:
            QTimer.singleShot(0, lambda: area.verticalScrollBar().setValue(pos))

    def _row(self, title: str, subtitle: str = "", control: QWidget | None = None,
             **kw) -> _Row:
        return _Row(self._pal, title, subtitle, control, **kw)

    def _button(self, title: str, slot, *, width: int | None = None,
                accent: bool = False) -> QuietButton:
        btn = (AccentButton if accent else QuietButton)(title, self._pal)
        btn.setFixedSize(width or btn.sizeHint().width(), CONTROL_H)
        btn.clicked.connect(slot)
        return btn

    def _switch(self, key: str | None, on: bool, apply=None) -> Switch:
        sw = Switch(bool(self._cfg(key, on)) if key else on, self._pal)

        def toggled(state):
            if self._syncing:
                return
            if key:
                self._save(key, bool(state))
            if apply is not None:
                apply(bool(state))
        sw.toggled.connect(toggled)
        return sw

    def _sync_switch(self, sw: Switch, on: bool) -> None:
        """Show a state that didn't come from a click, without saving it."""
        if sw.isChecked() == on:
            return
        self._syncing = True
        try:
            sw.setChecked(on)
        finally:
            self._syncing = False

    def _segment(self, labels, values, current, on_change) -> Segmented:
        """Segment 0 when the stored value isn't one of the choices (as on the Mac)."""
        seg = Segmented(list(zip(values, labels)), current if current in values else values[0],
                        self._pal)
        seg.setFixedHeight(CONTROL_H)
        seg.changed.connect(on_change)
        return seg

    def _style_popup(self, current: str, width: int, on_change) -> _Popup:
        pop = _Popup([(s, flow.STYLE_LABELS[s]) for s in STYLE_ORDER],
                     current if current in STYLE_ORDER else STYLE_ORDER[0], self._pal, width)
        pop.activated.connect(lambda _i: on_change(pop.value()))
        return pop

    # ---- General ----------------------------------------------------------------------

    def _pane_general(self) -> _Pane:
        pane = _Pane(self._pal)
        card = pane.card()
        self._autostart = self._switch(None, self._autostart_on(), self._set_autostart)
        card.add(self._row("Start with Windows", control=self._autostart))
        card.add(self._row("Play sounds", "A soft chime when recording starts and stops",
                           self._switch("play_sounds", True)))
        card.add(self._row("Show recording HUD", "Floating waveform pill while you talk",
                           self._switch("show_hud", True)))
        have = flow._this_version()
        card.add(self._row("Look for new versions",
                           "Asks GitHub once a day and sends nothing about you"
                           + (f". You have version {have}." if have else ""),
                           self._switch("check_for_updates", True)))
        pane.gap(SECTION_GAP)
        pane.section("Appearance")
        card = pane.card()
        card.add(self._row("Theme", control=self._segment(
            ("System", "Light", "Dark"), ("system", "light", "dark"),
            self._cfg("appearance", "dark"), lambda v: self._save("appearance", v))))
        return pane.done()

    @staticmethod
    def _autostart_on() -> bool:
        """The Run-key entry, as Windows will honour it (Task Manager can veto it)."""
        if sys.platform != "win32":
            return False
        try:
            return bool(winplat.autostart_enabled())
        except Exception:  # noqa: BLE001
            return False

    def _set_autostart(self, on: bool) -> None:
        try:
            ok = bool(winplat.set_autostart(on))
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't change start-with-Windows: {e}", flush=True)
            ok = False
        if not ok:
            self._sync_switch(self._autostart, self._autostart_on())

    # ---- Dictation ----------------------------------------------------------------------

    def _pane_dictation(self) -> _Pane:
        pane = _Pane(self._pal)
        card = pane.card()
        self._hotkey_lbl = _value_label(self._hotkey_text(), self._pal, width=130)
        bw = int(max(text_width(t, T.BODY, T.REGULAR) for t in ("Change", "Press key"))) + 20
        self._hotkey_btn = self._button("Change", self._toggle_capture, width=bw)
        self._sync_hotkey_enabled()
        card.add(self._row("Push-to-talk key",
                           control=_group(self._hotkey_lbl, self._hotkey_btn)))
        card.add(self._row("Activation", "Hold to talk, or tap to start and stop",
                           self._segment(("Hold", "Toggle"), ("hold", "toggle"),
                                         self._cfg("mode", "hold"),
                                         lambda v: self._save("mode", v))))
        # All three values, or a "clipboard" user would see "Paste" selected —
        # one click from silently overwriting their setting.
        card.add(self._row("Insert method", "Copy only puts it on the clipboard",
                           self._segment(("Paste", "Type", "Copy"),
                                         ("paste", "type", "clipboard"),
                                         self._cfg("insert_method", "paste"),
                                         lambda v: self._save("insert_method", v))))
        card.add(self._row("Max recording length", "Auto-stops a runaway capture",
                           self._maxrec_control()))
        return pane.done()

    def _hotkey_text(self) -> str:
        app = self._shell.app
        name = getattr(app, "hotkey_name", None) or self._cfg("hotkey", "ctrl+cmd")
        return hotkeys.hotkey_display_name(str(name))

    def _sync_hotkey_enabled(self) -> None:
        """The capture runs in the app's keyboard hook: nothing to listen with
        until the engine has started."""
        ready = self._shell.app is not None
        self._hotkey_btn.setEnabled(ready)
        self._hotkey_btn.setToolTip("" if ready else "Available once früt Flow has started")

    def _toggle_capture(self) -> None:
        app = self._shell.app
        if app is None:
            return
        if self._capturing:
            self._end_capture(cancel=True)
            return
        self._capturing = True
        self._hotkey_btn.setText("Press key")
        self._hotkey_lbl.set_text("Listening…")
        app.begin_hotkey_capture(self._captured.emit)

    def _on_captured(self, name, problem) -> None:
        """GUI thread. (None, None) is Esc: cancel. A problem — a key you type
        with, or a chord with a non-modifier — is shown and the capture keeps
        listening, as on the Mac. Anything else becomes the hotkey."""
        if not self._capturing:
            return
        if problem:
            self._hotkey_lbl.set_text(problem)
            self._hotkey_lbl.set_tip(
                "As the hotkey, a key you type with would stop typing in every app. "
                "Press a modifier (Ctrl, Alt, Shift, Win) or two together, a function "
                "key or a keypad key instead — or Esc to cancel.")
            app = self._shell.app
            if app is not None:
                app.begin_hotkey_capture(self._captured.emit)
            return
        if name:
            self._save("hotkey", str(name))
        self._end_capture()

    def _end_capture(self, cancel: bool = False) -> None:
        if not self._capturing:
            return
        self._capturing = False
        app = self._shell.app
        if cancel and app is not None:
            try:
                app.cancel_hotkey_capture()
            except Exception:  # noqa: BLE001
                pass
        self._hotkey_btn.setText("Change")
        self._hotkey_lbl.set_tip("")
        self._hotkey_lbl.set_text(self._hotkey_text())

    def _maxrec_control(self) -> QWidget:
        cur = max(30, min(600, int(self._cfg("max_record_seconds", 120) or 120)))
        self._maxrec_saved = cur
        sl = _Slider(self._pal, 3, 60, round(cur / 10))     # 10-second stops
        lbl = _value_label(_fmt_maxrec(cur), self._pal, width=44)

        def changed(v):
            lbl.set_text(_fmt_maxrec(v * 10))
            # Persist when the drag settles, not on every stop it passes.
            if not sl.isSliderDown():
                self._settle_maxrec(v * 10)
        sl.valueChanged.connect(changed)
        sl.sliderReleased.connect(lambda: self._settle_maxrec(sl.value() * 10))
        return _group(sl, lbl, gap=4)

    def _settle_maxrec(self, v: int) -> None:
        if v != self._maxrec_saved:
            self._maxrec_saved = v
            self._save("max_record_seconds", v)

    # ---- Model ----------------------------------------------------------------------

    def _pane_model(self) -> _Pane:
        pane = _Pane(self._pal)
        card = pane.card()
        lang = str(self._cfg("language", "en") or "en").lower()
        if lang not in ("auto", "en", "es"):
            lang = "auto"       # any other code: at least show a true state
        self._lang_seg = self._segment(("Auto", "English", "Español"), ("auto", "en", "es"),
                                       lang, self._apply_language)
        card.add(self._row("Spoken language", "Auto detects per dictation", self._lang_seg))
        pk = "v3" if str(self._cfg("parakeet_model", PK_V2)).endswith("v3") else "v2"
        self._pk_seg = self._segment(("English", "Multilingual"), ("v2", "v3"), pk,
                                     self._apply_pkmodel)
        card.add(self._row("Language model", "v2 English, or v3 for 25 languages", self._pk_seg))
        card.add(self._row("Cleanup", "Light keeps every word you say", self._segment(
            ("None", "Basic", "Light", "Full"), ("none", "basic", "light", "full"),
            _cleanup_choice(self._shell.cfg), self._apply_cleanup)))
        llm = [(k, s.label) for k, s in models.LLM_MODELS.items()]
        pw = int(max(text_width(lbl, T.BODY, T.REGULAR) for _k, lbl in llm)) + 40
        pop = _Popup(llm, models.llm_spec(str(self._cfg("local_repair_model", ""))).key,
                     self._pal, pw)
        pop.activated.connect(lambda _i: self._apply_llm(pop.value()))
        card.add(self._row("Cleanup model", "Powers Light, Full and styles", pop))
        card.add(self._row("Normalize audio", "Boost quiet or whispered speech",
                           self._switch("normalize_audio", True, self._apply_normalize)))
        pane.gap(10)
        self._restart_note = pane.add(_RestartNote(self._pal, self._restart))
        self._restart_note.set_flagged(self._restart_needed())
        pane.gap(SECTION_GAP)
        pane.section("Models on this PC")
        card = pane.card()
        self._model_rows = {}
        for spec in list(models.ASR_MODELS.values()) + list(models.LLM_MODELS.values()):
            box = _StateBox(self._pal, lambda _c=False, s=spec: self._download(s))
            row = card.add(self._row(spec.label, self._model_detail(spec, {}), box, wrap=False))
            self._model_rows[spec.key] = (row, box)
        return pane.done()

    def _apply_language(self, value: str) -> None:
        self._save("language", value)
        # Anything but English needs the multilingual v3 checkpoint (v2 would
        # produce garbage), so flip the model too — and keep its segment truthful.
        if value != "en" and str(self._cfg("parakeet_model", PK_V2)).endswith("v2"):
            self._save("parakeet_model", PK_V3)
            self._pk_seg.set_value("v3")
        self._speech_settings_changed()

    def _apply_pkmodel(self, value: str) -> None:
        self._save("parakeet_model", PK_V3 if value == "v3" else PK_V2)
        # The English-only v2 can't serve Auto/Español: choosing it chooses English, visibly.
        if value != "v3" and str(self._cfg("language", "en") or "en").lower() != "en":
            self._save("language", "en")
            self._lang_seg.set_value("en")
        self._speech_settings_changed()

    def _speech_settings_changed(self) -> None:
        """Fetch the newly chosen speech model now, so Restart doesn't wait on
        a download; then say whether the running engine needs one."""
        self._speech_changed = True
        spec = models.asr_spec(_speech_model(self._shell.cfg))
        state = self._model_state().get(spec.key, {})
        if not state.get("installed") and not state.get("downloading"):
            self._download(spec)
        self._restart_note.set_flagged(self._restart_needed())
        self._refresh_models()

    def _restart_needed(self) -> bool:
        """The speech model is loaded once, at launch. A multilingual v3 serves
        every language as it is, so only a different checkpoint needs a restart."""
        tr = getattr(self._shell.app, "transcriber", None)
        running = str(getattr(tr, "model_name", "") or "")
        if not running:
            return self._speech_changed
        return _speech_model(self._shell.cfg) != running

    def _apply_cleanup(self, value: str) -> None:
        # Light and Full are both cleanup "local" (the on-device model);
        # local_repair_strength says how far it may go — the Mac's apply_cleanup.
        # The strength is saved first: saving cleanup is what makes the shell
        # fetch / preload the model.
        if value in ("light", "full"):
            self._save("local_repair_strength", value)
            value = "local"
        self._save("cleanup", value)
        self._refresh_models()

    def _apply_llm(self, key: str) -> None:
        self._save("local_repair_model", key)
        self._refresh_models()

    def _apply_normalize(self, on: bool) -> None:
        # The engine snapshots the flag when it's built; push it into the live one.
        tr = getattr(self._shell.app, "transcriber", None)
        if tr is not None:
            try:
                tr.normalize = on
            except Exception:  # noqa: BLE001
                pass

    def _restart(self) -> None:
        self._shell.restart()

    def _download(self, spec) -> None:
        try:
            self._shell.download_model(spec)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't start the {spec.label} download: {e}", flush=True)
        self._refresh_models()

    def _model_state(self) -> dict:
        try:
            return self._shell.model_state()
        except Exception:  # noqa: BLE001
            return {}

    def _model_detail(self, spec, state: dict) -> str:
        cfg = self._shell.cfg
        if spec.kind == "asr":
            parts = ["Speech", _fmt_size(spec.size)]
            in_use = spec.key == _speech_model(cfg)
        else:
            parts = ["Cleanup", _fmt_size(spec.size)]
            in_use = (spec.key == models.llm_spec(str(cfg.get("local_repair_model", ""))).key
                      and flow.needs_local_model(cfg))
        if in_use:
            parts.append("in use")
        if state.get("error") and not state.get("installed"):
            parts.append("download failed")
        return " · ".join(parts)

    def _refresh_models(self) -> None:
        state = self._model_state()
        busy = False
        for spec in list(models.ASR_MODELS.values()) + list(models.LLM_MODELS.values()):
            pair = self._model_rows.get(spec.key)
            if pair is None:
                continue
            row, box = pair
            st = state.get(spec.key, {})
            row.subtitle.set_text(self._model_detail(spec, st))
            if st.get("installed"):
                box.show_value("Installed")
            elif st.get("downloading"):
                busy = True
                total = st.get("total") or spec.size
                pct = int(100 * (st.get("done") or 0) / total) if total else 0
                box.show_value(f"Downloading {min(pct, 100)}%")
            else:
                box.show_button("Retry" if st.get("error") else "Download")
        if busy and not self._dl_timer.isActive():
            self._dl_timer.start()
        elif not busy:
            self._dl_timer.stop()

    def _on_app_ready(self) -> None:
        self._sync_hotkey_enabled()
        if not self._capturing:
            self._hotkey_lbl.set_text(self._hotkey_text())
        self._restart_note.set_flagged(self._restart_needed())
        self._refresh_models()

    # ---- Apps ----------------------------------------------------------------------

    def _profiles(self) -> list[dict]:
        """A private, mutable copy of the configured profiles."""
        return [dict(p) for p in (self._cfg("app_profiles", []) or []) if isinstance(p, dict)]

    def _pane_apps(self) -> _Pane:
        pal = self._pal
        profiles = self._profiles()
        pane = _Pane(pal)
        pane.note("früt Flow can write differently depending on where you dictate — "
                  "paragraphs in Outlook, no closing period in Slack, bullets in OneNote. "
                  "Styles run on this PC; if a rewrite would add, drop or answer "
                  "anything, your exact words are typed instead.", after=14)
        card = pane.card()
        card.add(self._row("Writing style", "Used in every app without a profile below",
                           self._style_popup(str(self._cfg("style", "verbatim")), 116,
                                             lambda v: self._save("style", v))))
        pane.gap(SECTION_GAP)
        pane.section("app profile" if len(profiles) == 1 else "app profiles")
        card = pane.card()
        if not profiles:
            card.add(self._row("No app profiles yet", "Every app uses the writing style above."))
        default = str(self._cfg("style", "verbatim"))
        for i, prof in enumerate(profiles):
            extras = flow.describe_profile_extras(prof)
            detail = ("also sets " + extras) if extras else str(
                prof.get("bundle_id") or "matched by name")
            # No "style" key: the profile inherits the default above.
            pop = self._style_popup(str(prof.get("style") or default), 104,
                                    lambda v, i=i: self._set_profile_style(i, v))
            rm = self._button("✕", lambda _c=False, i=i: self._remove_profile(i), width=30)
            rm.setFont(T.font(T.TITLE, T.REGULAR))     # the bare mark reads small at body size
            rm.setToolTip("Remove this app profile")
            card.add(self._row(str(prof.get("app") or ""), detail, _group(pop, rm, gap=4),
                               wrap=False))
        pane.gap(12)
        self._add_menu = _Popup([], "", pal, 192)
        self._add_menu.activated.connect(self._add_profile)
        self._fill_add_menu()
        pane.add(self._add_menu, 14)
        size = _fmt_size(models.llm_spec(str(self._cfg("local_repair_model", ""))).size)
        pane.note("Open the app you want first, then add it here. Every style except "
                  "Verbatim uses the on-device language model (a one-time download of "
                  f"about {size}). Notes condenses what you say — your words as spoken "
                  "stay in History. More per-app options (insert method, leading space, "
                  "keeping an app out of History) live in config.json; see the README.",
                  T.CAPTION, pal.TEXT_3)
        return pane.done()

    def _fill_add_menu(self) -> None:
        """"Add a running app…": the apps running now that have no profile yet."""
        add = self._add_menu
        profiles = self._profiles()
        known = {str(p.get("bundle_id") or "").lower() for p in profiles}
        self._addable = [(n, a) for n, a in self._running_apps() if a.lower() not in known]
        add.clear()
        add.addItem("Add a running app…", "")
        for name, app_id in self._addable:
            add.addItem(name, app_id)
        add.view().setRowHidden(0, True)       # a pull-down: its title isn't a choice
        add.setCurrentIndex(0)
        add.setEnabled(bool(self._addable) and len(profiles) < flow._MAX_APP_PROFILES)

    @staticmethod
    def _running_apps() -> list[tuple[str, str]]:
        """[(name, exe)] of apps with a taskbar window, A–Z (none off Windows)."""
        if sys.platform != "win32":
            return []
        try:
            return list(winplat.running_apps())
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't list running apps: {e}", flush=True)
            return []

    def _save_profiles(self, profiles: list[dict]) -> None:
        # The shell fetches or preloads the on-device model when a style needs it.
        self._save("app_profiles", flow._clean_app_profiles(profiles))
        self._rebuild("Apps", keep_scroll=True)

    def _set_profile_style(self, idx: int, style: str) -> None:
        profiles = self._profiles()
        if 0 <= idx < len(profiles) and style in STYLE_ORDER:
            profiles[idx]["style"] = style
            self._save_profiles(profiles)

    def _remove_profile(self, idx: int) -> None:
        profiles = self._profiles()
        if 0 <= idx < len(profiles):
            del profiles[idx]
            self._save_profiles(profiles)

    def _add_profile(self, index: int) -> None:
        i = index - 1                   # item 0 is the menu's title
        if not 0 <= i < len(self._addable):
            return
        name, app_id = self._addable[i]
        profiles = self._profiles()
        profiles.append({"app": name, "bundle_id": app_id,
                         "style": flow.suggested_style_for_app(app_id)})
        self._save_profiles(profiles)

    # ---- Corrections ----------------------------------------------------------------

    @staticmethod
    def _correction_rows() -> list[dict]:
        """Every saved correction with its metadata, newest edit first."""
        examples = flow.load_correction_examples()
        rows = []
        for heard, correct in flow.load_corrections().items():
            meta = examples.get(heard) or {}
            rows.append({"heard": str(heard), "correct": str(correct),
                         "context": str(meta.get("context") or ""),
                         "app": str(meta.get("app") or ""),
                         "count": int(meta.get("count") or 0),
                         "updated": float(meta.get("updated") or 0.0)})
        rows.sort(key=lambda r: (r["updated"], r["heard"].lower()), reverse=True)
        return rows

    def _pane_corrections(self) -> _Pane:
        rows = self._correction_rows()
        pane = _Pane(self._pal)
        pane.note("Saved corrections früt Flow applies before inserting text. Context and "
                  "app hints are used by on-device cleanup when they match.", after=14)
        # Above the list, not below it: auto-learned fixes can grow the list to
        # hundreds of rows, and the way to add one must never scroll away.
        card = pane.card()
        card.add(self._row("Teach a word", "Fix a word früt Flow keeps getting wrong",
                           self._button("Teach…", self._teach)))
        pane.gap(SECTION_GAP)
        pane.section("saved correction" if len(rows) == 1 else "saved corrections")
        card = pane.card()
        if not rows:
            card.add(self._row("No saved corrections yet",
                               "Words you teach, and fixes learned from your edits, "
                               "show up here."))
        for row in rows:
            # Short facts first and the free-text context last, so a long context
            # is what gets cut — at its end, not mid-word.
            meta = []
            if row["count"]:
                meta.append("used once" if row["count"] == 1 else f"used {row['count']} times")
            if row["app"]:
                meta.append(f"app: {row['app']}")
            if row["context"]:
                meta.append(f"context: {row['context']}")
            card.add(self._row(f"{row['heard']} → {row['correct']}",
                               " · ".join(meta) if meta else "Applies everywhere",
                               self._button("Edit", lambda _c=False, r=row: self._edit(r)),
                               wrap=False, elide=Qt.TextElideMode.ElideRight))
        return pane.done()

    def _teach(self) -> None:
        """Teach a Word, asked in this window so the new row lands in the list
        at once. No app default: the frontmost app is früt Flow itself."""
        dlg = dialogs.TeachWordDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        heard, correct, context, app = dlg.values()
        if flow._clean_text_value(correct, max_chars=160) == \
                flow._clean_text_value(heard, max_chars=160):
            self._correction_error("What it typed and what it should type cannot be the same.")
            return
        try:
            flow.add_correction(heard, correct, context=context, app=app)
        except Exception as e:  # noqa: BLE001  disk full / unwritable folder
            self._correction_error(f"Couldn't save the correction: {e}")
            return
        self._rebuild("Corrections")

    def _edit(self, row: dict) -> None:
        dlg = dialogs.TeachWordDialog(self, heard=row["heard"], correct=row["correct"],
                                      context=row["context"], app=row["app"], editing=True)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        heard, correct, context, app = dlg.values()
        try:
            ok = flow.update_correction(row["heard"], heard, correct, context=context, app=app)
        except Exception as e:  # noqa: BLE001
            self._correction_error(f"Couldn't save the correction: {e}")
            return
        if not ok:
            self._correction_error("Heard and correction must both be filled in, and they "
                                   "cannot be the same.")
            return
        self._rebuild("Corrections", keep_scroll=True)

    def _correction_error(self, message: str) -> None:
        dialogs.inform("Could not save correction", message, self)

    def _on_history_changed(self) -> None:
        """A dictation may have learned a fix from your edits. Not while a
        dialog is up: Teach / Edit rebuild the list when it closes, and the
        Edit button that opened it must outlive the dialog's event loop."""
        if self.current_pane == "Corrections" and self.isVisible() \
                and QApplication.activeModalWidget() is None:
            self._rebuild("Corrections", keep_scroll=True)

    # ---- Privacy ----------------------------------------------------------------------

    def _pane_privacy(self) -> _Pane:
        pane = _Pane(self._pal)
        pane.section("Permissions")
        self._mic_card = pane.card()
        self._mic_state = self._read_mic()
        self._mic_row = self._mic_card.add(self._build_mic_row(self._mic_state))
        pane.gap(SECTION_GAP)
        pane.section("On this PC")
        card = pane.card()
        card.add(self._row("Learn from my edits", "Auto-correct names you fix after pasting",
                           self._switch("learn_from_edits", True)))
        card.add(self._row("Use names on screen", "Spell names like the text you're replying to",
                           self._switch("context_awareness", True)))
        card.add(self._row("Dictation history",
                           f"Keep the last {flow.HISTORY_CAP} dictations on this PC",
                           self._switch("history_enabled", True)))
        # Destructive and rare: here, behind a confirmation, not beside History's search.
        card.add(self._row("Clear history", "Removes every saved dictation from this PC",
                           self._button("Clear…", self._clear_history)))
        return pane.done()

    @staticmethod
    def _read_mic() -> str:
        """"allowed", why Windows blocks it ("device", "user", "desktop"), or
        "unknown" when the privacy settings couldn't be read."""
        if sys.platform != "win32":
            return "allowed"
        try:
            return winplat.microphone_blocked() or "allowed"
        except Exception:  # noqa: BLE001
            return "unknown"

    def _build_mic_row(self, state: str) -> _Row:
        """Allowed needs no ornament — plain text. Only a microphone that still
        needs the user gets a control, and that control gets the accent."""
        if state == "allowed":
            control = _value_label("Allowed", self._pal)
        else:
            control = self._button("Check" if state == "unknown" else "Open Settings",
                                   self._open_mic_settings, accent=True)
        return self._row("Microphone", _MIC_BLOCKED.get(state, ""), control,
                         glyph="microphone-fill", pad_y=10)

    def _refresh_mic(self) -> None:
        if self._mic_card is None:
            return
        state = self._read_mic()
        if state == self._mic_state:
            return
        self._mic_state = state
        row = self._build_mic_row(state)
        self._mic_card.replace(self._mic_row, row)
        self._mic_row = row

    def _open_mic_settings(self) -> None:
        try:
            winplat.open_uri(MIC_URI)
        except Exception as e:  # noqa: BLE001
            print(f"[flow] couldn't open the microphone settings: {e}", flush=True)

    def _clear_history(self) -> None:
        if not dialogs.confirm("Clear dictation history?",
                               "This permanently removes all saved dictations from the "
                               "History window. It doesn't affect anything you've already "
                               "typed.", "Clear", self):
            return
        flow.clear_history()
        self._shell.bridge.history_changed.emit()    # an open History window reloads

    # ---- Help ----------------------------------------------------------------------------

    def _pane_help(self) -> _Pane:
        pal = self._pal
        pane = _Pane(pal)
        pane.note(HELP_INTRO, after=14)
        for title, entries in HELP_GROUPS:
            pane.section(title)
            pane.add(_HelpCard(pal, entries), SECTION_GAP)
        pane.section("Troubleshooting")
        card = pane.card()
        card.add(self._row("Log file", LOG_DISPLAY, self._button("Open log", self._shell.open_log),
                           wrap=False))
        card.add(self._row("Restart früt Flow", "Reloads the speech model and the hotkey",
                           self._button("Restart", self._restart)))
        return pane.done()

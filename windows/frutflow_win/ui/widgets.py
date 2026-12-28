"""Shared controls for every früt Flow window, drawn from the theme tokens.

Each mirrors a helper of the macOS build's _glass() (or an AppKit control it
styles) so the screens look the same on both systems:

    Text                 NSTextField label (G.text)
    AccentButton         G.accent_button — THE primary action, one per screen
    QuietButton          G.quiet_button — every secondary button
    Switch               NSSwitch (lime when on: the design's intent, which
                         AppKit couldn't tint on the Mac)
    Segmented            NSSegmentedControl (Theme: System | Light | Dark)
    PopupButton          NSPopUpButton
    Card / CardRow       G.card with title + subtitle + control rows
    Hairline             G.hairline
    HoverRow             the popover's clickable hover band
    Keycap               the key chip in the popover / onboarding

Colours come from a Palette passed in (theme.current() for themed windows,
theme.DARK for the always-dark ones), so a window can be rebuilt in the other
theme by building it again.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, Signal, Property
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from . import theme as T


def css_color(c: QColor) -> str:
    return f"rgba({c.red()},{c.green()},{c.blue()},{c.alphaF():.3f})"


class Text(QLabel):
    """A non-editable label in one of the five sizes and three weights."""

    def __init__(self, text: str = "", size: int = T.BODY, weight=T.REGULAR,
                 color: QColor | None = None, *, wrap: bool = False,
                 align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                 selectable: bool = False, tabular: bool = False, parent=None):
        super().__init__(text, parent)
        self.setFont(T.font(size, weight, tabular=tabular))
        self.setWordWrap(wrap)
        self.setAlignment(align)
        self.setTextFormat(Qt.TextFormat.PlainText)
        if selectable:
            self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.set_color(color or T.current().TEXT_1)

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.setStyleSheet(f"QLabel {{ color: {css_color(color)}; background: transparent; }}")


def text_width(text: str, size: int = T.BODY, weight=T.MEDIUM) -> float:
    return QFontMetricsF(T.font(size, weight)).horizontalAdvance(text)


class _PaintedButton(QPushButton):
    """Base for the flat buttons: a rounded fill, optional rim, an optional
    leading glyph and a centred title, with hover/pressed shading."""

    def __init__(self, title: str, palette: T.Palette, *, glyph: str | None = None,
                 glyph_size: int = 13, parent=None):
        super().__init__(title, parent)
        self._pal = palette
        self._glyph = glyph
        self._glyph_size = glyph_size
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFont(T.font(T.BODY, self._weight()))
        self.setMinimumHeight(28)

    def _weight(self):
        return T.REGULAR

    def colors(self):
        """(fill, rim, text) — subclasses decide."""
        raise NotImplementedError

    def sizeHint(self) -> QSize:
        fm = QFontMetricsF(self.font())
        w = fm.horizontalAdvance(self.text()) + 24
        if self._glyph:
            w += self._glyph_size + (6 if self.text() else 0)
            if not self.text():
                w = max(28, self._glyph_size + 15)
        return QSize(int(w), 28)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        fill, rim, fg = self.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        if not self.isEnabled():
            p.setOpacity(0.45)
        if self.isDown():
            fill = QColor(fill)
            fill.setAlphaF(min(1.0, fill.alphaF() * 0.82 if fill.alphaF() > 0.5
                               else fill.alphaF() + 0.06))
        elif self._hover and self.isEnabled():
            fill = QColor(fill)
            if fill.alphaF() > 0.5:
                fill = fill.lighter(106)
            else:
                fill.setAlphaF(fill.alphaF() + 0.04)
        T.fill_round(p, r, T.R_CONTROL, fill, rim)
        fm = QFontMetricsF(self.font())
        title = self.text()
        tw = fm.horizontalAdvance(title) if title else 0
        gw = self._glyph_size if self._glyph else 0
        gap = 6 if (title and self._glyph) else 0
        x = (r.width() - (tw + gw + gap)) / 2
        if self._glyph:
            pm = T.glyph(self._glyph, self._glyph_size, fg, self.devicePixelRatioF())
            p.drawPixmap(QPointF(x, (r.height() - gw) / 2), pm)
            x += gw + gap
        if title:
            p.setFont(self.font())
            p.setPen(fg)
            p.drawText(QRectF(x, 0, tw + 2, r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title)
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            p.setPen(QPen(T.ACCENT, 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), T.R_CONTROL, T.R_CONTROL)
        p.end()


class AccentButton(_PaintedButton):
    """The ONE primary action on a screen: lime fill, ink title."""

    def _weight(self):
        return T.MEDIUM

    def colors(self):
        return T.ACCENT, None, T.INK


class QuietButton(_PaintedButton):
    """A secondary button: control fill, 1 px rim, title at white 0.72."""

    def colors(self):
        pal = self._pal
        return pal.CONTROL_FILL, pal.RIM, pal.white(0.72)


class Switch(QAbstractButton):
    """An on/off switch. Lime when on (the design's 'a switched-on setting')."""

    W, H = 38, 22

    def __init__(self, checked: bool = False, palette: T.Palette | None = None, parent=None):
        super().__init__(parent)
        self._pal = palette or T.current()
        self.setCheckable(True)
        self.setChecked(bool(checked))
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.W, self.H)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def _get_knob(self):
        return self._pos

    def _set_knob(self, v):
        self._pos = float(v)
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def _animate(self, on: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, on: bool) -> None:  # noqa: N802  (Qt API)
        super().setChecked(on)
        self._pos = 1.0 if on else 0.0
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(self.W, self.H)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        r = QRectF(0.5, 0.5, self.W - 1, self.H - 1)
        off = self._pal.white(0.16) if self._pal.is_dark else QColor(0, 0, 0, 40)
        on = T.ACCENT
        t = self._pos
        track = QColor.fromRgbF(off.redF() + (on.redF() - off.redF()) * t,
                                off.greenF() + (on.greenF() - off.greenF()) * t,
                                off.blueF() + (on.blueF() - off.blueF()) * t,
                                off.alphaF() + (on.alphaF() - off.alphaF()) * t)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = self.H - 4
        x = 2 + (self.W - 4 - d) * t
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, 2.6, d, d))
        p.setBrush(QColor(255, 255, 255) if t > 0.5 or self._pal.is_dark else QColor(255, 255, 255))
        p.drawEllipse(QRectF(x, 2, d, d))
        if self.hasFocus():
            p.setPen(QPen(T.ACCENT, 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-0.5, -0.5, 0.5, 0.5), r.height() / 2, r.height() / 2)
        p.end()


class Segmented(QWidget):
    """A segmented control: one choice of a few, e.g. System | Light | Dark."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str,
                 palette: T.Palette | None = None, parent=None):
        super().__init__(parent)
        self._pal = palette or T.current()
        self._options = options          # [(value, label)]
        self._value = value
        self._hover = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        f = T.font(T.BODY, T.REGULAR)
        fm = QFontMetricsF(f)
        self._widths = [fm.horizontalAdvance(lbl) + 20 for _v, lbl in options]
        self.setFixedSize(int(sum(self._widths)) + 4, 28)

    def value(self) -> str:
        return self._value

    def set_value(self, v: str) -> None:
        self._value = v
        self.update()

    def _index_at(self, x: float) -> int:
        acc = 2.0
        for i, w in enumerate(self._widths):
            if acc <= x < acc + w:
                return i
            acc += w
        return -1

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position().x())
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, _e):
        self._hover = -1
        self.update()

    def mouseReleaseEvent(self, e):
        i = self._index_at(e.position().x())
        if 0 <= i < len(self._options):
            v = self._options[i][0]
            if v != self._value:
                self._value = v
                self.update()
                self.changed.emit(v)

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTROL, pal.CONTROL_FILL, pal.RIM)
        p.setFont(T.font(T.BODY, T.REGULAR))
        x = 2.0
        for i, ((v, lbl), w) in enumerate(zip(self._options, self._widths)):
            seg = QRectF(x, 2, w, self.height() - 4)
            if v == self._value:
                T.fill_round(p, seg, T.R_CONTROL - 1, pal.white(0.16) if pal.is_dark
                             else QColor(255, 255, 255), None if pal.is_dark else pal.RIM)
            elif i == self._hover:
                T.fill_round(p, seg, T.R_CONTROL - 1, pal.HOVER_FILL)
            p.setPen(pal.TEXT_1 if v == self._value else pal.white(0.75))
            p.drawText(seg, Qt.AlignmentFlag.AlignCenter, lbl)
            if i < len(self._options) - 1 and v != self._value and \
                    self._options[i + 1][0] != self._value:
                p.setPen(QPen(pal.SEPARATOR, 1))
                p.drawLine(QPointF(x + w, 8), QPointF(x + w, self.height() - 8))
            x += w
        p.end()


class PopupButton(QComboBox):
    """NSPopUpButton: a compact drop-down styled to the theme."""

    def __init__(self, options: list[tuple[str, str]], value: str,
                 palette: T.Palette | None = None, parent=None):
        super().__init__(parent)
        self._pal = pal = palette or T.current()
        for v, lbl in options:
            self.addItem(lbl, v)
        idx = max(0, self.findData(value))
        self.setCurrentIndex(idx)
        self.setFont(T.font(T.BODY, T.REGULAR))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(28)
        self.setStyleSheet(f"""
            QComboBox {{
                background: {pal.css('CONTROL_FILL')}; color: {css_color(pal.TEXT_1)};
                border: 1px solid {pal.css('RIM')}; border-radius: {T.R_CONTROL}px;
                padding: 0 26px 0 10px;
            }}
            QComboBox:hover {{ background: {pal.css('HOVER_FILL')}; }}
            QComboBox:disabled {{ color: {css_color(pal.TEXT_4)}; }}
            QComboBox::drop-down {{ border: none; width: 0px; }}
            QComboBox::down-arrow {{ image: none; width: 0; height: 0; }}
            QComboBox QAbstractItemView {{
                background: {css_color(pal.WINDOW_BG)}; color: {css_color(pal.TEXT_1)};
                border: 1px solid {pal.css('RIM')}; outline: none; padding: 4px;
                selection-background-color: {pal.css('SELECTED_FILL')};
                selection-color: {css_color(pal.TEXT_1)};
            }}
        """)

    def value(self) -> str:
        return self.currentData()

    def wheelEvent(self, e):
        """Let the wheel scroll the page, not flip the choice under the
        pointer (a Mac pop-up ignores the wheel too)."""
        e.ignore()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._pal.white(0.6)
        p.setPen(QPen(c, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        cx, cy = self.width() - 14, self.height() / 2
        p.drawPolyline([QPointF(cx - 3.5, cy - 1.5), QPointF(cx, cy + 2), QPointF(cx + 3.5, cy - 1.5)])
        p.end()


class Hairline(QWidget):
    def __init__(self, color: QColor, vertical: bool = False, parent=None):
        super().__init__(parent)
        self._c = color
        if vertical:
            self.setFixedWidth(1)
        else:
            self.setFixedHeight(1)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), self._c)
        p.end()


class Card(QWidget):
    """G.card: CARD_FILL + 1 px RIM, radius 10. Rows added with add_row() are
    separated by inset SEPARATOR hairlines, like the Settings groups."""

    def __init__(self, palette: T.Palette | None = None, parent=None):
        super().__init__(parent)
        self._pal = palette or T.current()
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._rows: list[QWidget] = []

    def add_row(self, row: QWidget) -> QWidget:
        if self._rows:
            line = Hairline(self._pal.SEPARATOR)
            wrap = QWidget()
            hl = QHBoxLayout(wrap)
            hl.setContentsMargins(14, 0, 0, 0)
            hl.addWidget(line)
            self._lay.addWidget(wrap)
        self._rows.append(row)
        self._lay.addWidget(row)
        return row

    def paintEvent(self, _e):
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTAINER, self._pal.CARD_FILL, self._pal.RIM)
        p.end()


class CardRow(QWidget):
    """Title (+ optional subtitle) on the left, a control on the right."""

    def __init__(self, title: str, subtitle: str = "", control: QWidget | None = None,
                 palette: T.Palette | None = None, parent=None):
        super().__init__(parent)
        pal = palette or T.current()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = Text(title, T.BODY, T.REGULAR, pal.TEXT_1)
        col.addWidget(self.title)
        self.subtitle = None
        if subtitle:
            self.subtitle = Text(subtitle, T.SECONDARY, T.REGULAR, pal.TEXT_2, wrap=True)
            col.addWidget(self.subtitle)
        lay.addLayout(col, 1)
        self.control = control
        if control is not None:
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self.setMinimumHeight(44 if not subtitle else 54)


class HoverRow(QWidget):
    """A clickable band: transparent at rest, a rounded hover fill under the
    mouse, and it fires only when the click is RELEASED inside the row (press,
    drag off, release: nothing happens — the macOS popover's rows)."""

    clicked = Signal()

    def __init__(self, title: str, glyph: str | None, palette: T.Palette, *,
                 height: int = 30, quiet: bool = False, danger: bool = False,
                 trailing: str = "", chevron: bool = False, parent=None):
        super().__init__(parent)
        self._pal = palette
        self._title = title
        self._glyph = glyph
        self._quiet = quiet
        self._danger = danger
        self._trailing = trailing
        self._chevron = chevron
        self._hover = False
        self._pressed = False
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_title(self, title: str) -> None:
        self._title = title
        self.update()

    def set_hovered(self, on: bool) -> None:
        if on != self._hover:
            self._hover = on
            self.update()

    def enterEvent(self, _e):
        self.set_hovered(True)

    def leaveEvent(self, _e):
        self.set_hovered(False)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True

    def mouseReleaseEvent(self, e):
        inside = self.rect().contains(e.position().toPoint())
        if self._pressed and inside and e.button() == Qt.MouseButton.LeftButton:
            self._pressed = False
            self.set_hovered(False)
            self.clicked.emit()
        self._pressed = False

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        if self._hover:
            T.fill_round(p, r, T.R_CONTROL, T.RED_HOVER if self._danger else pal.HOVER_FILL)
        h = r.height()
        if self._quiet:
            gcol, tcol = pal.ICON_QUIET, pal.white(0.70)
        elif self._hover:
            gcol, tcol = pal.ICON_ACTIVE, pal.TEXT_1
        else:
            gcol, tcol = pal.ICON, pal.white(0.88)
        if self._glyph:
            pm = T.glyph(self._glyph, 16, gcol, self.devicePixelRatioF())
            p.drawPixmap(QPointF(6, (h - 16) / 2), pm)
        p.setFont(T.font(T.BODY, T.REGULAR))
        p.setPen(tcol)
        p.drawText(QRectF(32, 0, r.width() - 32 - 44, h),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._title)
        if self._chevron:
            pm = T.glyph("caret-right", 10, pal.TEXT_4, self.devicePixelRatioF())
            p.drawPixmap(QPointF(r.width() - 16, (h - 10) / 2), pm)
        if self._trailing:
            p.setFont(T.font(T.CAPTION, T.REGULAR))
            p.setPen(pal.TEXT_4)
            p.drawText(QRectF(r.width() - 100, 0, 92, h),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._trailing)
        p.end()


class Keycap(QWidget):
    """The key chip: white 0.10 fill, white 0.12 rim, radius 6, BODY/MEDIUM."""

    def __init__(self, text: str, palette: T.Palette, height: int = 22, parent=None):
        super().__init__(parent)
        self._pal = palette
        self._text = text
        self._h = height
        self._fit()

    def _fit(self):
        w = max(26, int(text_width(self._text, T.BODY, T.MEDIUM) + 14))
        self.setFixedSize(w, self._h)

    def set_text(self, text: str) -> None:
        self._text = text
        self._fit()
        self.update()

    def paintEvent(self, _e):
        pal = self._pal
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTROL, pal.white(0.10), pal.white(0.12))
        p.setFont(T.font(T.BODY, T.MEDIUM))
        p.setPen(pal.TEXT_1)
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()


class Backdrop(QWidget):
    """A window's content view painted flat WINDOW_BG (G.backing)."""

    def __init__(self, palette: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = palette
        self.setAutoFillBackground(False)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), self._pal.WINDOW_BG)
        p.end()

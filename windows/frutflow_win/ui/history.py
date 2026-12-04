"""The History window: the macOS build's home page, one to one.

Mirrors _history_controller_class() in flow.py. A toolbar strip carries the
title, the lifetime stats line ("1,284 dictations · 12.6 hours saved"), a
search field and icon buttons to Transcribe and Settings. Under it, the last
ten dictations, newest first, grouped TODAY / EARLIER: each row is the full
text (wrapping, selectable, line breaks kept) over a meta line — relative
time · N words · app glyph + name · "clipboard only" · an "as spoken" link
that copies the words as said — and only the hovered row shows its hover band
and Copy button. Empty and no-match states sit centred in the list.

Windows differences: the native title bar sits outside the client area, so the
Mac's 28 pt title strip is dropped (client 560×612, min 460×352) and the
toolbar is 60 tall instead of 88. App glyphs also know the Windows apps'
names, which are their exe FileDescriptions ("Microsoft Outlook").
"""

from __future__ import annotations

import html
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPalette
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QLineEdit, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

import flow

from . import theme as T
from .widgets import QuietButton, Text, css_color

PAD = 16                  # window inner padding; the rows' side padding
TOOLBAR_H = 60            # the Mac's 88 minus its title strip
BTN, GAP, SEARCH_W = 26, 10, 150
CTRL_Y = 14               # top of the search box and the two buttons
LINE_PX = 19.5            # body: 13 px text on 19.5 px lines (the Mac's lineSpacing 3.5)
FLASH_MS = 1100           # how long "copied" feedback stays

# Phosphor glyph -> app names (lower-case; "Microsoft " is dropped before the
# lookup). The Mac's _APP_SYMBOLS, for the names Windows records.
_APP_GLYPHS = {
    "envelope-simple": ("outlook", "new outlook", "outlook (new)", "thunderbird",
                        "mozilla thunderbird", "mail"),
    "hash": ("slack",),
    "chat-teardrop": ("teams", "teams (work or school)", "discord", "whatsapp", "messenger"),
    "paper-plane-tilt": ("telegram", "telegram desktop"),
    "note-pencil": ("onenote", "onenote for windows 10", "notepad", "sticky notes"),
    "file-doc": ("word",),
    "globe": ("edge", "google chrome", "chrome", "firefox", "mozilla firefox", "brave",
              "brave browser", "opera", "opera internet browser"),
    "terminal-window": ("windows terminal", "terminal", "windows powershell", "powershell",
                        "command prompt", "windows command processor"),
    "code": ("visual studio code", "code", "visual studio", "visual studio 2022"),
    "folder-open": ("file explorer", "windows explorer", "explorer"),
    "file-text": ("notion", "obsidian"),
    "calendar-blank": ("calendar",),
    "list-checks": ("to do",),
}
_GLYPH_FOR_APP = {name: glyph for glyph, names in _APP_GLYPHS.items() for name in names}


def app_glyph(name) -> str | None:
    """The meta line's glyph for an app, or None: an unknown app shows just
    its name, like the Mac."""
    key = str(name or "").strip().lower()
    if key.endswith(".exe"):
        key = key[:-4]
    if key.startswith("microsoft "):
        key = key[len("microsoft "):]
    return _GLYPH_FOR_APP.get(key)


def _is_today(ts) -> bool:
    """Same local calendar day as now. A dictation from 23:30 yesterday, seen
    at 01:00, is EARLIER even though it says "2 hours ago" — as on the Mac."""
    try:
        a, b = time.localtime(), time.localtime(float(ts))
        return (a.tm_year, a.tm_yday) == (b.tm_year, b.tm_yday)
    except Exception:  # noqa: BLE001
        return False


def _copy_to_clipboard(text: str) -> None:
    QGuiApplication.clipboard().setText(text)


class _Glyph(QWidget):
    """A tinted Phosphor glyph (an NSImageView with a template image), drawn at
    the screen's pixel ratio so it stays crisp when the window changes monitor."""

    def __init__(self, name: str, size: int, color: QColor, parent=None):
        super().__init__(parent)
        self._name, self._size, self._color = name, size, QColor(color)
        self.setFixedSize(size, size)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.drawPixmap(0, 0, T.glyph(self._name, self._size, self._color, self.devicePixelRatioF()))
        p.end()


class _ElidedText(Text):
    """One line that ends in "…" when it doesn't fit (NSLineBreakByTruncatingTail)."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self._full = ""

    def set_full_text(self, text: str) -> None:
        self._full = text
        self._elide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self) -> None:
        fm = QFontMetricsF(self.font())
        self.setText(fm.elidedText(self._full, Qt.TextElideMode.ElideRight, self.width()))


class _SearchBox(QWidget):
    """The Mac's composite search box: a CONTROL_FILL bezel with a 1 px rim, a
    magnifier, and a plain borderless field beside it — no clear button, no
    focus ring."""

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self.setFixedSize(SEARCH_W, BTN)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        f = T.font(T.SECONDARY, T.REGULAR)
        edit = self.edit = QLineEdit(self)
        edit.setFont(f)
        edit.setFrame(False)
        edit.setPlaceholderText("Search")
        edit.setAccessibleName("Search")
        edit.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        edit.setStyleSheet(f"QLineEdit {{ background: transparent; border: none; padding: 0;"
                           f" color: {css_color(pal.TEXT_1)}; }}")
        qp = edit.palette()
        qp.setColor(QPalette.ColorRole.PlaceholderText, pal.white(0.35))
        edit.setPalette(qp)
        h = int(round(QFontMetricsF(f).height())) + 2
        text_x = 8 + 13 + 5                     # clears the magnifier
        edit.setGeometry(text_x, (BTN - h) // 2, SEARCH_W - text_x - 6, h)

    def mousePressEvent(self, _e):
        self.edit.setFocus(Qt.FocusReason.MouseFocusReason)

    def paintEvent(self, _e):
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTROL, self._pal.CONTROL_FILL, self._pal.RIM)
        pm = T.glyph("magnifying-glass", 13, self._pal.white(0.35), self.devicePixelRatioF())
        p.drawPixmap(QPointF(8, (BTN - 13) / 2), pm)
        p.end()


class _Toolbar(QWidget):
    """Title + stats line on the left; search, Transcribe and Settings
    anchored right. TOOLBAR_FILL with a full-width DIVIDER along the bottom."""

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self.setFixedHeight(TOOLBAR_H)
        self.title = Text("History", T.TITLE, T.SEMIBOLD, pal.TEXT_1, parent=self)
        self.stats = _ElidedText("", T.CAPTION, T.REGULAR, pal.TEXT_3, parent=self)
        self.search = _SearchBox(pal, self)
        self.transcribe = QuietButton("", pal, glyph="waveform", glyph_size=14, parent=self)
        self.settings = QuietButton("", pal, glyph="gear-six", glyph_size=14, parent=self)
        for btn, tip in ((self.transcribe, "Transcribe Audio File…"), (self.settings, "Settings")):
            btn.setFixedSize(BTN, BTN)
            btn.setToolTip(tip)
            btn.setAccessibleName(tip)

    def resizeEvent(self, _e):
        tools_x = self.width() - PAD - (SEARCH_W + GAP + BTN + GAP + BTN)
        # The Mac's frames less its 28 pt title strip; the label boxes are a
        # touch taller than its 19 / 14 pt frames but centred on the same lines.
        self.title.setGeometry(PAD, 10, 160, 21)
        self.stats.setGeometry(PAD, 31, max(0, tools_x - GAP - PAD), 16)
        self.search.move(tools_x, CTRL_Y)
        self.transcribe.move(tools_x + SEARCH_W + GAP, CTRL_Y)
        self.settings.move(tools_x + SEARCH_W + GAP + BTN + GAP, CTRL_Y)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), self._pal.TOOLBAR_FILL)
        p.fillRect(0, self.height() - 1, self.width(), 1, self._pal.DIVIDER)
        p.end()


class _CopyButton(QAbstractButton):
    """The hovered row's icon-only Copy button: a SELECTED_FILL chip whose copy
    glyph turns into a checkmark for a moment after a click."""

    SIZE = 24

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._glyph = "copy"
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setToolTip("Copy")
        self.setAccessibleName("Copy")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._back = QTimer(self)
        self._back.setSingleShot(True)
        self._back.setInterval(FLASH_MS)
        self._back.timeout.connect(lambda: self._show("copy"))

    def flash(self) -> None:
        self._show("check")
        self._back.start()

    def _show(self, glyph: str) -> None:
        self._glyph = glyph
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTROL, self._pal.SELECTED_FILL)
        pm = T.glyph(self._glyph, 13, self._pal.white(0.70), self.devicePixelRatioF())
        p.drawPixmap(QPointF((self.SIZE - 13) / 2, (self.SIZE - 13) / 2), pm)
        p.end()


class _SpokenLink(QAbstractButton):
    """The meta line's "as spoken" link, a step brighter than the grey meta and
    exactly as wide as its words (padding would widen the gap before it).
    Hovering shows the words as said; a click copies them."""

    def __init__(self, original: str, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._original = original
        self.setFont(T.font(T.CAPTION, T.REGULAR))
        self.setText("as spoken")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        shown = original if len(original) <= 600 else original[:600] + "…"
        # Rich text so Qt wraps the tooltip instead of stretching one long line.
        self.setToolTip('<p style="white-space:pre-wrap">'
                        + html.escape("Rewritten by a writing style. As you said it "
                                      "(click to copy):\n\n" + shown) + "</p>")
        self._back = QTimer(self)
        self._back.setSingleShot(True)
        self._back.setInterval(FLASH_MS)
        self._back.timeout.connect(lambda: self.setText("as spoken"))
        self.clicked.connect(self._copy)

    def _copy(self) -> None:
        _copy_to_clipboard(self._original)
        self.setText("copied ✓")
        self._back.start()

    def sizeHint(self) -> QSize:
        return QSize(int(QFontMetricsF(self.font()).horizontalAdvance(self.text()) + 0.999), 14)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self._pal.TEXT_2)
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.text())
        p.end()


class _Row(QWidget):
    """One dictation: body text over the meta line, edge to edge so the hover
    band spans the window; a SEPARATOR hairline inset to the text below it
    unless it ends its group. No fill, no rim, no shadow."""

    def __init__(self, entry: dict, separator: bool, pal: T.Palette, parent=None):
        super().__init__(parent)
        self._pal = pal
        self._separator = separator
        self._hover = False
        self._text = text = str(entry.get("text", ""))
        words = int(entry.get("words") or len(text.split()))
        when = flow.relative_time(entry.get("ts"))
        app_name = entry.get("app")
        original = entry.get("original")

        lay = QVBoxLayout(self)
        # 11 + the 19.5 px line box (baseline at 80 %) puts the first baseline
        # where the Mac's 12 + 1.75 pt does; 3 + 14 + 12 below matches its meta gap.
        lay.setContentsMargins(PAD, 11, PAD, 12)
        lay.setSpacing(3)
        body = Text("", T.BODY, T.REGULAR, pal.TEXT_1, wrap=True, selectable=True,
                    align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setText(f'<div style="white-space:pre-wrap; line-height:{LINE_PX}px">'
                     f"{html.escape(text)}</div>")
        body.setContentsMargins(0, 0, 40, 0)      # never runs under the Copy button
        # A word too long for the line can't wrap in a QLabel; without this its
        # width would widen the whole list and push every Copy button off-screen.
        body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(body)

        meta = QWidget()
        meta.setFixedHeight(14)
        meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        ml = QHBoxLayout(meta)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(5)

        def label(s: str, color: QColor = pal.TEXT_3) -> None:
            ml.addWidget(Text(s, T.CAPTION, T.REGULAR, color))

        def dot() -> None:
            label("·", pal.white(0.22))

        if when:
            label(when)
            dot()
        label("1 word" if words == 1 else f"{words} words")
        if app_name:
            dot()
            glyph = app_glyph(app_name)
            if glyph:
                g = _Glyph(glyph, 11, pal.TEXT_3)
                g.setAccessibleName(str(app_name))
                ml.addWidget(g)
            label(str(app_name))
        if not entry.get("delivered", True):
            dot()
            label("clipboard only", pal.white(0.34))
        if isinstance(original, str) and original.strip():
            dot()
            ml.addWidget(_SpokenLink(original, pal))
        ml.addStretch(1)
        lay.addWidget(meta)

        self._copy = _CopyButton(pal, self)
        self._copy.hide()
        self._copy.clicked.connect(self._copy_text)

    def _copy_text(self) -> None:
        _copy_to_clipboard(self._text)
        self._copy.flash()

    def set_hovered(self, on: bool) -> None:
        if on != self._hover:
            self._hover = on
            self._copy.setVisible(on)
            self.update()

    def enterEvent(self, _e):
        self.set_hovered(True)

    def leaveEvent(self, _e):
        self.set_hovered(False)

    def resizeEvent(self, _e):
        self._copy.move(self.width() - 12 - _CopyButton.SIZE, 11)

    def paintEvent(self, _e):
        p = QPainter(self)
        if self._hover:
            p.fillRect(self.rect(), self._pal.ROW_HOVER)
        if self._separator:
            p.fillRect(QRectF(PAD, self.height() - 1, self.width() - PAD, 1), self._pal.SEPARATOR)
        p.end()


def _section_header(title: str, pal: T.Palette) -> QWidget:
    """TODAY / EARLIER: an 11 px medium caption, tracked 0.05 em, 14 above and 6 below."""
    box = QWidget()
    box.setFixedHeight(34)
    lay = QVBoxLayout(box)
    lay.setContentsMargins(PAD, 14, PAD, 6)
    lbl = Text(title.upper(), T.CAPTION, T.MEDIUM, pal.white(0.38))
    f = lbl.font()
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.05 * T.CAPTION)
    lbl.setFont(f)
    lbl.setFixedHeight(14)
    lay.addWidget(lbl)
    return box


class _EmptyState(QWidget):
    """The bare microphone, title and body centred in the list area, shown in
    place of the list when nothing is there or nothing matches."""

    def __init__(self, pal: T.Palette, parent=None):
        super().__init__(parent)
        self.glyph = _Glyph("microphone", 30, pal.white(0.30), self)
        self.title = Text("", T.TITLE, T.SEMIBOLD, pal.white(0.85),
                          align=Qt.AlignmentFlag.AlignCenter, parent=self)
        self.body = Text("", T.SECONDARY, T.REGULAR, pal.TEXT_3, wrap=True,
                         align=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                         parent=self)

    def set_texts(self, title: str, body: str) -> None:
        self.title.setText(title)
        self.body.setText(body)
        self._place()

    def resizeEvent(self, _e):
        self._place()

    def _place(self) -> None:
        w, c = self.width(), self.height() / 2
        self.glyph.move(int(w / 2 - 15), int(c - 50))
        self.title.setGeometry(0, int(c - 5), w, 21)
        # 260 wide like the Mac; as tall as the text needs rather than cutting
        # a third line off when the system font sets wider.
        self.body.setGeometry(int(w / 2 - 130), int(c + 20), 260,
                              max(34, self.body.heightForWidth(260)))


class HistoryWindow(QWidget):

    def __init__(self, shell):
        super().__init__(None)
        self._shell = shell
        self.pal = pal = T.current()
        self._all: list = []
        self._placed = False
        self.setWindowTitle("History — früt Flow")
        self.setWindowIcon(T.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(560, 612)
        self.setMinimumSize(460, 352)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._bar = bar = _Toolbar(pal, self)
        root.addWidget(bar)

        self._scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.viewport().setAutoFillBackground(False)
        scroll.verticalScrollBar().setStyleSheet(f"""
            QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 2px 2px 0; }}
            QScrollBar::handle:vertical {{ background: {css_color(pal.white(0.18))};
                                           border-radius: 4px; min-height: 30px; }}
            QScrollBar::handle:vertical:hover {{ background: {css_color(pal.white(0.30))}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
        """)
        scroll.verticalScrollBar().valueChanged.connect(self._sync_hover)
        doc = QWidget()
        self._list = QVBoxLayout(doc)
        self._list.setContentsMargins(0, 0, 0, PAD)
        self._list.setSpacing(0)
        scroll.setWidget(doc)
        doc.setAutoFillBackground(False)        # setWidget() turned it on
        self._empty = _EmptyState(pal)
        self._stack = QStackedWidget()
        self._stack.addWidget(scroll)
        self._stack.addWidget(self._empty)
        root.addWidget(self._stack, 1)

        # Live typing filters 0.12 s after the last key; Return filters at once.
        self._filter = QTimer(self)
        self._filter.setSingleShot(True)
        self._filter.setInterval(120)
        self._filter.timeout.connect(self._rebuild_from_field)
        search = bar.search.edit
        search.textChanged.connect(lambda _t: self._filter.start())
        search.returnPressed.connect(self._rebuild_from_field)
        bar.transcribe.clicked.connect(lambda: self._open(shell.show_transcribe))
        bar.settings.clicked.connect(lambda: self._open(shell.show_settings))
        shell.bridge.history_changed.connect(self._on_history_changed)
        self._reload()

    # -- window -----------------------------------------------------------------

    def show_and_raise(self) -> None:
        """Re-read history.json and stats.json on every show (as the Mac does),
        bring the window up and put the cursor in the search field."""
        self._reload()
        if not self._placed:
            self._placed = True
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            if screen is not None:
                geo = self.frameGeometry()
                geo.moveCenter(screen.availableGeometry().center())
                self.move(geo.topLeft())
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        self._bar.search.edit.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def showEvent(self, e):
        super().showEvent(e)
        T.apply_dark_title_bar(self, self.pal.is_dark)

    def closeEvent(self, e):
        self._filter.stop()
        self._shell.forget_window("history")
        super().closeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.pal.WINDOW_BG)
        p.end()

    def _open(self, action) -> None:
        try:
            action()
        except Exception as e:  # noqa: BLE001
            print(f"[flow] history: couldn't open that window: {e}", flush=True)

    # -- data -> rows -----------------------------------------------------------

    def _on_history_changed(self) -> None:
        if self.isVisible():
            self._reload()

    def _reload(self) -> None:
        self._all = flow.load_history()
        self._update_stats()
        self._rebuild(self._bar.search.edit.text())

    def _update_stats(self) -> None:
        """Lifetime dictations and time saved, in one quiet line. A failure
        keeps the previous line."""
        try:
            stats = flow.load_usage_stats()
            d = int(stats.get("dictations", 0))
            label = "1 dictation" if d == 1 else f"{d:,} dictations"
            self._bar.stats.set_full_text(f"{label} · {flow.format_saved_hours(stats)} saved")
        except Exception:  # noqa: BLE001
            pass

    def _rebuild_from_field(self) -> None:
        self._filter.stop()
        self._rebuild(self._bar.search.edit.text())

    def _rebuild(self, query: str) -> None:
        """Repopulate the list from self._all, filtered by `query` (a case-
        insensitive substring of the text, the app or the words as spoken)
        and grouped Today / Earlier. At ten entries a full rebuild is instant."""
        while (item := self._list.takeAt(0)) is not None:
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        q = query.strip().lower()
        items = [e for e in self._all
                 if not q or q in str(e.get("text", "")).lower()
                 or q in str(e.get("app") or "").lower()
                 or q in str(e.get("original") or "").lower()]
        if not items:
            if q:
                shown = query.strip()
                if len(shown) > 24:
                    shown = shown[:23].rstrip() + "…"
                self._empty.set_texts("No matches",
                                      f"No dictations match “{shown}”. Try a different search.")
            else:
                self._empty.set_texts("No dictations yet",
                                      "Your dictations will appear here as you use früt Flow.")
            self._stack.setCurrentWidget(self._empty)
            return
        self._stack.setCurrentWidget(self._scroll)
        today = [e for e in items if _is_today(e.get("ts"))]
        earlier = [e for e in items if not _is_today(e.get("ts"))]
        for title, group in (("Today", today), ("Earlier", earlier)):
            if not group:
                continue
            self._list.addWidget(_section_header(title, self.pal))
            for i, e in enumerate(group):
                # Hairlines separate rows; a group doesn't end on one.
                self._list.addWidget(_Row(e, i < len(group) - 1, self.pal))
        self._list.addStretch(1)
        self._scroll.verticalScrollBar().setValue(0)

    def _sync_hover(self) -> None:
        """Scrolling moves rows under a still pointer without any mouse event;
        re-pick the hovered row so the band and Copy follow the pointer, like
        the Mac's visible-rect tracking."""
        vp = self._scroll.viewport()
        pos = QCursor.pos()
        inside = vp.rect().contains(vp.mapFromGlobal(pos))
        for row in self._scroll.widget().findChildren(_Row):
            row.set_hovered(inside and row.isVisible()
                            and row.rect().contains(row.mapFromGlobal(pos)))

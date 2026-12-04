"""The Transcribe Audio File window: drop a recording, get its text.

A one-to-one port of the macOS _TranscribeController (see the Mac reference
renders). Pinned dark whatever the theme, like the Mac window, with three
states in one region inset 16 px:

    empty     a dashed drop zone: the waveform glyph, "Drop an audio file to
              transcribe", the formats line and Choose File…. A failure lands
              here too, in salmon, so the user can retry at once.
    loading   a spinner, Transcribing “name”… and a line of reassurance.
    done      a file card (name, length, word count), the transcript in an
              editable well, Copy, Save… and Transcribe another.

The work is FlowApp._transcribe_path (decoding through audiofile.load, the
already-loaded engine, the cleanup pipeline with the style forced to
verbatim). It runs on a worker thread and its result comes back through a
queued Qt signal, so the window never blocks. One file at a time: Choose,
drops and Transcribe another do nothing while a file runs. Drops are taken
only on the empty state, because a second drop must never replace a
transcript the user has edited.

Windows differences, on purpose:
  * The heading sits at the top of the client area under the native dark
    title bar. On the Mac it shares the line with the traffic lights.
  * The file card also shows the recording's length.
  * The loading line says "on this PC". The Windows engine runs on the CPU,
    so the Mac's "on the GPU" would be wrong.
  * A failed save says so in a dialog. The Mac only logs it.
  * While the speech model is still loading (shell.app is None), the window
    says so and waits. It turns itself on when the app is ready.
"""

from __future__ import annotations

import math
import os
import threading
import wave

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QFontMetricsF, QGuiApplication, QPainter, QPalette,
                           QPen, QTextBlockFormat, QTextCursor, QTextLayout, QTextOption)
from PySide6.QtWidgets import (QDialog, QFileDialog, QFrame, QHBoxLayout, QSizePolicy,
                               QStackedWidget, QTextEdit, QVBoxLayout, QWidget)

from . import theme as T
from .widgets import AccentButton, QuietButton, css_color, text_width

D = T.DARK

# The Mac frame is 560 × 496 with a 28 pt title strip inside it. On Windows
# the native title bar sits outside the client area, so the client loses those
# 28 px and the heading moves into a band of the same height.
WIN_W, WIN_H = 560, 468
MIN_W, MIN_H = 440, 332
PAD = 16
HEADER_H = 28
TOP = HEADER_H + PAD
CARD_H = 54

ERROR_TXT = QColor.fromRgbF(1.0, 0.62, 0.5)        # the Mac's salmon
WELL_FILL = QColor.fromRgbF(0.0, 0.0, 0.0, 0.22)    # the transcript's inset well

# What FFmpeg (PyAV) decodes: the Mac's afconvert list, plus Ogg/Opus, WMA and
# the audio of WebM/MKV video. The drop check and the Open dialog share it.
AUDIO_TYPES = ("wav", "mp3", "m4a", "m4b", "aac", "flac", "ogg", "opus", "wma",
               "aiff", "aif", "aifc", "caf", "amr", "3gp", "mp4", "mov", "webm", "mkv")
OPEN_FILTER = "Audio files (" + " ".join(f"*.{e}" for e in AUDIO_TYPES) + ")"

HEADING = "Transcribe Audio File"
EMPTY_TITLE = "Drop an audio file to transcribe"
EMPTY_SUB = "Voice memos, m4a, mp3, wav, aiff, and more"
ERROR_TITLE = "Couldn’t transcribe that file"
NO_SPEECH = "No speech detected in that file."
LOADING_SUB = "Running on-device on this PC — long files take a little longer."
WAIT_TITLE = "Getting the speech model ready…"
WAIT_SUB = "You can transcribe a file as soon as it’s loaded."
FAIL_TITLE = "früt Flow couldn’t start"
FAIL_SUB = "Choose Restart from its tray menu, then try again."

_last_open_dir = ""
_last_save_dir = ""


def _documents() -> str:
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)


def _set_clipboard(text: str) -> None:
    """Plain text, replacing whatever is there (the Mac's _clip_set). It stays
    on the clipboard: nothing restores the previous contents."""
    QGuiApplication.clipboard().setText(text)


def _local_files(mime) -> list[str]:
    if mime is None or not mime.hasUrls():
        return []
    return [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]


def _dropped_path(mime) -> str | None:
    """The one audio file being dragged, or None. Several files are refused
    outright: transcribing only the first would read as losing the rest."""
    if mime is None or not mime.hasUrls():
        return None
    urls = mime.urls()
    if len(urls) != 1 or not urls[0].isLocalFile():
        return None
    path = urls[0].toLocalFile()
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext not in AUDIO_TYPES or os.path.isdir(path):
        return None
    return path


def _probe_seconds(path: str) -> float | None:
    """The recording's length for the file card, read from the container's
    header (nothing is decoded). None when it can't be told."""
    try:
        import av
        with av.open(path) as c:
            if c.duration:      # in AV_TIME_BASE units (microseconds)
                return float(c.duration) / getattr(av, "time_base", 1_000_000)
            for s in c.streams.audio:
                if s.duration and s.time_base:
                    return float(s.duration * s.time_base)
    except Exception:  # noqa: BLE001  (no PyAV, or it can't tell: try WAV)
        pass
    try:
        with wave.open(path, "rb") as w:
            rate = w.getframerate()
            return w.getnframes() / float(rate) if rate else None
    except Exception:  # noqa: BLE001
        return None


def _clock(seconds: float) -> str:
    s = max(1, int(round(seconds)))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _meta(seconds: float | None, text: str) -> str:
    words = len(text.split())
    meta = f"{words} word{'s' if words != 1 else ''} · transcribed on-device"
    if seconds is not None and seconds > 0:
        meta = f"{_clock(seconds)} · {meta}"
    return meta


# ---- small painted pieces -------------------------------------------------------


class _Line(QWidget):
    """One line of text in a token size and weight, elided to fit (middle for
    file names, like NSLineBreakByTruncatingMiddle)."""

    def __init__(self, text: str, size: int, weight, color: QColor, *,
                 align=Qt.AlignmentFlag.AlignHCenter,
                 elide=Qt.TextElideMode.ElideRight, parent=None):
        super().__init__(parent)
        self._font = T.font(size, weight)
        self._text = text
        self._color = QColor(color)
        self._align = align
        self._elide = elide
        self.setFixedHeight(T.LINE_H[size])
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(text)

    def text(self) -> str:
        return self._text

    def color(self) -> QColor:
        return QColor(self._color)

    def set(self, text: str, color: QColor | None = None) -> None:
        color = QColor(color) if color is not None else self._color
        if text == self._text and color == self._color:
            return
        self._text = text
        self._color = color
        self.setAccessibleName(text)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(int(QFontMetricsF(self._font).horizontalAdvance(self._text)) + 4,
                     self.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, self.height())

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setFont(self._font)
        p.setPen(self._color)
        w = float(self.width())
        shown = QFontMetricsF(self._font).elidedText(self._text, self._elide, w)
        p.drawText(QRectF(0, 0, w, self.height()), self._align | Qt.AlignmentFlag.AlignVCenter,
                   shown)
        p.end()


class _Para(QWidget):
    """Centred wrapping text, at most `max_lines` lines with the last one
    truncated, inset `inset` px from both sides (the empty state's subtitle,
    which carries the error message after a failure). The drop zone sizes it
    with heightForWidth()."""

    def __init__(self, text: str, size: int, color: QColor, *, inset: int = 0,
                 max_lines: int = 3, parent=None):
        super().__init__(parent)
        self._font = T.font(size, T.REGULAR)
        self._lh = T.LINE_H[size]
        self._text = text
        self._color = QColor(color)
        self._inset = inset
        self._max = max_lines
        self.setAccessibleName(text)

    def text(self) -> str:
        return self._text

    def color(self) -> QColor:
        return QColor(self._color)

    def set(self, text: str, color: QColor | None = None) -> None:
        color = QColor(color) if color is not None else self._color
        if text == self._text and color == self._color:
            return
        self._text = text
        self._color = color
        self.setAccessibleName(text)
        self.update()

    def _avail(self, width: float) -> float:
        return max(20.0, width - 2 * self._inset - 4)

    def lines(self, width: float) -> list[str]:
        avail = self._avail(width)
        layout = QTextLayout(self._text, self._font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(opt)
        spans = []
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(avail)
            spans.append((line.textStart(), line.textLength()))
        layout.endLayout()
        u16 = self._text.encode("utf-16-le")    # QTextLayout counts UTF-16 units

        def seg(start, end=None):
            raw = u16[2 * start:] if end is None else u16[2 * start:2 * end]
            return raw.decode("utf-16-le", "ignore")

        out = [seg(s, s + n).strip() for s, n in spans]
        if len(out) > self._max:
            rest = seg(spans[self._max - 1][0]).strip().replace("\n", " ")
            last = QFontMetricsF(self._font).elidedText(rest, Qt.TextElideMode.ElideRight, avail)
            out = out[:self._max - 1] + [last]
        return out or [""]

    def heightForWidth(self, width: int) -> int:
        return len(self.lines(width)) * self._lh

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setFont(self._font)
        p.setPen(self._color)
        avail = self._avail(self.width())
        x = (self.width() - avail) / 2
        for i, s in enumerate(self.lines(self.width())):
            p.drawText(QRectF(x, i * self._lh, avail, self._lh),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, s)
        p.end()


class _Glyph(QWidget):
    def __init__(self, name: str, size: int, color: QColor, parent=None):
        super().__init__(parent)
        self._name, self._size, self._color = name, size, QColor(color)
        self.setFixedSize(size, size)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.drawPixmap(QPointF(0, 0),
                     T.glyph(self._name, self._size, self._color, self.devicePixelRatioF()))
        p.end()


class _DropZone(QWidget):
    """The empty state: a dashed rounded rectangle (white 0.18, 4 on 3 off),
    lime-tinted while an acceptable file is dragged over the window, around a
    column centred in it — glyph · 14 · title · 2 · subtitle · 20 · button
    (the Mac's _fit_empty_sub, refitted on every resize and copy change)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hot = False
        self.glyph = _Glyph("waveform", 30, D.white(0.34), self)
        self.title = _Line(EMPTY_TITLE, T.TITLE, T.SEMIBOLD, D.white(0.85), parent=self)
        self.sub = _Para(EMPTY_SUB, T.SECONDARY, D.TEXT_3, inset=40, max_lines=3, parent=self)
        self.button = AccentButton("Choose File…", D, parent=self)
        self.button.setFixedSize(math.ceil(text_width("Choose File…", T.BODY, T.MEDIUM)) + 32, 28)

    def set_copy(self, title: str, title_color: QColor, sub: str, sub_color: QColor) -> None:
        self.title.set(title, title_color)
        self.sub.set(sub, sub_color)
        self.relayout()

    def relayout(self) -> None:
        w, h = self.width(), self.height()
        sub_h = self.sub.heightForWidth(w)
        total = 30 + 14 + T.LINE_H[T.TITLE] + 2 + sub_h + 20 + 28
        y = (h - total) - int(round((h - total) / 2))
        self.glyph.move((w - 30) // 2, y)
        y += 30 + 14
        self.title.setGeometry(0, y, w, T.LINE_H[T.TITLE])
        y += T.LINE_H[T.TITLE] + 2
        self.sub.setGeometry(0, y, w, sub_h)
        y += sub_h + 20
        self.button.move((w - self.button.width()) // 2, y)

    def resizeEvent(self, _e):
        self.relayout()

    def is_hot(self) -> bool:
        return self._hot

    def set_hot(self, on: bool) -> None:
        if bool(on) != self._hot:
            self._hot = bool(on)
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._hot:
            fill = QColor(T.ACCENT)
            fill.setAlphaF(0.05)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(r, T.R_CONTAINER, T.R_CONTAINER)
            stroke = QColor(T.ACCENT)
            stroke.setAlphaF(0.5)
        else:
            stroke = D.white(0.18)
        pen = QPen(stroke, 1.0)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setDashPattern([4.0, 3.0])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, T.R_CONTAINER, T.R_CONTAINER)
        p.end()


class _Spinner(QWidget):
    """The Mac's spinning NSProgressIndicator: eight rounded spokes, the
    brightest stepping clockwise once a second with a fading tail."""

    SPOKES = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self._step = 0
        self._timer = QTimer(self)
        self._timer.setInterval(125)
        self._timer.timeout.connect(self._advance)

    def is_spinning(self) -> bool:
        return self._timer.isActive()

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _advance(self) -> None:
        self._step = (self._step + 1) % self.SPOKES
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(16, 16)
        for i in range(self.SPOKES):
            age = (self._step - i) % self.SPOKES          # 0 is the head
            pen = QPen(D.white(0.31 - 0.04 * age), 3.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.save()
            p.rotate(i * 360.0 / self.SPOKES)
            p.drawLine(QPointF(0, -7.5), QPointF(0, -14.5))
            p.restore()
        p.end()


class _LoadingView(QWidget):
    """Spinner, title and subtitle as one 88 px column whose middle sits 16 px
    above the region's (the Mac's frames: spinner · 15 · title · 7 · line)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.spinner = _Spinner(self)
        self.title = _Line("Transcribing…", T.TITLE, T.SEMIBOLD, D.white(0.85),
                           elide=Qt.TextElideMode.ElideMiddle, parent=self)
        self.sub = _Line(LOADING_SUB, T.SECONDARY, T.REGULAR, D.TEXT_3, parent=self)

    def set_name(self, name: str) -> None:
        self.title.set(f"Transcribing “{name}”…")

    def resizeEvent(self, _e):
        w, h = self.width(), self.height()
        top = int(round(h / 2 - 60))
        self.spinner.move(int(round(w / 2 - 16)), top)
        self.title.setGeometry(0, top + 47, w, T.LINE_H[T.TITLE])
        self.sub.setGeometry(0, top + 73, w, T.LINE_H[T.SECONDARY])


class _FileCard(QWidget):
    """G.card: the file's glyph, its name (13 Medium, middle-truncated) and a
    caption line with its length and word count."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(CARD_H)
        self._name = ""
        self._meta = ""

    def info(self) -> tuple[str, str]:
        return self._name, self._meta

    def set_info(self, name: str, meta: str) -> None:
        self._name, self._meta = name, meta
        self.setAccessibleName(f"{name}, {meta}")
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTAINER, D.CARD_FILL, D.RIM)
        p.drawPixmap(QPointF(14, (CARD_H - 20) / 2),
                     T.glyph("file-audio-fill", 20, D.ICON, self.devicePixelRatioF()))
        x = 46.0
        w = max(10.0, self.width() - x - 12)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        f = T.font(T.BODY, T.MEDIUM)
        p.setFont(f)
        p.setPen(D.TEXT_1)
        p.drawText(QRectF(x, 11, w, 16), left,
                   QFontMetricsF(f).elidedText(self._name, Qt.TextElideMode.ElideMiddle, w))
        f = T.font(T.CAPTION, T.REGULAR)
        p.setFont(f)
        p.setPen(D.TEXT_3)
        p.drawText(QRectF(x, CARD_H - 11 - 14, w, 14), left,
                   QFontMetricsF(f).elidedText(self._meta, Qt.TextElideMode.ElideRight, w))
        p.end()


class _TranscriptView(QTextEdit):
    """The transcript: plain text, editable like the Mac's NSTextView (Copy
    and Save… take what is in it, edits included), 13 px with 3.5 px between
    lines, on a transparent background inside the well."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFont(T.font(T.BODY, T.REGULAR))
        self.document().setDefaultFont(T.font(T.BODY, T.REGULAR))
        self.document().setDocumentMargin(4)
        # Room on the right so the text keeps the Mac's 17 px inset there too;
        # a scroll bar, when one is needed, sits just outside it.
        self.setViewportMargins(0, 0, 9, 0)
        self.viewport().setAutoFillBackground(False)
        self.setAccessibleName("Transcript")
        self.setStyleSheet(f"""
            QTextEdit {{
                background: transparent; border: none; color: {css_color(D.TEXT_1)};
                selection-background-color: {css_color(D.white(0.20))};
                selection-color: {css_color(D.TEXT_1)};
            }}
            QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 0 4px 0; }}
            QScrollBar::handle:vertical {{
                background: {css_color(D.white(0.22))}; border-radius: 4px; min-height: 28px;
            }}
            QScrollBar::handle:vertical:hover {{ background: {css_color(D.white(0.32))}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0; border: none; background: none;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
        """)

    def set_transcript(self, text: str) -> None:
        self.setPlainText(text)
        cur = QTextCursor(self.document())
        cur.select(QTextCursor.SelectionType.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(3.5, QTextBlockFormat.LineHeightTypes.LineDistanceHeight.value)
        cur.mergeBlockFormat(fmt)
        self.document().clearUndoRedoStacks()      # Ctrl+Z must not undo the spacing
        self.moveCursor(QTextCursor.MoveOperation.Start)
        self.verticalScrollBar().setValue(0)

    # A file dragged over the transcript is not text to insert; the window
    # takes files only on its empty state.

    def canInsertFromMimeData(self, source) -> bool:
        if _local_files(source):
            return False
        return super().canInsertFromMimeData(source)

    def dragEnterEvent(self, e):
        if _local_files(e.mimeData()):
            e.ignore()
            return
        super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if _local_files(e.mimeData()):
            e.ignore()
            return
        super().dragMoveEvent(e)

    def dropEvent(self, e):
        if _local_files(e.mimeData()):
            e.ignore()
            return
        super().dropEvent(e)


class _Well(QWidget):
    """The transcript's inset well: black 0.22, radius 10. The text starts
    17 px from the left and 12 px from the top, as on the Mac."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(13, 8, 4, 8)
        self.text = _TranscriptView()
        lay.addWidget(self.text)

    def paintEvent(self, _e):
        p = QPainter(self)
        T.fill_round(p, QRectF(self.rect()), T.R_CONTAINER, WELL_FILL)
        p.end()


class _Relay(QObject):
    """Carries a finished job from the worker thread to the GUI thread."""
    finished = Signal(int, object, object, object)     # job, text, error, seconds


# ---- the window -------------------------------------------------------------------


class TranscribeWindow(QWidget):

    STATES = ("empty", "loading", "done")

    def __init__(self, shell):
        super().__init__(None)
        self._shell = shell
        self._state = "empty"
        self._busy = False
        self._job = 0
        self._path: str | None = None
        self._name = ""
        self._error = False
        self._placed = False
        self._dressed = False
        self.setWindowTitle("Transcribe Audio File — früt Flow")
        self.setWindowIcon(T.app_icon())
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, D.WINDOW_BG)
        self.setPalette(pal)
        self.setAcceptDrops(True)        # the whole window is the drop target
        self.resize(WIN_W, WIN_H)
        self.setMinimumSize(MIN_W, MIN_H)
        self._relay = _Relay(self)
        self._relay.finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)
        self._build()
        self._poll = QTimer(self)
        self._poll.setInterval(500)
        self._poll.timeout.connect(self._sync_ready)
        self._watch_startup()
        self._show_state("empty")

    # -- build ----------------------------------------------------------------------

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(PAD, TOP, PAD, PAD)
        root.setSpacing(0)
        self._stack = QStackedWidget()
        root.addWidget(self._stack)
        self._stack.addWidget(self._build_empty())
        self._loading = _LoadingView()
        self._stack.addWidget(self._loading)
        self._stack.addWidget(self._build_done())

    def _build_empty(self) -> QWidget:
        zone = self._zone = _DropZone()
        self._empty_title = zone.title
        self._empty_sub = zone.sub
        self._choose = zone.button
        self._choose.clicked.connect(self.choose_file)
        return zone

    def _build_done(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self._card = _FileCard()
        col.addWidget(self._card)
        col.addSpacing(12)
        self._well = _Well()
        self._text = self._well.text
        col.addWidget(self._well, 1)
        col.addSpacing(PAD)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        # Widths as the Mac sizes them: the title measured at 13 Medium (with
        # its thin space when there's a glyph) + 32, + 17 more for the glyph.
        self._copy_btn = AccentButton("Copy", D, glyph="copy")
        self._copy_btn.setFixedSize(math.ceil(text_width(" Copy", T.BODY, T.MEDIUM)) + 49, 28)
        self._copy_btn.clicked.connect(self.copy_text)
        self._save_btn = QuietButton("Save…", D, glyph="tray-arrow-down")
        self._save_btn.setFixedSize(math.ceil(text_width(" Save…", T.BODY, T.MEDIUM)) + 49, 28)
        self._save_btn.clicked.connect(self.save_text)
        self._another_btn = QuietButton("Transcribe another", D)
        self._another_btn.setFixedSize(
            math.ceil(text_width("Transcribe another", T.BODY, T.MEDIUM)) + 32, 28)
        self._another_btn.clicked.connect(self.reset_to_empty)
        row.addWidget(self._copy_btn)
        row.addSpacing(8)
        row.addWidget(self._save_btn)
        row.addStretch(1)
        row.addWidget(self._another_btn)
        col.addLayout(row)
        return page

    # -- the speech model may still be loading ------------------------------------------

    def _watch_startup(self) -> None:
        bridge = getattr(self._shell, "bridge", None)
        for name in ("ready", "failed", "setup"):
            sig = getattr(bridge, name, None)
            if sig is not None:
                try:
                    sig.connect(self._sync_ready)
                except Exception:  # noqa: BLE001
                    pass

    def is_ready(self) -> bool:
        return getattr(self._shell, "app", None) is not None

    def _waiting_copy(self) -> tuple[str, QColor, str, QColor]:
        if getattr(self._shell, "error", ""):
            return FAIL_TITLE, ERROR_TXT, FAIL_SUB, D.white(0.62)
        # The shell's setup line while it fetches a model ("Downloading the
        # speech model 42%"), else a plain promise.
        label = (getattr(self._shell, "setup_label", "") or "").strip()
        sub = label if label.startswith("Downloading") else WAIT_SUB
        return WAIT_TITLE, D.white(0.85), sub, D.TEXT_3

    def _sync_ready(self, *_args) -> None:
        """Enable Choose File… once the app is up; until then the empty state
        says what it is waiting for. Driven by the shell's startup signals
        and, as a safety net, a half-second poll."""
        ready = self.is_ready()
        self._choose.setEnabled(ready and not self._busy)
        if self._state == "empty" and not self._error:
            if ready:
                self._zone.set_copy(EMPTY_TITLE, D.white(0.85), EMPTY_SUB, D.TEXT_3)
            else:
                self._zone.set_copy(*self._waiting_copy())
        if ready:
            self._poll.stop()
        elif not self._poll.isActive():
            self._poll.start()

    # -- state ---------------------------------------------------------------------------

    def state(self) -> str:
        return self._state

    def is_busy(self) -> bool:
        return self._busy

    def _show_state(self, state: str) -> None:
        self._state = state
        self._stack.setCurrentIndex(self.STATES.index(state))
        if state == "loading" and self.isVisible():
            self._loading.spinner.start()
        elif state != "loading":
            self._loading.spinner.stop()
        if state != "empty":
            self._zone.set_hot(False)
        self._sync_ready()

    def _set_highlight(self, on: bool) -> None:
        self._zone.set_hot(bool(on) and self._state == "empty")

    def _reset_empty_copy(self) -> None:
        self._error = False
        self._zone.set_copy(EMPTY_TITLE, D.white(0.85), EMPTY_SUB, D.TEXT_3)

    def _flash_error(self, message: str) -> None:
        """A failure lands in the drop zone (salmon title, the reason under it),
        where Choose File… is right there for another go."""
        self._error = True
        self._zone.set_copy(ERROR_TITLE, ERROR_TXT, str(message), D.white(0.62))
        print(f"[flow] transcribe: {message}", flush=True)

    def show_result(self, name: str, seconds: float | None, text: str) -> None:
        """The done state: the file card and the transcript."""
        self._name = name or ""
        self._card.set_info(self._name, _meta(seconds, text))
        self._text.set_transcript(text)
        self._show_state("done")

    # -- running a file ---------------------------------------------------------------

    def transcribe_file(self, path: str) -> bool:
        """Start transcribing `path` (Choose File… and drops land here). Returns
        False, and changes nothing, while a file is already running or the
        speech model hasn't loaded yet."""
        app = getattr(self._shell, "app", None)
        if self._busy or app is None or not path:
            return False
        path = os.path.normpath(path)
        self._busy = True
        self._job += 1
        job = self._job
        self._path = path
        self._name = name = os.path.basename(path)
        self._reset_empty_copy()
        self._loading.set_name(name)
        self._show_state("loading")
        relay = self._relay

        def run():
            try:
                text, err = app._transcribe_path(path)
            except Exception as e:  # noqa: BLE001
                text, err = None, f"Transcription failed: {e}"
            seconds = _probe_seconds(path) if (text and not err) else None
            try:
                relay.finished.emit(job, text, err, seconds)
            except RuntimeError:     # the window is gone; nobody to tell
                pass

        threading.Thread(target=run, name="frutflow-transcribe-file", daemon=True).start()
        return True

    def _on_finished(self, job: int, text, err, seconds) -> None:
        if job != self._job:
            return
        self._busy = False
        if err:
            self._show_state("empty")
            self._flash_error(str(err))
        elif not text or not str(text).strip():
            self._show_state("empty")
            self._flash_error(NO_SPEECH)
        else:
            self.show_result(self._name, seconds, str(text))

    # -- actions -------------------------------------------------------------------------

    def choose_file(self) -> None:
        global _last_open_dir
        if self._busy or not self.is_ready():
            return
        path, _f = QFileDialog.getOpenFileName(self, "Choose an audio file to transcribe",
                                               _last_open_dir or _documents(), OPEN_FILTER)
        if path:
            _last_open_dir = os.path.dirname(path)
            self.transcribe_file(path)

    def reset_to_empty(self) -> None:
        """Transcribe another: back to the drop zone. Like the Mac, it doesn't
        ask first, even if the transcript was edited."""
        if self._busy:
            return
        self._path = None
        self._name = ""
        self._text.clear()
        self._set_highlight(False)
        self._show_state("empty")

    def transcript(self) -> str:
        return self._text.toPlainText()

    def copy_text(self) -> None:
        """The transcript as it is now (edits included), untrimmed, as plain
        text. No toast and no "Copied" title, like the Mac."""
        s = self._text.toPlainText()
        if s and s.strip():
            _set_clipboard(s)

    def default_save_name(self) -> str:
        stem = os.path.splitext(self._name)[0] if self._name else ""
        return f"{stem} — transcript.txt" if stem else "transcription.txt"

    def save_text(self) -> None:
        """Save… as UTF-8 text named after the recording: "Voice Memo 12.m4a"
        → "Voice Memo 12 — transcript.txt"."""
        global _last_save_dir
        s = self._text.toPlainText()
        if not s or not s.strip():
            return
        folder = (_last_save_dir or (os.path.dirname(self._path) if self._path else "")
                  or _documents())
        dlg = QFileDialog(self, "Save Transcript", folder, "Text files (*.txt)")
        dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dlg.setFileMode(QFileDialog.FileMode.AnyFile)
        dlg.setDefaultSuffix("txt")
        dlg.selectFile(self.default_save_name())
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selectedFiles():
            return
        path = dlg.selectedFiles()[0]
        _last_save_dir = os.path.dirname(path)
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(str(s))
        except OSError as e:
            print(f"[flow] transcribe: couldn't save: {e}", flush=True)
            from .dialogs import inform
            inform("Couldn’t save the transcript", str(e), self)

    # -- drag and drop (anywhere in the window, empty state only) ------------------------

    def can_accept_drop(self, mime) -> bool:
        return (not self._busy and self._state == "empty" and self.is_ready()
                and _dropped_path(mime) is not None)

    def dragEnterEvent(self, e):
        if self.can_accept_drop(e.mimeData()):
            e.setDropAction(Qt.DropAction.CopyAction)   # never let Explorer move the file
            e.accept()
            self._set_highlight(True)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self.can_accept_drop(e.mimeData()):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragLeaveEvent(self, _e):
        self._set_highlight(False)

    def dropEvent(self, e):
        self._set_highlight(False)
        if not self.can_accept_drop(e.mimeData()):
            e.ignore()
            return
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        self.transcribe_file(_dropped_path(e.mimeData()))

    # -- window ----------------------------------------------------------------------------

    def show_and_raise(self) -> None:
        if not self._placed:
            self._placed = True
            self._center()
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _center(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        g = screen.availableGeometry()
        # move() places the frame; allow ~32 px for the native title bar.
        self.move(g.x() + max(0, (g.width() - self.width()) // 2),
                  g.y() + max(0, (g.height() - self.height() - 32) // 2))

    def showEvent(self, e):
        super().showEvent(e)
        if not self._dressed:
            self._dressed = True
            T.apply_dark_title_bar(self, True)      # pinned dark, like the Mac
        if self._state == "loading":
            self._loading.spinner.start()

    def hideEvent(self, e):
        self._loading.spinner.stop()
        super().hideEvent(e)

    def closeEvent(self, e):
        self._set_highlight(False)
        # Like the Mac, a running job or a finished transcript survives closing:
        # the shell keeps this window and the next open shows it again. An idle
        # window is let go, and the next open builds a fresh one. The shell
        # drops its reference after this event returns, never during it.
        if not self._busy and self._state != "done":
            self._poll.stop()
            shell = self._shell
            QTimer.singleShot(0, lambda: shell.forget_window("transcribe"))
        super().closeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), D.WINDOW_BG)
        p.fillRect(QRectF(0, HEADER_H - 1, self.width(), 1), D.DIVIDER)
        p.setFont(T.font(T.BODY, T.SEMIBOLD))
        p.setPen(D.white(0.85))
        p.drawText(QRectF(PAD, 6, self.width() - 2 * PAD, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, HEADING)
        p.end()

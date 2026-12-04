"""Small themed dialogs: Teach a Word, and a yes/no confirmation.

The macOS build asks Teach a Word's four questions one NSAlert (or osascript
dialog) at a time. On Windows they sit in one dialog — the same four fields,
the same limits, the same add_correction() call and the same confirmation —
because one form is how Windows apps ask for four related values.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget)

import flow

from . import theme as T
from .widgets import AccentButton, Backdrop, QuietButton, Text, css_color


def _field_css(pal: T.Palette) -> str:
    return f"""
        QLineEdit {{
            background: {pal.css('CONTROL_FILL')}; color: {css_color(pal.TEXT_1)};
            border: 1px solid {pal.css('RIM')}; border-radius: {T.R_CONTROL}px;
            padding: 5px 8px; selection-background-color: {css_color(T.ACCENT)};
            selection-color: {css_color(T.INK)};
        }}
        QLineEdit:focus {{ border: 1px solid {css_color(T.ACCENT)}; }}
    """


class _ThemedDialog(QDialog):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.pal = T.current()
        self.setWindowTitle(title)
        self.setWindowIcon(T.app_icon())
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        back = Backdrop(self.pal, self)
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.addWidget(back)
        self.body = QVBoxLayout(back)
        self.body.setContentsMargins(24, 22, 24, 20)
        self.body.setSpacing(10)

    def showEvent(self, e):
        super().showEvent(e)
        T.apply_dark_title_bar(self, self.pal.is_dark)

    def buttons(self, primary: str, secondary: str = "Cancel") -> tuple:
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QuietButton(secondary, self.pal)
        ok = AccentButton(primary, self.pal)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        ok.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(ok)
        self.body.addSpacing(6)
        self.body.addLayout(row)
        return ok, cancel


class TeachWordDialog(_ThemedDialog):
    """Teach früt Flow a fix: what it typed, what it should type, and
    (optionally) the context and the app where the fix matters."""

    def __init__(self, parent=None, *, heard: str = "", correct: str = "",
                 context: str = "", app: str = "", editing: bool = False):
        super().__init__("Teach früt Flow", parent)
        pal = self.pal
        self.setMinimumWidth(420)
        self.body.addWidget(Text("Edit correction" if editing else "Teach früt Flow a fix",
                                 T.TITLE, T.SEMIBOLD, pal.TEXT_1))
        self.body.addWidget(Text("früt Flow will type the correct spelling from your "
                                 "next dictation on.", T.SECONDARY, T.REGULAR,
                                 pal.TEXT_2, wrap=True))
        self.body.addSpacing(4)
        self.heard = self._field("What did it type wrong?", heard, "the word it got wrong", 160)
        self.correct = self._field("What should it have typed?", correct, "the right spelling", 160)
        self.context = self._field("Context (optional)", context,
                                   "a sentence or situation where this fix matters", 300)
        self.app = self._field("App (optional)", app, "leave blank to use it everywhere", 80)
        self.ok, _ = self.buttons("Save")
        self.ok.setEnabled(bool(heard.strip() and correct.strip()))
        for f in (self.heard, self.correct):
            f.textChanged.connect(self._validate)
        self.heard.setFocus()

    def _field(self, label: str, value: str, placeholder: str, max_len: int) -> QLineEdit:
        pal = self.pal
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        col.addWidget(Text(label, T.SECONDARY, T.MEDIUM, pal.TEXT_2))
        edit = QLineEdit(value)
        edit.setPlaceholderText(placeholder)
        edit.setMaxLength(max_len)
        edit.setFont(T.font(T.BODY, T.REGULAR))
        edit.setStyleSheet(_field_css(pal))
        col.addWidget(edit)
        self.body.addWidget(box)
        return edit

    def _validate(self) -> None:
        h, c = self.heard.text().strip(), self.correct.text().strip()
        self.ok.setEnabled(bool(h and c and h != c))

    def values(self) -> tuple[str, str, str, str]:
        return (self.heard.text().strip(), self.correct.text().strip(),
                self.context.text().strip(), self.app.text().strip())


class MessageDialog(_ThemedDialog):
    def __init__(self, title: str, message: str, primary: str = "OK",
                 secondary: str | None = None, parent=None, *, detail: str = ""):
        super().__init__("früt Flow", parent)
        pal = self.pal
        self.setMinimumWidth(380)
        self.body.addWidget(Text(title, T.TITLE, T.SEMIBOLD, pal.TEXT_1, wrap=True))
        if message:
            self.body.addWidget(Text(message, T.BODY, T.REGULAR, pal.TEXT_2, wrap=True))
        if detail:
            self.body.addWidget(Text(detail, T.SECONDARY, T.REGULAR, pal.TEXT_3, wrap=True,
                                     selectable=True))
        if secondary:
            self.buttons(primary, secondary)
        else:
            row = QHBoxLayout()
            row.addStretch(1)
            ok = AccentButton(primary, pal)
            ok.clicked.connect(self.accept)
            ok.setDefault(True)
            row.addWidget(ok)
            self.body.addSpacing(6)
            self.body.addLayout(row)


def confirm(title: str, message: str, primary: str, parent=None) -> bool:
    return MessageDialog(title, message, primary, "Cancel", parent).exec() == QDialog.DialogCode.Accepted


def inform(title: str, message: str, parent=None, primary: str = "OK") -> None:
    MessageDialog(title, message, primary, None, parent).exec()


def teach_word(parent=None, app_hint: str = "") -> bool:
    """The whole Teach a Word flow; True when a correction was saved."""
    dlg = TeachWordDialog(parent, app=app_hint)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    heard, correct, context, app = dlg.values()
    try:
        flow.add_correction(heard, correct, context=context, app=app)
    except Exception as e:  # noqa: BLE001
        print(f"[flow] teach-a-word failed: {e}", flush=True)
        inform("Couldn't save that fix", str(e), parent)
        return False
    inform("Saved", f'früt Flow will now type "{correct}" instead of "{heard}" '
           "from your next dictation on.", parent, primary="Great")
    return True

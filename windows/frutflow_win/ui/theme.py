"""The früt Flow look, for Qt: the macOS build's design tokens, one to one.

flow.py's _glass() holds the rules — one type family, five sizes, three
weights, two radii, one palette; lime only for recording, the one primary
action per screen, a switched-on setting and the on-device shield; everything
else white (or black) at an alpha. This module is that table for Qt, plus the
few painting helpers every screen uses, so no screen invents its own colours.

Sizes are logical pixels (1 macOS point = 1 Qt device-independent pixel).
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPixmap

# ---- type -----------------------------------------------------------------

CAPTION, SECONDARY, BODY, TITLE, DISPLAY = 11, 12, 13, 15, 22
REGULAR, MEDIUM, SEMIBOLD = QFont.Weight.Normal, QFont.Weight.Medium, QFont.Weight.DemiBold
LINE_H = {11: 14, 12: 15, 13: 16, 15: 19, 22: 26}

if sys.platform == "win32":
    FAMILIES = ["Segoe UI Variable Text", "Segoe UI"]
elif sys.platform == "darwin":   # previews rendered on the Mac
    FAMILIES = [".AppleSystemUIFont", "Helvetica Neue"]
else:
    FAMILIES = ["Noto Sans", "DejaVu Sans"]

_FONTS: dict = {}


def font(size: int = BODY, weight=REGULAR, *, tabular: bool = False) -> QFont:
    key = (size, weight, tabular)
    f = _FONTS.get(key)
    if f is None:
        f = QFont()
        f.setFamilies(FAMILIES)
        f.setPixelSize(int(size))
        f.setWeight(weight)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        if tabular:
            try:
                f.setFeature(QFont.Tag("tnum"), 1)
            except Exception:  # noqa: BLE001  Qt < 6.7: Segoe digits are tabular anyway
                pass
        _FONTS[key] = f
    return QFont(f)


# ---- radii ----------------------------------------------------------------

R_CONTROL, R_CONTAINER = 6, 10

# ---- colour ---------------------------------------------------------------


def _rgba(r, g, b, a=1.0) -> QColor:
    c = QColor()
    c.setRgbF(r, g, b, a)
    return c


ACCENT = _rgba(0.788, 0.925, 0.431)          # #c9ec6e — the früt lime (a fill)
INK = _rgba(0.078, 0.090, 0.043)             # #14170b — text on ACCENT
AMBER = _rgba(1.0, 0.78, 0.35)               # transcribing dot
RED = _rgba(1.0, 0.45, 0.40)                 # needs-attention dot
RED_HOVER = _rgba(1.0, 0.353, 0.314, 0.16)   # Quit row hover

# token: (dark, light) — dark is the design's literal; light its twin.
_PALETTE = {
    "WINDOW_BG": ((0.118, 0.118, 0.125, 1.0), (0.962, 0.962, 0.968, 1.0)),
    "TEXT_1": ((1, 1, 1, 0.92), (0, 0, 0, 0.85)),
    "TEXT_2": ((1, 1, 1, 0.55), (0, 0, 0, 0.60)),
    "TEXT_3": ((1, 1, 1, 0.42), (0, 0, 0, 0.50)),
    "TEXT_4": ((1, 1, 1, 0.30), (0, 0, 0, 0.36)),
    "ICON_ACTIVE": ((1, 1, 1, 0.75), (0, 0, 0, 0.72)),
    "ICON": ((1, 1, 1, 0.55), (0, 0, 0, 0.55)),
    "ICON_QUIET": ((1, 1, 1, 0.40), (0, 0, 0, 0.42)),
    "SIDEBAR_FILL": ((1, 1, 1, 0.035), (0, 0, 0, 0.030)),
    "CARD_FILL": ((1, 1, 1, 0.045), (0, 0, 0, 0.030)),
    "TOOLBAR_FILL": ((1, 1, 1, 0.03), (0, 0, 0, 0.025)),
    "ROW_HOVER": ((1, 1, 1, 0.04), (0, 0, 0, 0.035)),
    "HOVER_FILL": ((1, 1, 1, 0.08), (0, 0, 0, 0.06)),
    "SELECTED_FILL": ((1, 1, 1, 0.10), (0, 0, 0, 0.08)),
    "CONTROL_FILL": ((1, 1, 1, 0.07), (0, 0, 0, 0.05)),
    "SEPARATOR": ((1, 1, 1, 0.06), (0, 0, 0, 0.08)),
    "DIVIDER": ((1, 1, 1, 0.07), (0, 0, 0, 0.10)),
    "RIM": ((1, 1, 1, 0.06), (0, 0, 0, 0.10)),
    "ACCENT_TXT": ((0.788, 0.925, 0.431, 1.0), (0.34, 0.52, 0.10, 1.0)),
}


class Palette:
    """The tokens resolved for one theme. `dark` is a fixed instance for the
    surfaces pinned dark whatever the theme (popover, HUD, Transcribe)."""

    def __init__(self, dark_mode: bool):
        self.is_dark = dark_mode
        for name, (d, l) in _PALETTE.items():
            setattr(self, name, _rgba(*(d if dark_mode else l)))

    def white(self, alpha: float) -> QColor:
        """One-off text/glyph colour: white at `alpha` (dark), black a touch
        stronger (light) — G.white()."""
        if self.is_dark:
            return _rgba(1, 1, 1, alpha)
        return _rgba(0, 0, 0, min(0.88, alpha + 0.08))

    def css(self, token_or_color) -> str:
        c = getattr(self, token_or_color) if isinstance(token_or_color, str) else token_or_color
        return f"rgba({c.red()},{c.green()},{c.blue()},{c.alphaF():.3f})"


DARK = Palette(True)
LIGHT = Palette(False)

_pref = "dark"


def system_is_dark() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return True


def taskbar_is_dark() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "SystemUsesLightTheme")[0] == 0
    except OSError:
        return True


def set_preference(pref: str) -> None:
    global _pref
    _pref = pref if pref in ("system", "light", "dark") else "dark"


def preference() -> str:
    return _pref


def current() -> Palette:
    """The palette for themed windows (Settings, History, Onboarding)."""
    if _pref == "light":
        return LIGHT
    if _pref == "system":
        return DARK if system_is_dark() else LIGHT
    return DARK


# ---- icons ------------------------------------------------------------------


def assets_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "assets"
    return Path(__file__).resolve().parents[3] / "frutflow" / "assets"


def data_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "data"
    return Path(__file__).resolve().parents[2] / "data"


_MASKS: dict = {}
_TINTED: dict = {}


def _mask(name: str) -> QImage | None:
    img = _MASKS.get(name)
    if img is None:
        path = assets_dir() / "phosphor" / f"{name}.png"
        img = QImage(str(path)) if path.is_file() else QImage()
        _MASKS[name] = img
    return None if img.isNull() else img


def glyph(name: str, size: int, color: QColor, dpr: float = 2.0) -> QPixmap:
    """A Phosphor glyph (bundled white template PNG) tinted `color`, like an
    SF Symbol's contentTintColor. Falls back to drawn shapes for the few
    glyphs the Mac takes from SF Symbols."""
    key = (name, size, color.rgba(), dpr)
    pm = _TINTED.get(key)
    if pm is not None:
        return pm
    px = max(1, int(round(size * dpr)))
    out = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    m = _mask(name)
    if m is not None:
        p.drawImage(QRectF(0, 0, px, px), m)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(out.rect(), color)
    else:
        _draw_fallback(p, name, px, color)
    p.end()
    pm = QPixmap.fromImage(out)
    pm.setDevicePixelRatio(dpr)
    _TINTED[key] = pm
    return pm


def _draw_fallback(p: QPainter, name: str, px: int, color: QColor) -> None:
    from PySide6.QtGui import QPen
    pen = QPen(color, max(1.0, px * 0.09))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    if name == "magnifying-glass":
        r = px * 0.30
        c = px * 0.42
        p.drawEllipse(QRectF(c - r, c - r, 2 * r, 2 * r))
        p.drawLine(int(c + r * 0.72), int(c + r * 0.72), int(px * 0.86), int(px * 0.86))
    else:
        p.drawEllipse(QRectF(px * 0.2, px * 0.2, px * 0.6, px * 0.6))


def icon(name: str, size: int, color: QColor) -> QIcon:
    return QIcon(glyph(name, size, color))


_APP_ICON = None


def app_icon() -> QIcon:
    global _APP_ICON
    if _APP_ICON is None:
        ico = data_dir() / "frutflow.ico"
        png = data_dir() / "frutflow-256.png"
        _APP_ICON = QIcon(str(ico if ico.is_file() else png))
    return _APP_ICON


def app_pixmap(size: int, dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(str(data_dir() / "frutflow-256.png"))
    if pm.isNull():
        return pm
    pm = pm.scaled(int(size * dpr), int(size * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                   Qt.TransformationMode.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


# ---- painting helpers ---------------------------------------------------------


def rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def fill_round(p: QPainter, rect: QRectF, radius: float, fill: QColor | None = None,
               rim: QColor | None = None) -> None:
    """G.fill: a flat rounded fill and/or a 1 px rim, inside `rect`."""
    from PySide6.QtGui import QPen
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if fill is not None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawPath(rounded(rect, radius))
    if rim is not None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(rim, 1.0))
        p.drawPath(rounded(rect.adjusted(0.5, 0.5, -0.5, -0.5), max(0.0, radius - 0.5)))
    p.restore()


def apply_dark_title_bar(widget, dark: bool) -> None:
    """Windows 10 20H1+/11: draw the window's title bar dark (or light) to
    match the content, like the Mac's transparent title bar over the theme."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = int(widget.winId())
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):   # DWMWA_USE_IMMERSIVE_DARK_MODE (and its pre-20H1 id)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
        # Windows 11: round corners, and the caption colour = our window background.
        pref = ctypes.c_int(2)   # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
        bg = current().WINDOW_BG if not dark else DARK.WINDOW_BG
        colorref = ctypes.c_uint(bg.red() | (bg.green() << 8) | (bg.blue() << 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(colorref), 4)
    except Exception:  # noqa: BLE001  cosmetic
        pass

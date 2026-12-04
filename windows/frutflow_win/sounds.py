"""Cue sounds for Windows.

The macOS build plays the system sounds (Tink, Pop, Glass, Basso, Morse,
Bottle, Submarine) with afplay. Those files are Apple's and don't ship on
Windows, so each cue is synthesised here with the same character and job:

    Tink       recording started            Pop        recording stopped
    Glass      text delivered               Basso      something went wrong
    Morse      clip queued behind another   Bottle     "never mind" undid text
    Submarine  the recording cap is near

A cue is rendered once per (name, volume) to a small WAV in the app's cache
folder and played asynchronously with winsound, which ships with Python.
"""

from __future__ import annotations

import io
import os
import sys
import threading
import wave
from pathlib import Path

import numpy as np

RATE = 44_100


def _t(seconds: float) -> np.ndarray:
    return np.arange(int(RATE * seconds), dtype=np.float64) / RATE


def _env(t: np.ndarray, decay: float, attack: float = 0.002) -> np.ndarray:
    a = np.clip(t / attack, 0.0, 1.0)
    return a * np.exp(-t / decay)


def _tone(t, freq, decay, amp=1.0, attack=0.002):
    return amp * np.sin(2 * np.pi * freq * t) * _env(t, decay, attack)


def _tink() -> np.ndarray:
    t = _t(0.18)
    return 0.55 * (_tone(t, 2637, 0.035) + _tone(t, 5274, 0.02, 0.35)
                   + _tone(t, 7911, 0.012, 0.15))


def _pop() -> np.ndarray:
    t = _t(0.09)
    freq = 320 + 700 * np.exp(-t / 0.012)
    phase = 2 * np.pi * np.cumsum(freq) / RATE
    return 0.6 * np.sin(phase) * _env(t, 0.022, 0.001)


def _glass() -> np.ndarray:
    t = _t(0.9)
    f = 1568.0   # G6; glass partials sit at inharmonic ratios
    return 0.42 * (_tone(t, f, 0.32) + _tone(t, f * 2.32, 0.18, 0.45)
                   + _tone(t, f * 4.25, 0.09, 0.22) + _tone(t, f * 0.5, 0.25, 0.18))


def _basso() -> np.ndarray:
    t = _t(0.55)
    f = 155.0
    wave_ = sum(_tone(t, f * k, 0.22 / k ** 0.5, 1.0 / k) for k in range(1, 7))
    return 0.5 * wave_ / 2.2


def _morse() -> np.ndarray:
    beep = _tone(_t(0.07), 1046, 0.05, attack=0.003)
    gap = np.zeros(int(RATE * 0.06))
    return 0.45 * np.concatenate([beep, gap, beep])


def _bottle() -> np.ndarray:
    t = _t(0.35)
    freq = 520 - 120 * (1 - np.exp(-t / 0.08))
    phase = 2 * np.pi * np.cumsum(freq) / RATE
    body = np.sin(phase) + 0.25 * np.sin(2 * phase)
    return 0.5 * body * _env(t, 0.11, 0.008)


def _submarine() -> np.ndarray:
    t = _t(1.3)
    ping = _tone(t, 1175, 0.28, attack=0.004) + _tone(t, 2350, 0.12, 0.2)
    echo = np.zeros_like(ping)
    d = int(RATE * 0.32)
    echo[d:] = 0.35 * ping[:-d]
    return 0.45 * (ping + echo)


_SYNTHS = {"Tink": _tink, "Pop": _pop, "Glass": _glass, "Basso": _basso,
           "Morse": _morse, "Bottle": _bottle, "Submarine": _submarine}
NAMES = tuple(_SYNTHS)
# Peak level of each macOS original at full volume, so the cues sit at the
# same loudness relative to each other (and to the ding_volume setting).
_PEAKS = {"Tink": 0.36, "Pop": 0.28, "Glass": 0.21, "Basso": 0.28,
          "Morse": 0.37, "Bottle": 0.23, "Submarine": 0.23}


def render(name: str, volume: float = 1.0) -> bytes:
    """The cue as a 16-bit mono WAV file in memory."""
    if name not in _SYNTHS:
        name = "Tink"
    x = _SYNTHS[name]()
    x = x * (_PEAKS[name] / max(1e-6, float(np.max(np.abs(x)))))
    x = x * max(0.0, min(1.0, float(volume)))
    fade = min(len(x), int(RATE * 0.004))
    if fade:
        x[-fade:] *= np.linspace(1.0, 0.0, fade)
    pcm = (np.clip(x, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "frutflow" / "sounds"


_PATHS: dict[tuple, str] = {}
_PATHS_LOCK = threading.Lock()


def _path_for(name: str, volume: float) -> str:
    key = (name, round(float(volume), 2))
    with _PATHS_LOCK:
        p = _PATHS.get(key)
        if p is not None:
            return p
        d = cache_dir()
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{name}-{int(key[1] * 100):03d}.wav"
        if not path.is_file():
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(render(name, key[1]))
            os.replace(tmp, path)
        _PATHS[key] = str(path)
        return _PATHS[key]


def play(sound: str, cfg: dict, volume: float = 1.0) -> None:
    """flow.play for Windows: same signature, never raises, never blocks."""
    if not cfg.get("play_sounds", True):
        return
    if sys.platform != "win32":
        return
    try:
        import winsound
        winsound.PlaySound(_path_for(sound, volume),
                           winsound.SND_FILENAME | winsound.SND_ASYNC
                           | winsound.SND_NODEFAULT)
    except Exception:  # noqa: BLE001  a missing cue never costs a dictation
        pass

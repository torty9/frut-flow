"""The live microphone level the HUD's waveform follows.

flow.Recorder offers it as `current_level()`: the RMS (0..1) of the newest
audio block, computed on the caller's thread so the real-time audio callback
only copies the block (0.0 when nothing is recording). Older flow.py versions
had the callback write a `level` attribute instead. The Windows HUD takes
whichever the recorder has, then — as a last resort — the newest recorded
block itself; test_core fails if flow.Recorder stops offering any of them.

Kept free of Qt so the tests can run it anywhere.
"""

from __future__ import annotations

import math


def _rms(block) -> float:
    import numpy as np
    a = np.asarray(block, dtype=np.float32)
    if a.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(a))))


def _clean(x) -> float:
    try:
        x = float(x or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return x if math.isfinite(x) and x > 0.0 else 0.0


def recorder_level(rec) -> float:
    """Loudness (RMS, 0..1) of what `rec` is recording right now.

    In order: `rec.current_level()`, `rec.level`, the newest block in
    `rec._frames`. Raises LookupError when the recorder offers none of them
    (the HUD swallows it; the test does not)."""
    fn = getattr(rec, "current_level", None)
    if callable(fn):
        return _clean(fn())
    if hasattr(rec, "level"):
        return _clean(rec.level)
    frames = getattr(rec, "_frames", None)
    if isinstance(frames, list):
        # list[-1] is atomic under the GIL: no need to take the recorder's
        # frames lock (and make the audio thread wait on the GUI thread).
        try:
            return _clean(_rms(frames[-1]))
        except IndexError:
            return 0.0
    raise LookupError("the recorder exposes neither current_level(), .level "
                      "nor ._frames")

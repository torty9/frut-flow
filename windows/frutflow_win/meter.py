"""The live microphone level the HUD's waveform follows.

On the Mac, flow.Recorder's audio callback has written `recorder.level` (the
RMS of the newest audio block) for the HUD to read. That computation may move
out of the shared callback into the Mac HUD's own timer, which would leave
`level` stale — or gone — on Windows. So the Windows HUD doesn't depend on it
alone: it also takes the RMS of the newest recorded block itself and shows the
louder of the two. Either source keeps the bars moving; test_core fails if
flow.Recorder stops offering both.

Kept free of Qt so the tests can run it anywhere.
"""

from __future__ import annotations

import math


def _rms(block) -> float:
    try:
        import numpy as np
        a = np.asarray(block, dtype=np.float32)
        if a.size == 0:
            return 0.0
        return float(np.sqrt(np.mean(np.square(a))))
    except ImportError:  # pragma: no cover - numpy ships with the app
        flat = [float(x) for x in block]
        return math.sqrt(sum(x * x for x in flat) / len(flat)) if flat else 0.0


def recorder_level(rec) -> float:
    """Loudness (RMS, 0..1) of what `rec` is recording right now.

    Uses `rec.level` when the recorder keeps one and the newest block in
    `rec._frames` when it keeps those; the larger wins, so a `level` nobody
    updates any more can't flatten the waveform. Raises LookupError when the
    recorder offers neither (the HUD swallows it; the test does not)."""
    have_level = hasattr(rec, "level")
    frames = getattr(rec, "_frames", None)
    have_frames = isinstance(frames, list)
    if not have_level and not have_frames:
        raise LookupError("the recorder exposes neither .level nor ._frames")
    level = 0.0
    if have_level:
        try:
            level = float(rec.level or 0.0)
        except (TypeError, ValueError):
            level = 0.0
    if have_frames:
        # list[-1] is atomic under the GIL: no need to take the recorder's
        # frames lock (and make the audio thread wait on the GUI thread).
        try:
            newest = frames[-1]
        except IndexError:
            newest = None
        if newest is not None:
            level = max(level, _rms(newest))
    if not math.isfinite(level):
        return 0.0
    return max(0.0, level)

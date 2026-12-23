"""Copies of real clips with the start or end cut back to the speech, to measure
first/last-word clipping (the recordings themselves have generous silence).

head0/40/80: the clip starts at speech onset, or 40/80 ms INTO the speech.
tail0/40/80: the clip ends at speech offset, or 40/80 ms before it.
Onset is an energy estimate, so very soft consonants may sit outside it."""
from __future__ import annotations

from pathlib import Path

import numpy as np

import make_synth
import pipeline

CACHE = Path(__file__).resolve().parent / "cache" / "trim"
VARIANTS = ("head0", "head40", "head80", "tail0", "tail40", "tail80")


def speech_bounds(audio: np.ndarray) -> "tuple[int, int]":
    """(first, one-past-last) sample of speech: runs of >= 50 ms above the floor,
    which skips the short click of the Enter key."""
    frames = audio[: len(audio) // 160 * 160].reshape(-1, 160)
    rms = np.sqrt((frames ** 2).mean(1) + 1e-12)
    hot = rms > max(np.percentile(rms, 10) * 3.5, np.percentile(rms, 95) * 0.06)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], hot.astype(np.int8), [0]])))
    runs = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= 5]
    if not runs:
        return 0, len(audio)
    return runs[0][0] * 160, runs[-1][1] * 160


def build(real: list) -> list:
    CACHE.mkdir(parents=True, exist_ok=True)
    out = []
    for c in real:
        audio = pipeline.read_wav(c["path"])
        on, off = speech_bounds(audio)
        for v in VARIANTS:
            cut = int(v[4:]) * 16
            piece = audio[on + cut:] if v.startswith("head") else audio[:off - cut]
            path = CACHE / f"{c['id']}-{v}.wav"
            make_synth.write_wav(path, piece)       # cheap: always from the current take
            out.append(dict(c, id=f"{c['id']}-{v}", base=c["id"], variant=v,
                            path=str(path), duration_s=round(len(piece) / 16000, 2)))
    return out

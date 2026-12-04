"""Reading audio files on Windows (the Transcribe Audio File window).

flow._load_audio_file converts with macOS's afconvert. Windows has no such
tool, so files are decoded with PyAV (FFmpeg's libraries, bundled in the app):
wav, mp3, m4a/aac (iPhone voice memos), flac, ogg/opus, wma, aiff and the audio
of video files all work. Plain WAV still works if PyAV is missing.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

import flow

SAMPLE_RATE = flow.SAMPLE_RATE


def _fail(msg: str, errors: list | None):
    print(f"[flow] {msg}", flush=True)
    if errors is not None:
        errors.append(msg)
    return None


def _resample_linear(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == SAMPLE_RATE or len(x) == 0:
        return x.astype(np.float32)
    n = int(round(len(x) * SAMPLE_RATE / rate))
    idx = np.linspace(0, len(x) - 1, n)
    return np.interp(idx, np.arange(len(x)), x).astype(np.float32)


def _load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    if width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"{width * 8}-bit WAV isn't supported")
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return _resample_linear(x, rate)


def _load_av(path: Path) -> np.ndarray:
    import av
    chunks = []
    with av.open(str(path)) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("it has no audio track")
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, np.float32)
    return np.concatenate(chunks).astype(np.float32)


def _short_reason(e: Exception) -> str:
    """A reason a window can show: FFmpeg's errors carry an errno and the full
    path ("[Errno 1094995529] Invalid data found…: 'C:\\…'"), the Mac's
    afconvert just says the format isn't supported."""
    try:
        import av
        if isinstance(e, (av.error.InvalidDataError, av.error.FFmpegError)):
            return "unsupported format"
    except Exception:  # noqa: BLE001
        pass
    return str(e).strip()[:200] or "unsupported format"


def load(path: str, errors: list | None = None) -> np.ndarray | None:
    """flow._load_audio_file for Windows: 16 kHz mono float32, or None with
    the reason logged (and appended to `errors`)."""
    src = Path(path).expanduser()
    if not src.exists():
        return _fail(f"file not found: {src}", errors)
    try:
        return _load_av(src)
    except ImportError:
        pass
    except Exception as e:  # noqa: BLE001
        return _fail(f"could not decode {src.name}: {_short_reason(e)}", errors)
    try:
        return _load_wav(src)
    except (OSError, wave.Error, ValueError, EOFError) as e:
        return _fail(f"could not read {src.name}: {_short_reason(e)}", errors)

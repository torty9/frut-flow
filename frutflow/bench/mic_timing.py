#!/usr/bin/env python3
"""
mic_timing.py - does a clip arrive complete while the microphone is still closing?

    ~/Applications/frut-flow/.venv/bin/python3 frutflow/bench/mic_timing.py

About 40 seconds. Opens the real microphone through flow.Recorder, the class the
app uses, for two dozen short recordings; you don't need to say anything. The
audio stays in memory and is dropped at once. Only timings are printed and saved
(frutflow/bench/private/mic_timing.json, git-ignored). Don't use the früt Flow
hotkey meanwhile. If a stop hangs, the script says so and quits by itself.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH.parent))
sys.dont_write_bytecode = True
import flow  # noqa: E402

TAPS = [0.05, 0.08, 0.12, 0.2] * 3
HOLDS = [0.6, 1.0, 1.4, 1.8, 0.8, 1.2, 1.6, 2.2] * 2
HUNG_AFTER = 12.0


class TimedRecorder(flow.Recorder):
    """flow.Recorder that also notes when every block arrived."""

    def __init__(self, sample_rate=flow.SAMPLE_RATE):
        super().__init__(sample_rate)
        self.blocks = []
        self.delivered = 0          # samples the recorder should have kept

    def _callback(self, indata, frames, time_info, status):
        self.blocks.append(time.monotonic())
        if self.recording:
            self.delivered += len(indata)
        super()._callback(indata, frames, time_info, status)


def longest_zeros(clip, rate) -> tuple:
    """(start, length) in ms of the longest run of exact zeros in the first 0.4 s."""
    zero = np.concatenate([[0], (clip[:int(0.4 * rate)] == 0).astype(int), [0]])
    edges = np.flatnonzero(np.diff(zero))
    if not edges.size:
        return 0.0, 0.0
    starts, ends = edges[::2], edges[1::2]
    i = int(np.argmax(ends - starts))
    return starts[i] * 1000.0 / rate, (ends[i] - starts[i]) * 1000.0 / rate


def record(seconds: float, early: bool, rate: int = flow.SAMPLE_RATE) -> dict:
    rec, handed = TimedRecorder(rate), []
    if early:
        rec.on_clip = lambda clip: handed.append((time.monotonic(), clip))
    watchdog = threading.Timer(HUNG_AFTER + seconds, lambda: (
        print("\nA microphone stop hung. Please tell Claude; nothing else is needed.",
              flush=True), os._exit(3)))
    watchdog.daemon = True
    watchdog.start()
    rec.start()
    opened = time.monotonic()
    time.sleep(seconds)
    t0 = time.monotonic()
    clip = rec.stop()
    closed = time.monotonic()
    watchdog.cancel()
    clip = clip if clip is not None else np.zeros(0, np.float32)
    zero_at, zero_ms = longest_zeros(clip, rate)
    return {"seconds": seconds, "early": early, "rate": rate, "how": rec.last_stop_how,
            "close_ms": (closed - t0) * 1000, "capture": rec.last_capture,
            "ready_ms": ((handed[0][0] if handed else closed) - t0) * 1000,
            "times_handed": len(handed),
            "complete": (rec.delivered == len(clip)
                         and (not handed or len(handed[0][1]) == rec.delivered)),
            "blocks_after": sum(b > handed[0][0] for b in rec.blocks) if handed else 0,
            "before_ready_ms": (opened - rec.blocks[0]) * 1000 if rec.blocks else 0.0,
            "audio_ms": len(clip) * 1000 / rate, "zero_at_ms": zero_at, "zero_ms": zero_ms}


def spread(values) -> str:
    v = sorted(values)
    return f"typical {v[len(v) // 2]:.0f} ms, longest {v[-1]:.0f} ms" if v else "-"


def main() -> int:
    print("Testing the microphone for about 40 seconds. No need to speak.\n", flush=True)
    rows = []
    plan = [(s, i % 2 == 1) for i, s in enumerate(TAPS + HOLDS)]
    for i, (seconds, early) in enumerate(plan, 1):
        rows.append(record(seconds, early))
        print(f"\r  {i} of {len(plan)}", end="", flush=True)
        time.sleep(0.15)
    for rate in (48_000, 16_000, 48_000):        # where do the opening zeros come from?
        rows.append(dict(record(0.6, False, rate), probe=True))
    main_rows = [r for r in rows if not r.get("probe")]
    old = [r for r in main_rows if not r["early"]]
    new = [r for r in main_rows if r["early"]]
    print("\n\nTime from key release until the clip can be transcribed")
    print(f"  today:   {spread([r['ready_ms'] for r in old])}")
    print(f"  new way: {spread([r['ready_ms'] for r in new])}")
    print(f"  the mic itself closed in: {spread([r['close_ms'] for r in main_rows])}")
    problems = [r for r in new if r["times_handed"] != 1 or not r["complete"]
                or r["blocks_after"]]
    odd = [r for r in main_rows if r["how"] != "callback"]
    print(f"\n  new way, clips complete: {len(new) - len(problems)} of {len(new)}")
    print(f"  stops that took the normal route: {len(main_rows) - len(odd)} of {len(main_rows)}")
    out = BENCH / "private" / "mic_timing.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1), "utf-8")
    os.chmod(out, 0o600)
    print("\n" + ("PASSED." if not problems and not odd else "Something was unusual.")
          + " Done, you can tell Claude.")
    return 0 if not problems and not odd else 1


if __name__ == "__main__":
    sys.exit(main())

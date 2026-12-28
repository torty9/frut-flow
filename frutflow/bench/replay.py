#!/usr/bin/env python3
"""The wait you feel: from letting go of the key until your words are pasted.

    ~/Applications/frut-flow/.venv/bin/python3 frutflow/bench/replay.py [--clips s06,m01,l01]

run_bench.py times each step on its own with the models hot. This plays recorded
clips IN REAL TIME through the real FlowApp: recorder, both workers, models,
cleanup. Only the microphone, the app in front, the paste and the sounds are
stand-ins, so it also shows what only happens in real use: the graphics chip
clocking down while you talk, another app's prompt, a word list that grew, and
whatever the app gets done before you let go. Isolated HOME, offline; the real
clipboard, keyboard and microphone are never touched.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import threading
import time
import types
from pathlib import Path

import metrics
import pipeline

BENCH = Path(__file__).resolve().parent
BLOCK = 160                 # 10 ms, about what CoreAudio delivers
APPS = (("Claude", "com.anthropic.claudefordesktop", 99991),
        ("Google Chrome", "com.google.Chrome", 99992))


class FakeMic:
    """A `sounddevice` whose microphone plays `clip`, then room tone, in real time."""
    clip = None
    late: list = []          # how late each block was delivered (the GIL was busy)

    class CallbackStop(Exception):
        pass

    @classmethod
    def module(cls):
        mod = types.ModuleType("sounddevice")
        mod.CallbackStop, mod.InputStream = cls.CallbackStop, cls.InputStream
        mod._terminate = mod._initialize = lambda: None
        return mod

    class InputStream:
        def __init__(self, *, callback, finished_callback, **_kw):
            self.callback, self.finished = callback, finished_callback
            self.quit = threading.Event()

        def start(self):
            time.sleep(0.04)                      # as long as CoreAudio takes
            self.thread = threading.Thread(target=self._play, daemon=True)
            self.thread.start()

        def _play(self):
            import numpy as np
            clip = FakeMic.clip
            # The room as it sounds in the clip's own quietest quarter second, to and fro.
            # (White noise is louder in the high tones: the app takes it for a sound.)
            parts = [clip[i:i + 4000] for i in range(0, max(1, len(clip) - 4000), 400)]
            power = [float(np.mean(np.square(p, dtype=np.float64))) for p in parts]
            room = parts[int(np.argmin([p if p > 1e-12 else 1.0 for p in power]))]
            tone = np.resize(np.concatenate([room, room[::-1]]), 16000).astype(np.float32)
            at, due = 0, time.monotonic()
            while not self.quit.is_set():
                block = clip[at:at + BLOCK]
                if len(block) < BLOCK:
                    start = at % (16000 - BLOCK)
                    block = tone[start:start + BLOCK]
                at, due = at + BLOCK, due + BLOCK / 16000
                time.sleep(max(0.0, due - time.monotonic()))
                FakeMic.late.append(time.monotonic() - due)
                try:
                    self.callback(block[:, None], BLOCK, None, None)
                except FakeMic.CallbackStop:
                    break
            time.sleep(0.1)                       # CoreAudio winding down
            self.finished()

        def stop(self):
            self.quit.set()

        close = stop


def end_of_speech(flow, audio) -> float:
    """Seconds into the clip at which its last word is over."""
    import numpy as np
    levels = flow._frame_levels_dbfs(audio)
    sound = (levels > flow._speech_threshold_dbfs(levels)).astype(int)
    at = np.flatnonzero(np.convolve(sound, np.ones(5, int), "valid") >= 4)
    return (at[-1] + 5) / 100 if at.size else len(audio) / 16000


class Replay:
    def __init__(self, flow, cfg):
        self.flow, self.cfg = flow, cfg
        self.log = io.StringIO()
        self.front, self.pasted = APPS[0], []
        sys.modules["sounddevice"] = FakeMic.module()
        flow._focused_app_info = lambda: self.front
        flow._focused_app_name = lambda: self.front[0]
        flow.capture_dictation_context = lambda _pid: {"field": "", "title": ""}
        flow._ax_focused_element = lambda: None
        flow._ax_trusted = lambda: True
        flow.play = lambda *_a, **_k: None
        flow.insert_text = self._paste
        for name in ("_pbcopy", "_clip_set", "_send_paste", "_send_backspaces"):
            setattr(flow, name, self._forbidden)

    @staticmethod
    def _forbidden(*_a, **_k):
        raise RuntimeError("replay: the real clipboard and keyboard must not be touched")

    def _paste(self, text, _cfg) -> bool:
        self.pasted.append((time.monotonic(), text))
        return True

    def start(self):
        flow = self.flow
        with contextlib.redirect_stdout(self.log):
            transcriber = flow.build_transcriber(self.cfg)
            app = self.app = flow.FlowApp(self.cfg, transcriber)
            sys.setswitchinterval(0.0005)         # as run() does
            app.recorder.on_clip = app._queue_clip
            for name in ("_capture_worker", "_transcription_worker"):
                threading.Thread(target=getattr(app, name), daemon=True).start()
            while flow._LOCAL_REPAIRER is None:
                time.sleep(0.05)
            time.sleep(1.0)
            app._work_q.join()

    def dictate(self, audio, front) -> dict:
        app, self.front = self.app, front
        FakeMic.clip, FakeMic.late = audio, []
        self.pasted.clear()
        with contextlib.redirect_stdout(self.log):
            app._request_capture(True)
            while not app.recorder.recording:
                time.sleep(0.001)
            time.sleep(len(audio) / 16000)
            let_go = time.monotonic()
            app._request_capture(False)
            while app.recorder.recording or app._mic_stopping:
                time.sleep(0.002)
            app._work_q.join()
        when, text = self.pasted[-1] if self.pasted else (time.monotonic(), "")
        return {"wait": when - let_go, "text": text, "late": max(FakeMic.late, default=0.0)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--clips", default="s06,m01,s01,m06,l01", help="ids, comma separated")
    ap.add_argument("--gap", type=float, default=0.3,
                    help="seconds between your last word and letting go (default 0.3)")
    ap.add_argument("--flow", type=Path, default=BENCH.parent, help="folder of the flow.py to run")
    ap.add_argument("--strength", choices=("light", "full"), default="full")
    ap.add_argument("--one-app", action="store_true", help="never switch the app in front")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=JSON",
                    help="a config value, e.g. --set work_in_pauses=false")
    ap.add_argument("--personalization", metavar="DIR", help="copy vocab/corrections from DIR")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    pipeline.isolate_home(args.personalization)
    sys.path.insert(0, str(args.flow.resolve()))
    sys.dont_write_bytecode = True
    import flow
    import numpy as np
    import run_bench
    cfg = pipeline.bench_config(flow, strength=args.strength)
    for item in args.set:
        key, value = item.split("=", 1)
        cfg[key] = json.loads(value)
    known = {c["id"]: c for c in run_bench.load_real()}
    if not known:
        import make_synth
        known = {c["id"]: c for c in make_synth.build()}
    replay = Replay(flow, cfg)
    replay.start()
    rows = []
    for i, cid in enumerate(args.clips.split(",")):
        whole = np.concatenate([pipeline.read_wav(known[part]["path"]) for part in cid.split("+")])
        audio = whole[:int((end_of_speech(flow, whole) + args.gap) * 16000)]
        if len(audio) < len(whole[:1]) + int(args.gap * 16000):
            continue
        r = replay.dictate(audio, APPS[0 if args.one_app else i % 2])
        r.update(id=cid, seconds=len(audio) / 16000)
        rows.append(r)
        print(f"{cid:8} {r['seconds']:6.1f} s spoken   waited {r['wait'] * 1000:5.0f} ms   "
              f"{len(r['text'].split()):4} words   audio at most {r['late'] * 1000:3.0f} ms late",
              flush=True)
    waits = [r["wait"] for r in rows]
    print(f"median wait {metrics.percentile(waits, .5) * 1000:.0f} ms, "
          f"longest {max(waits) * 1000:.0f} ms  ({len(rows)} dictations, let go "
          f"{args.gap * 1000:.0f} ms after the last word)")
    bad = [line for line in replay.log.getvalue().splitlines()
           if any(w in line for w in ("failed", "ERROR", "error:", "disabled for this call"))]
    print(f"problems in the log: {len(bad)}" + "".join("\n  " + b for b in bad[:5]))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"args": {k: str(v) for k, v in vars(args).items()},
                                        "rows": rows, "log": replay.log.getvalue()},
                                       indent=1, ensure_ascii=False), "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

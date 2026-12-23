#!/usr/bin/env python3
"""
record_clips.py - record real clips of your own voice for the benchmark.

Run it from the repo root (about 7 minutes):

    ~/Applications/frut-flow/.venv/bin/python3 frutflow/bench/record_clips.py

The clips and their reference texts go to frutflow/bench/private/ (git-ignored).
Nothing is uploaded and no model is loaded. The microphone is opened through
flow.Recorder, the same class the app uses. Importing flow writes nothing.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import textwrap
import wave
from pathlib import Path

import numpy as np

BENCH = Path(__file__).resolve().parent
PRIVATE = BENCH / "private"
SAMPLE_RATE = 16_000

INTRO = """
früt Flow benchmark - record your test clips
============================================
You will see {n} short texts, one at a time ({todo} left to record, about 7 minutes).

  1. Read the text once, silently.
  2. Press Enter. The mic opens and "SPEAK NOW" appears. Start right away.
  3. Read it aloud the way you normally dictate. Press Enter when you finish.
  4. Then:  Enter = keep,  r = redo,  s = skip,  q = keep, save and quit.

Tips
  - Read what is written, including any "um" and "you know".
  - Where it says WHISPER, whisper or speak very quietly.
  - Use the mic and the spot you normally dictate from.
  - Do not hold the früt Flow hotkey while recording here.
  - Stop any time with q. Running the script again continues where you left off.
  - If macOS asks whether your terminal may use the microphone, allow it.

Saved to: {dest}
"""


def load_prompts(bench: Path = BENCH, private: Path = PRIVATE) -> list:
    """The public prompts, plus private/extra_prompts.json when it exists."""
    prompts = list(json.loads((bench / "prompts.json").read_text("utf-8"))["prompts"])
    extra = private / "extra_prompts.json"
    if extra.is_file():
        data = json.loads(extra.read_text("utf-8"))
        prompts += data["prompts"] if isinstance(data, dict) else data
    seen = set()
    for p in prompts:
        if p["id"] in seen or not str(p["id"]).replace("-", "").replace("_", "").isalnum():
            raise SystemExit(f"bad or duplicate prompt id: {p['id']!r}")
        seen.add(p["id"])
    return prompts


def write_wav(path: Path, audio: np.ndarray, rate: int = SAMPLE_RATE) -> None:
    pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767.0).round()
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.astype("<i2").tobytes())
    os.replace(tmp, path)


def load_refs(clips: Path) -> list:
    path = clips / "refs.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text("utf-8"))["clips"]


def save_refs(clips: Path, refs: list) -> None:
    fd, tmp = tempfile.mkstemp(dir=clips, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"clips": refs}, f, indent=1, ensure_ascii=False)
    os.replace(tmp, clips / "refs.json")


def make_entry(prompt: dict, audio: np.ndarray) -> dict:
    a = np.asarray(audio, dtype=np.float64)
    rms = float(np.sqrt(np.mean(a * a))) if a.size else 0.0
    return {
        "id": prompt["id"],
        "file": prompt["id"] + ".wav",
        "reference": prompt["text"],                        # what you said
        "ideal": prompt.get("ideal", prompt["text"]),       # ideal cleaned text
        "bucket": prompt["bucket"],
        "tags": prompt.get("tags", []),
        "names": prompt.get("names", []),
        "duration_s": round(a.size / SAMPLE_RATE, 2),
        "level_dbfs": round(20 * np.log10(max(rms, 1e-9)), 1),
    }


def _flush_typed_keys() -> None:
    """Drop keys pressed earlier, so a stray Enter cannot end the next clip."""
    try:
        import termios
        if sys.stdin.isatty():
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
    except Exception:  # noqa: BLE001
        pass


def record_session(prompts: list, clips: Path, make_recorder, ask=input, say=print) -> int:
    """Walk through the prompts not yet recorded. Returns clips kept this run."""
    clips.mkdir(parents=True, exist_ok=True)
    refs = {r["id"]: r for r in load_refs(clips) if (clips / r["file"]).is_file()}
    todo = [p for p in prompts if p["id"] not in refs]
    say(INTRO.format(n=len(prompts), todo=len(todo), dest=clips))
    if not todo:
        say("Everything is already recorded. To redo one, delete its .wav file "
            "in the folder above and run this again.")
        return 0
    recorder = make_recorder()
    kept = 0

    def prompt_keys(text: str) -> str:
        _flush_typed_keys()
        return ask(text).strip().lower()

    try:
        for n, p in enumerate(todo, 1):
            quiet = "whisper" in p.get("tags", [])
            while True:
                say("\n" + "-" * 64)
                say(f"[{n}/{len(todo)}]  {p['bucket']}"
                    + ("   ** WHISPER / very quiet **" if quiet else ""))
                say("")
                say(textwrap.fill(p["text"], width=64, initial_indent="    ",
                                  subsequent_indent="    "))
                say("")
                key = prompt_keys("Enter = record   (s = skip, q = quit) > ")
                if key == "q":
                    return kept
                if key == "s":
                    break
                _flush_typed_keys()
                recorder.start()
                say(">>> SPEAK NOW  (press Enter when done)")
                try:
                    ask("")
                finally:
                    audio = recorder.stop()
                if audio is None or len(audio) < 0.3 * SAMPLE_RATE:
                    say("That was too short, nothing kept. Try again.")
                    continue
                entry = make_entry(p, audio)
                if float(np.max(np.abs(audio))) < 1e-4:
                    say("!! That recording is SILENT. Check System Settings > Privacy & "
                        "Security > Microphone for your terminal app, then redo.")
                key = prompt_keys(
                    f"Recorded {entry['duration_s']:.1f}s at {entry['level_dbfs']:.0f} dBFS.  "
                    "Enter = keep, r = redo, s = skip, q = keep and quit > ")
                if key == "r":
                    continue
                if key == "s":
                    break
                write_wav(clips / entry["file"], audio)
                refs[entry["id"]] = entry
                save_refs(clips, [refs[q["id"]] for q in prompts if q["id"] in refs])
                kept += 1
                if key == "q":
                    return kept
                break
        return kept
    finally:
        left = sum(1 for p in prompts if p["id"] not in refs)
        say(f"\nKept {kept} clip(s) this run. {len(prompts) - left} recorded, "
            f"{left} to go.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--dir", type=Path, default=PRIVATE / "clips",
                    help="where to save (default: frutflow/bench/private/clips)")
    args = ap.parse_args(argv)
    prompts = load_prompts()
    sys.path.insert(0, str(BENCH.parent))
    import flow

    try:
        record_session(prompts, args.dir, flow.Recorder)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Kept clips are saved; run again to continue.")
    except Exception as e:  # noqa: BLE001  e.g. no microphone
        print(f"\nRecording failed: {e}\nKept clips are saved; run again to continue.")
        return 1
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())

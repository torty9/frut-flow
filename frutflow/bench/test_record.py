"""Recorder-script tests with a fake microphone (no audio device, no models)."""
import json
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

import record_clips as rc


class FakeRecorder:
    def __init__(self):
        self.calls = []

    def start(self):
        self.calls.append("start")

    def stop(self):
        self.calls.append("stop")
        return (0.1 * np.sin(np.linspace(0, 2000, 16000))).astype(np.float32)


PROMPTS = [{"id": f"p{i}", "bucket": "short", "text": f"Text {i}.", "tags": [], "names": []}
           for i in range(3)]


def run(clips, keys, rec=None):
    keys = iter(keys)
    rec = rec or FakeRecorder()
    kept = rc.record_session(PROMPTS, clips, lambda: rec, ask=lambda _="": next(keys),
                             say=lambda *a: None)
    return kept, rec


class RecordSession(unittest.TestCase):
    def test_redo_skip_quit_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            clips = Path(d)
            # p0: record, redo, record, keep.  p1: skip.  p2: record, keep+quit.
            kept, rec = run(clips, ["", "", "r", "", "", "", "s", "", "", "q"])
            self.assertEqual(kept, 2)
            self.assertEqual(rec.calls, ["start", "stop"] * 3)
            refs = rc.load_refs(clips)
            self.assertEqual([r["id"] for r in refs], ["p0", "p2"])
            self.assertEqual(refs[0]["ideal"], "Text 0.")
            with wave.open(str(clips / "p0.wav")) as w:
                self.assertEqual((w.getframerate(), w.getnchannels(), w.getnframes()),
                                 (16000, 1, 16000))
            kept, rec = run(clips, ["", "", ""])   # resume: only p1 is left
            self.assertEqual(kept, 1)
            self.assertEqual([r["id"] for r in rc.load_refs(clips)], ["p0", "p1", "p2"])
            self.assertEqual(run(clips, [])[0], 0)

    def test_quit_before_recording_and_skip_after(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run(Path(d), ["q"])[0], 0)
            self.assertEqual(run(Path(d), ["", "", "s", "q"])[0], 0)
            self.assertEqual(rc.load_refs(Path(d)), [])

    def test_mic_is_closed_on_ctrl_c(self):
        rec = FakeRecorder()
        answers = iter([""])

        def ask(_=""):
            try:
                return next(answers)
            except StopIteration:
                raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as d, self.assertRaises(KeyboardInterrupt):
            rc.record_session(PROMPTS, Path(d), lambda: rec, ask=ask, say=lambda *a: None)
        self.assertEqual(rec.calls, ["start", "stop"])


class Prompts(unittest.TestCase):
    def test_public_prompts(self):
        data = json.loads((rc.BENCH / "prompts.json").read_text("utf-8"))
        ps = data["prompts"]
        self.assertEqual(len(ps), 26)
        everything = ps + data["synth_extra"]
        self.assertEqual(len({p["id"] for p in everything}), len(everything))
        for p in everything:
            for name in p["names"]:
                self.assertIn(name, p["text"], p["id"])
            self.assertEqual("filler" in p["tags"], "ideal" in p, p["id"])

    def test_extra_prompts_appended(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "extra_prompts.json").write_text(
                json.dumps([{"id": "z1", "bucket": "short", "text": "Hi."}]))
            self.assertEqual(rc.load_prompts(private=Path(d))[-1]["id"], "z1")


if __name__ == "__main__":
    unittest.main()

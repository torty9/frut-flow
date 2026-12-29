"""Working in pauses: the passes a finished clip needs run while you are still
recording, and count only if nothing but silence followed.

No model, microphone or file is touched: the engine is a fake that "hears" every loud
stretch of a clip as a word named after its pitch, so a lost, doubled or cut word shows
in its text.
"""

from __future__ import annotations

import io
import queue
import sys
import threading
import time
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

RATE = flow.SAMPLE_RATE


def _quiet():
    return redirect_stdout(io.StringIO())


def _wait(condition, seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.002)
    return bool(condition())


def room(seconds, level=0.0004, seed=0):
    """What a microphone hears when nobody speaks (about -68 dBFS)."""
    return (np.random.default_rng(seed).standard_normal(int(seconds * RATE)) * level
            ).astype(np.float32)


def voice(seconds, level=0.1, pitch=140):
    """A vowel: a pitch with its overtones, swelling and fading four times a second."""
    t = np.arange(int(seconds * RATE)) / RATE
    x = sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 12))
    return (x * level * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t))).astype(np.float32) / 2


def hiss(seconds, level=0.02):
    """An s: noise without a voice, louder towards the high tones."""
    return np.diff(np.random.default_rng(3).standard_normal(int(seconds * RATE) + 1)
                   * level).astype(np.float32)


def clip(*parts, seed=0):
    """Sounds behind one another over the noise of the room; a number is a silence."""
    x = np.concatenate([np.zeros(int(p * RATE), np.float32) if isinstance(p, float) else p
                        for p in parts])
    return x + room(len(x) / RATE + 1, seed=seed)[:len(x)]


class PauseTests(unittest.TestCase):
    def _hear(self, audio, block=160):
        """(listener, the seconds at which a pass would start), as the worker does it."""
        pauses, begun = flow._Pauses(), []
        for i in range(0, len(audio), block):
            pauses.hear(audio[i:i + block])
            if pauses.begins():
                pauses.mark()
                begun.append(pauses.samples / RATE)
        return pauses, begun

    def test_a_pass_starts_soon_behind_the_last_word_and_only_once(self):
        pauses, begun = self._hear(clip(0.6, voice(1.5), 1.0))
        self.assertEqual(len(begun), 1)
        self.assertTrue(2.1 < begun[0] < 2.4, begun)
        self.assertTrue(pauses.holds())

    def test_nothing_starts_before_something_was_said(self):
        self.assertEqual(self._hear(clip(3.0))[1], [])

    def test_a_microphone_that_opens_with_long_silence_tells_nothing_about_the_room(self):
        audio = np.concatenate([np.zeros(RATE, np.float32), clip(0.6, voice(1.5), 1.0)])
        self.assertEqual(len(self._hear(audio)[1]), 1)

    def test_talking_on_starts_another(self):
        _p, begun = self._hear(clip(0.6, voice(1.0), 0.6, voice(1.0), 0.6))
        self.assertEqual(len(begun), 2)
        self.assertGreater(begun[1], 3.1)

    def test_blocks_of_any_size_hear_the_same(self):
        audio = clip(0.6, voice(1.0), 0.5, hiss(0.2), 0.5)
        want = self._hear(audio)[0]
        for block in (15, 45, 1024, len(audio)):
            got = flow._Pauses()
            for i in range(0, len(audio), block):
                got.hear(audio[i:i + block])
            self.assertEqual(got.samples, want.samples)
            self.assertTrue(np.allclose(got._levels, want._levels))

    def _after(self, tail, upto=None):
        """Does a pause that began 0.3 s behind the last word survive `tail`?"""
        audio = clip(0.6, voice(1.5), 0.3, tail)
        pauses = flow._Pauses()
        cut = int(2.4 * RATE)
        pauses.hear(audio[:cut])
        pauses.mark()
        pauses.hear(audio[cut:upto])
        return pauses.holds()

    def test_silence_and_the_key_coming_up_leave_it_alone(self):
        click = np.concatenate([room(0.5), hiss(0.02, 0.2)])
        for tail in (0.1, 0.5, 3.0, click):
            self.assertTrue(self._after(tail))

    def test_the_quietest_afterthought_ends_it(self):
        # 20 dB under the speech before it, a tenth of the loudness: a word all the same
        for word in (voice(0.15, 0.01), voice(0.3, 0.01, pitch=110), hiss(0.15, 0.002)):
            self.assertFalse(self._after(np.concatenate([word, room(0.2)])))
            self.assertFalse(self._after(np.concatenate([word, room(0.0)])))

    def test_a_mumbled_word_is_no_pause_however_loud_the_rest_was(self):
        # 30 dB under the speech before it, but the room is quieter still.
        for pitch in (140, 110):
            word = np.tile(voice(0.12, 0.003, pitch), 2)
            self.assertFalse(self._after(np.concatenate([word, room(0.2)])))
            _p, begun = self._hear(clip(0.6, voice(1.5), word, 0.5))
            self.assertGreater(begun[0], 2.1 + len(word) / RATE)

    def test_a_loud_click_in_the_middle_ends_it_too(self):
        # Safe rather than clever: another pass starts right behind it.
        self.assertFalse(self._after(np.concatenate([hiss(0.02, 0.2), room(0.3)])))

    def test_a_soft_voice_is_no_pause(self):
        # 14 dB under the word before, and swelling and fading on top of that.
        _p, begun = self._hear(clip(0.6, voice(1.0), voice(0.6, 0.02), 0.5))
        self.assertGreater(begun[0], 2.2)

    def test_a_breath_that_fades_is_still_silence(self):
        # From 18 dB over the room down to it: a pass starts inside it, and stays good.
        t = np.arange(int(1.5 * RATE)) / RATE
        breath = (hiss(1.5, 0.003) * 10 ** (-t * 1.2)).astype(np.float32)
        pauses, begun = self._hear(clip(0.6, hiss(0.2, 0.05), voice(1.3), breath))
        self.assertEqual(len(begun), 1)
        self.assertLess(begun[0], 2.5)
        self.assertTrue(pauses.holds())


class Engine:
    """Hears every loud stretch as a word named after its pitch, taking `seconds`."""

    can_work_ahead = True

    def __init__(self, seconds=0.0):
        self.seconds, self.calls, self.given_up = seconds, [], 0

    def transcribe(self, audio, prompt=None, hotwords=None):
        ahead = getattr(flow._AHEAD, "wanted", None) is not None
        self.calls.append(("ahead" if ahead else "clip", len(audio)))
        deadline = time.monotonic() + self.seconds
        while time.monotonic() < deadline:
            try:
                flow._stop_if_unwanted()
            except BaseException:
                self.given_up += 1
                raise
            time.sleep(0.001)
        loud = np.abs(audio[:len(audio) // 160 * 160]).reshape(-1, 160).max(axis=1) > 0.008
        words, start = [], None
        for i, on in enumerate([*loud, *[False] * 5]):
            if on:
                start, last = i if start is None else start, i
            elif start is not None and i - last >= 5:
                sound = audio[start * 160:(last + 1) * 160]
                peak = np.argmax(np.abs(np.fft.rfft(sound, RATE))[60:400]) + 60
                words.append((f"tone{round(peak / 20) * 20}", start / 100))
                start = None
        heard = flow.Transcript(" ".join(word for word, _at in words))
        heard.last_at = words[-1][1] if words else 0.0
        return heard


class Recorder:
    """Records whatever the test says: say() is what the audio thread does."""

    wedged = closing = handed_over = False
    _stream = None

    def __init__(self):
        self.recording, self._frames = False, []

    def start(self):
        self._frames, self.recording = [], True

    def say(self, audio, block=480):
        for i in range(0, len(audio), block):
            self._frames.append(audio[i:i + block].reshape(-1, 1))

    def stop(self):
        frames, self._frames = self._frames, []
        self.recording = False
        return np.concatenate(frames).ravel() if frames else None

    blocks_so_far = flow.Recorder.blocks_so_far


class _WorkerCase(unittest.TestCase):
    """The real FlowApp with both workers, a fake recorder and a fake engine."""

    def setUp(self):
        self.typed = []
        for name, value in {
                "_focused_app_info": lambda: ("TextEdit", "com.apple.TextEdit", 4242),
                "_focused_app_name": lambda: "TextEdit",
                "insert_text": lambda text, _cfg: self.typed.append(text.strip()) or True,
                "_clip_set": mock.Mock(), "_pbcopy": mock.Mock(),
                "_clear_mlx_cache": mock.Mock(return_value=0),
                "play": lambda *_a, **_k: None}.items():
            patch = mock.patch.object(flow, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def _app(self, engine, **cfg):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = {**flow.DEFAULT_CONFIG, "play_sounds": False, "mode": "hold", "cleanup": "none",
                   "learn_from_edits": False, "history_enabled": False, "learn_vocab": False,
                   "context_awareness": False, "fuzzy_correct": False, "smart_format": False,
                   **cfg}
        app._state_lock, app._transcribe_lock = threading.RLock(), flow._GpuLock()
        app._capture_q, app._work_q = queue.SimpleQueue(), queue.Queue(maxsize=5)
        app._capture_requested = app._locked = app._key_down = False
        app._capture_generation = 0
        app._record_started = 0.0
        app._processing_started = None
        app._wake_warm_event = threading.Event()
        app._wake_warm_token, app._repair_preload_token = object(), object()
        app._idle_warm_token = object()
        app._undo_stack = []
        for name in ("_preload_pipeline", "_record_history", "_record_usage_stats",
                     "_remember_insertion", "_set_status"):
            setattr(app, name, mock.Mock())
        app._refresh_audio_if_pending = mock.Mock(return_value=True)
        app.recorder, app.transcriber = Recorder(), engine
        for target in (app._capture_worker, app._transcription_worker):
            threading.Thread(target=target, daemon=True).start()
        self.addCleanup(lambda: (app._capture_q.put(None), app._work_q.put(None)))
        return app

    def _dictate(self, app, *parts, before_release=None):
        """Speaks the parts, waiting after each until the worker has seen to it."""
        out, done = io.StringIO(), len(self.typed)
        with redirect_stdout(out):
            app._request_capture(True)
            self.assertTrue(_wait(lambda: app.recorder.recording))
            for part in parts:
                app.recorder.say(part)
                time.sleep(0.08)
            if before_release is not None:
                before_release()
            app._request_capture(False)
            self.assertTrue(_wait(lambda: len(self.typed) > done), out.getvalue())
            self.assertTrue(_wait(lambda: app._work_q.unfinished_tasks == 0))
        return out.getvalue()

    def _kinds(self, engine):
        return [kind for kind, _n in engine.calls]


class WorkAheadTests(_WorkerCase):
    LONG = (0.6, voice(2.0, pitch=100), 0.2, voice(2.0, pitch=200), 0.2,
            voice(2.0, pitch=140), 0.2, voice(1.0, pitch=240), 0.5)

    def test_a_long_clip_finds_its_transcript(self):
        app = self._app(Engine())
        log = self._dictate(app, clip(*self.LONG), room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone100 tone200 tone140 tone240"])
        self.assertEqual(self._kinds(app.transcriber), ["ahead", "clip"])
        self.assertLess(app.transcriber.calls[1][1], 6.6 * RATE)        # only its end, again
        self.assertIn(" ahead=0.", log)

    def test_a_short_clip_is_heard_whole_when_it_is_complete(self):
        app = self._app(Engine())
        self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3, seed=9))
        self.assertEqual(self.typed, ["tone140"])
        self.assertEqual(app.transcriber.calls[1], ("clip", int(2.4 * RATE)))

    def test_a_short_clip_is_typed_as_heard_in_the_pause(self):
        # A second of silence more moves a comma or changes a small word. By then the
        # cleanup has seen the first version. But a word more is never passed over.
        for heard_later, typed in (
                (lambda s: s.replace(" ", ", ", 1), "tone100 tone200 tone140"),
                (lambda s: s.replace("tone100", "tone120"), "tone100 tone200 tone140"),
                (lambda s: "tone80 " + s, "tone80 tone100 tone200 tone140"),
                (lambda s: s.replace("tone140", "tone160"), "tone100 tone200 tone160")):
            app = self._app(Engine())
            engine, hear = app.transcriber, app.transcriber.transcribe

            def transcribe(audio, **kw):
                heard = hear(audio, **kw)
                if engine.calls[-1][0] == "clip":
                    later = flow.Transcript(heard_later(heard))
                    later.last_at, heard = heard.last_at, later
                return heard
            engine.transcribe = transcribe
            self.typed.clear()
            log = self._dictate(app, clip(0.6, voice(0.8, pitch=100), 0.2, voice(0.8, pitch=200),
                                          0.2, voice(0.8, pitch=140), 0.5), room(0.3, seed=9))
            with self.subTest(typed):
                self.assertEqual(self.typed, [typed])
                self.assertEqual(engine.calls[-1][1], int(4.2 * RATE))      # all of it, again
                self.assertIn(" ahead=0.", log)

    def test_a_finished_clip_that_comes_back_empty_is_not_believed(self):
        for heard_later, typed in ((lambda _s: "", "tone100 tone200 tone140 tone240"),
                                   (lambda s: s.split()[-1], "tone100 tone200 tone140 tone240"),
                                   (lambda s: s.split(" ", 1)[1], "tone200 tone140 tone240")):
            app = self._app(Engine())
            engine, hear = app.transcriber, app.transcriber.transcribe

            def transcribe(audio, **kw):
                heard = hear(audio, **kw)
                if engine.calls[-1][0] == "clip":
                    later = flow.Transcript(heard_later(heard))
                    later.last_at, heard = heard.last_at - 1.0, later
                return heard
            engine.transcribe = transcribe
            self.typed.clear()
            log = self._dictate(app, clip(0.6, voice(0.8, pitch=100), 0.2, voice(0.8, pitch=200), 0.2,
                                          voice(0.8, pitch=140), 0.2, voice(0.8, pitch=240), 0.5),
                                room(0.3, seed=9))
            with self.subTest(typed):
                self.assertEqual(self.typed, [typed])
                self.assertEqual("words fewer" in log, typed.startswith("tone100"))

    def test_words_after_the_pause_are_never_lost(self):
        for before, text in ((self.LONG, "tone100 tone200 tone140 tone240 "),
                             ((0.6, voice(1.0), 0.5), "tone140 ")):
            for tail in (voice(0.2, pitch=180), voice(0.15, 0.03, pitch=180),
                         np.concatenate([voice(0.4, pitch=180), room(0.4)])):
                self.typed.clear()
                app = self._app(Engine())
                self._dictate(app, clip(*before), tail)
                self.assertEqual(self.typed, [text + "tone180"])

    def test_a_word_only_the_model_hears_is_not_lost_either(self):
        # Softer than the listener can tell from the room: the check of the end has it.
        app = self._app(Engine())
        with mock.patch.object(flow._Pauses, "holds", lambda self: self._mark is not None):
            self._dictate(app, clip(*self.LONG), voice(0.2, pitch=180), room(0.2))
        self.assertEqual(self.typed, ["tone100 tone200 tone140 tone240 tone180"])
        self.assertEqual(self._kinds(app.transcriber), ["ahead", "clip", "clip"])

    def test_the_same_word_once_more_is_another_word(self):
        app = self._app(Engine())
        with mock.patch.object(flow._Pauses, "holds", lambda self: self._mark is not None):
            self._dictate(app, clip(*self.LONG, voice(0.3, pitch=240), 0.5),
                          voice(0.3, pitch=240), room(0.2))
        self.assertEqual(self.typed, ["tone100 tone200 tone140 tone240 tone240 tone240"])

    def test_the_last_word_has_to_be_the_same_one(self):
        # The pass began inside the last word, too soft for the listener, and missed it:
        # "no, no" and "no, no, no" end alike, and none of them began behind the pause.
        app = self._app(Engine())
        audio = clip(*self.LONG, voice(0.3, pitch=240), 0.3, voice(0.3, pitch=240), 0.4)
        cut = len(audio) - int(0.6 * RATE)
        pauses = flow._Pauses()
        pauses.hear(audio[:cut])
        pauses.mark()
        early = flow.Transcript("tone100 tone200 tone140 tone240 tone240")
        early.last_at = app.transcriber.transcribe(audio[:-int(0.8 * RATE)]).last_at
        with mock.patch.object(flow._Pauses, "holds", lambda self: True):
            app._ahead = (pauses, audio[:cut], early, 0.0, flow._Kept())
            self.assertIsNone(app._heard_ahead(audio))

    def test_a_short_clip_does_not_wait_for_a_pass_it_will_not_use(self):
        app = self._app(Engine(seconds=0.6))
        engine = app.transcriber
        released = []

        def release():
            self.assertTrue(_wait(lambda: engine.calls))
            engine.seconds = 0.0
            released.append(time.monotonic())
        self._dictate(app, clip(0.6, voice(1.0), 0.5), before_release=release)
        self.assertLess(time.monotonic() - released[0], 0.4)
        self.assertEqual((self.typed, engine.given_up), (["tone140"], 1))

    def test_talking_on_ends_the_pass_at_its_next_step(self):
        app = self._app(Engine(seconds=5.0))
        app.transcriber.seconds, slow = 5.0, app.transcriber

        def fast_again():
            self.assertTrue(_wait(lambda: slow.given_up == 1, 1.0))
            slow.seconds = 0.0
        started = time.monotonic()
        self._dictate(app, clip(0.6, voice(1.0), 0.5), voice(0.5, pitch=180),
                      before_release=fast_again)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.typed, ["tone140 tone180"])
        self.assertEqual(self._kinds(slow), ["ahead", "clip"])

    def test_a_pass_that_is_still_right_is_finished_not_repeated(self):
        app = self._app(Engine(seconds=0.4))
        engine = app.transcriber
        self._dictate(app, clip(*self.LONG), before_release=lambda: self.assertEqual(
            self._kinds(engine), ["ahead"]))
        self.assertEqual(self.typed, ["tone100 tone200 tone140 tone240"])
        self.assertEqual((self._kinds(engine), engine.given_up), (["ahead", "clip"], 0))
        self.assertLess(engine.calls[1][1], 6.6 * RATE)

    def test_switched_off_or_with_another_engine_nothing_runs_early(self):
        other = Engine()
        other.can_work_ahead = False                 # Windows, faster-whisper
        for engine, cfg in ((Engine(), {"work_in_pauses": False}), (other, {})):
            self.typed.clear()
            app = self._app(engine, **cfg)
            log = self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3))
            self.assertEqual((self.typed, self._kinds(engine)), (["tone140"], ["clip"]))
            self.assertNotIn("ahead", log)

    def test_trouble_costs_nothing_and_ends_it(self):
        class Broken(Engine):
            def transcribe(self, audio, **kw):
                if getattr(flow._AHEAD, "wanted", None) is not None:
                    self.calls.append(("ahead", len(audio)))
                    raise RuntimeError("Metal")
                return super().transcribe(audio, **kw)
        app = self._app(Broken())
        for _ in range(2):
            log = self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3))
        self.assertEqual(self.typed, ["tone140", "tone140"])
        self.assertEqual(self._kinds(app.transcriber), ["ahead", "clip", "clip"])
        self.assertNotIn("failed", log)

    def test_only_this_very_recording_may_use_it(self):
        app = self._app(Engine())
        heard = clip(0.6, voice(1.0), 0.5)
        pauses = flow._Pauses()
        pauses.hear(heard)
        pauses.mark()
        full = np.concatenate([heard, room(0.3, seed=9)])
        for audio, fits in ((full, True), (full[1:], False), (full * 1.01, False),
                            (heard[:-1600], False)):
            app._ahead = (pauses, heard, "tone140", 0.0, flow._Kept())
            self.assertEqual(app._heard_ahead(audio), ("tone140", 0.0) if fits else None)
            self.assertIsNone(app._heard_ahead(audio))         # and only once

    def test_a_clip_does_not_wait_for_the_next_look(self):
        app = self._app(Engine())
        started = []

        def wait():
            with app._work_q.not_empty:
                pass
            started.append(time.monotonic())
            app._wait_for_clip(5.0)
            started.append(time.monotonic())
        app.transcriber = types.SimpleNamespace()               # keep the worker out of it
        app._work_q = queue.Queue()
        thread = threading.Thread(target=wait)
        thread.start()
        time.sleep(0.05)
        app._work_q.put("clip")
        thread.join(2)
        self.assertLess(started[1] - started[0], 0.5)
        app._wait_for_clip(5.0)                                 # already there: at once

    def test_the_cleanup_model_is_asked_the_final_question(self):
        asked, kept = [], []

        class Repairer:
            takes_draft, answers = True, None

            def generate_chat(self, messages, **kw):
                kept.append(self.answers)
                asked.append((getattr(flow._AHEAD, "wanted", None) is not None, messages, kw))
                return messages[-1]["content"]
        for name, value in (("_LOCAL_REPAIRER", Repairer()),
                            ("_get_local_repairer", lambda _repo: flow._LOCAL_REPAIRER),
                            ("load_correction_examples", dict), ("distinctive_terms", lambda *_a, **_k: [])):
            patch = mock.patch.object(flow, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        app = self._app(Engine(), cleanup="local")
        self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3, seed=9))
        self.assertEqual([early for early, _m, _k in asked], [True, False])
        self.assertEqual(asked[0][1:], asked[1][1:])            # word for word the same
        self.assertIsNotNone(kept[0])                           # it remembers, ...
        self.assertIs(kept[0], kept[1])
        self.assertIsNone(flow._LOCAL_REPAIRER.answers)         # ... until the text is typed

    def test_the_finished_clip_is_one_that_somebody_waits_for(self):
        app = self._app(Engine())                               # (else the judge takes its time)
        with mock.patch.object(flow, "clean", side_effect=flow.clean) as clean:
            self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3, seed=9))
        self.assertEqual([call.kwargs.get("waiting") for call in clean.call_args_list], [True])

    def test_the_judge_gives_way_to_the_key(self):
        # Its questions come last in a pause. With the key up the finished clip has a little time
        # for them itself, so it does not wait until all of them are answered.
        passes, rep = [], flow._LocalRepairer.__new__(flow._LocalRepairer)

        def gains(part, _read):
            passes.append("ahead" if getattr(flow._AHEAD, "wanted", None) is not None else "clip")
            time.sleep(0.02)
            return [-9.0] * len(part)
        words = {}
        rep.answers, rep._gains = None, gains
        rep.generate_chat = lambda messages, **_kw: messages[-1]["content"]
        rep.tokenizer = types.SimpleNamespace(encode=lambda text, add_special_tokens: [
            words.setdefault(w, len(words)) for w in text.split()])
        long = [(" ".join(f"{n}-{i}" for i in range(100)), [(0, 3, "x")]) for n in range(40)]
        for name, value in (("_LOCAL_REPAIRER", rep), ("_get_local_repairer", lambda _repo: rep),
                            ("load_correction_examples", dict), ("distinctive_terms", lambda *_a, **_k: []),
                            ("_second_look", lambda _said, text, weigh: weigh(long) and text)):
            patch = mock.patch.object(flow, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        app = self._app(Engine(), cleanup="local")
        self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3, seed=9),
                      before_release=lambda: self.assertTrue(_wait(lambda: len(passes) > 2)))
        self.assertLess(passes.count("ahead"), 30)              # of 40 (0.16 s and the key was up)
        self.assertIn(passes.count("clip"), (1, 2))             # as many as there is time for
        self.assertEqual(self.typed, ["Tone140"])

    def test_memory_goes_back_bit_by_bit_while_the_mic_is_on(self):
        caps = [99]
        fake = types.SimpleNamespace(set_cache_limit=lambda n: (caps.append(n), caps[-2])[1])
        app = self._app(Engine())
        with mock.patch.dict(sys.modules, {"mlx.core": fake}):
            self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3), before_release=lambda: (
                self.assertEqual(caps, [99, 128 * 2 ** 20])))
        self.assertEqual(caps, [99, 128 * 2 ** 20, 99])         # as before, for the clip

    def test_after_a_break_the_models_are_woken_first(self):
        order = []

        class Sleepy(Engine):
            def page_in(self):
                order.append("page_in")

            def transcribe(self, audio, **kw):
                order.append("pass")
                return super().transcribe(audio, **kw)
        app = self._app(Sleepy())
        app._transcribe_lock.released_at = time.monotonic() - 60
        self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3))
        self.assertEqual(order, ["page_in", "pass", "pass"])

    def test_the_next_recording_starts_while_this_clip_is_in_the_works(self):
        app = self._app(Engine(seconds=0.25))
        with _quiet():
            for pitch in (100, 200):
                app._request_capture(True)
                self.assertTrue(_wait(lambda: app.recorder.recording))
                app.recorder.say(clip(0.6, voice(1.0, pitch=pitch), 0.5))
                time.sleep(0.05)
                app._request_capture(False)
                self.assertTrue(_wait(lambda: not app.recorder.recording))
            self.assertTrue(_wait(lambda: len(self.typed) == 2))
        self.assertEqual(self.typed, ["tone100", "tone200"])

    def test_not_for_writing_styles(self):
        app = self._app(Engine(), cleanup="local", style="polish")
        with (mock.patch.object(flow, "_LOCAL_REPAIRER", object()),
              mock.patch.object(flow, "clean") as clean):
            app._clean_ahead("hello")
        clean.assert_not_called()

    def test_a_tap_and_a_new_recording_right_after(self):
        app = self._app(Engine(seconds=0.05))
        with _quiet():
            for _ in range(8):
                app._request_capture(True)
                self.assertTrue(_wait(lambda: app.recorder.recording))
                app.recorder.say(room(0.1))                     # too short: ignored
                app._request_capture(False)
                self.assertTrue(_wait(lambda: not app.recorder.recording))
        self._dictate(app, clip(0.6, voice(1.0), 0.5), room(0.3))
        self.assertEqual(self.typed, ["tone140"])


class Sentences(Engine):
    """As Engine, but what stands between two pauses of 0.4 s is a sentence, and it says when
    each word began. `deaf`: a word that begins within 0.3 s of the start is missed."""

    def __init__(self, seconds=0.0, deaf=False):
        super().__init__(seconds)
        self.deaf = deaf

    def transcribe(self, audio, prompt=None, hotwords=None):
        super().transcribe(audio, prompt, hotwords)
        loud = np.abs(audio[:len(audio) // 160 * 160]).reshape(-1, 160).max(axis=1) > 0.008
        runs = []
        for i in np.flatnonzero(loud):
            if runs and i - runs[-1][1] < 5:
                runs[-1][1] = i
            else:
                runs.append([i, i])
        words = []
        for k, (start, end) in enumerate(runs):
            sound = audio[start * 160:(end + 1) * 160]
            word = f"tone{round((np.argmax(np.abs(np.fft.rfft(sound, RATE))[60:400]) + 60) / 20) * 20}"
            if k == 0 or start - runs[k - 1][1] >= 40:
                word = word.capitalize()
                if words:
                    words[-1] = (words[-1][0] + ".", words[-1][1])
            words.append((word, start / 100))
        if words:
            words[-1] = (words[-1][0] + ".", words[-1][1])
        if self.deaf and words and words[0][1] < 0.3 and len(audio) < 12 * RATE:
            words = words[1:]
        heard = flow.Transcript(" ".join(w for w, _at in words))
        heard.words, heard.pauses = tuple(words), flow._sentence_pauses(words)
        heard.last_at = words[-1][1] if words else 0.0
        return heard


def talk(*pitches, pause=0.7):
    """A sentence for every tuple of pitches, 1.2 s a word, `pause` seconds between them."""
    parts = [0.6]
    for sentence in pitches:
        for pitch in sentence:
            parts += [voice(1.2, pitch=pitch), 0.15]
        parts[-1] = pause
    return clip(*parts)


def said(*pitches):
    return " ".join(" ".join(f"tone{p}" for p in sentence).capitalize() + "." for sentence in pitches)


class KeptSentencesTests(_WorkerCase):
    """In a long dictation finished sentences are kept, and only the rest is heard again."""

    TALK = ((100, 200, 140), (240, 180, 120), (300, 100, 260), (140, 220, 160), (200, 280, 120))

    def _parts(self, *sentences, **kw):
        """The same talk in steps of a sentence: the worker sees to every pause."""
        whole, out, at = talk(*sentences, **kw), [], 0
        for k in range(1, len(sentences) + 1):
            end = len(talk(*sentences[:k], **kw))
            out.append(whole[at:end])
            at = end
        return out

    def test_only_the_rest_is_heard_at_the_end(self):
        app = self._app(Sentences())
        log = self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed, [said(*self.TALK)])
        lengths = [n / RATE for kind, n in app.transcriber.calls if kind == "clip"]
        self.assertTrue(lengths and max(lengths) < 7, lengths)             # of 23 s
        self.assertRegex(log, r" ahead=0\.\d+s kept=\d+\.\ds")

    def test_the_model_for_many_languages_hears_everything_from_the_beginning(self):
        app = self._app(Sentences())
        app.transcriber.model_name = "mlx-community/parakeet-tdt-0.6b-v3"
        log = self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed, [said(*self.TALK)])
        self.assertRegex(log, r" ahead=0\.\d+s")
        self.assertNotIn(" kept=", log)

    def test_the_key_comes_up_in_the_middle_of_a_word(self):
        app = self._app(Sentences())
        whole = talk(*self.TALK)
        end = len(talk(*self.TALK[:4])) + int(0.8 * RATE)
        parts = self._parts(*self.TALK)
        log = self._dictate(app, *parts[:4], whole[len(talk(*self.TALK[:4])):end])
        self.assertEqual(self.typed, [said(*self.TALK[:4], (200,))])
        self.assertLess(app.transcriber.calls[-1][1], 13 * RATE)
        self.assertRegex(log, r" ahead=no kept=\d+\.\ds")

    def test_a_first_word_the_model_misses_behind_a_cut_is_not_lost(self):
        app = self._app(Sentences(deaf=True))
        self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed, [said(*self.TALK)])

    def test_a_pass_goes_on_while_you_talk_and_ends_with_the_key(self):
        app = self._app(Sentences())
        engine, (first, *more) = app.transcriber, self._parts(*self.TALK)

        def slow():
            engine.seconds = 0.4
            app.recorder.say(more[-1])
            self.assertTrue(_wait(lambda: engine.calls[-1][1] > 0 and len(engine.calls) > n))
            app.recorder.say(voice(0.5, pitch=300))         # talking on: out of date now
            time.sleep(0.1)
            self.assertEqual(engine.given_up, 0)            # ... but still worth it
            engine.seconds = 0.0
        out = io.StringIO()
        with redirect_stdout(out):
            app._request_capture(True)
            self.assertTrue(_wait(lambda: app.recorder.recording))
            for part in (first, *more[:-1]):
                app.recorder.say(part)
                time.sleep(0.08)
            app.recorder.say(room(0.05))
            n = len(engine.calls)
            with mock.patch.object(flow.FlowApp, "_HEAR_WHOLE_SECONDS", 1.0):
                slow()
                app._request_capture(False)
                started = time.monotonic()
                self.assertTrue(_wait(lambda: self.typed))
        self.assertLess(time.monotonic() - started, 0.3)
        self.assertEqual(engine.given_up, 1)
        self.assertEqual(self.typed, [said(*self.TALK[:-1], self.TALK[-1], (300,))])

    def test_only_this_very_recording_may_use_what_was_kept(self):
        app = self._app(Sentences())
        heard = talk(*self.TALK)
        kept = flow._Kept(9 * RATE, "Kept.", (), (), flow._Kept())
        for audio, fits in ((heard, True), (heard * 1.01, False), (heard[RATE:], False)):
            app._kept = (heard, kept)
            got = app._hear_rest(audio)
            self.assertEqual(got is not None and got.startswith("Kept. "), fits)
            self.assertIsNone(app._hear_rest(audio))                       # and only once

    def test_trouble_with_it_costs_no_words(self):
        app = self._app(Sentences())
        with mock.patch.object(flow._Kept, "further", side_effect=RuntimeError("no")):
            log = self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed, [said(*self.TALK)])
        self.assertIn("working in pauses failed", log)

    def _with_a_bad_cut(self, then):
        """A dictation with a cut that turns out bad: the pass from there misses its first word,
        and `then` comes during the one from the beginning. -> (log, seconds heard by each pass)"""
        self.app, heard = self._app(Sentences(deaf=True)), []
        whole, hear = talk(*self.TALK[:2], (300,)), self.app.transcriber.transcribe

        def transcribe(audio, **kw):
            heard.append(round(len(audio) / RATE))
            self.app.transcriber.seconds = 0.25 if heard == [10, 7, 12] else 0.0
            return hear(audio, **kw)
        self.app.transcriber.transcribe = transcribe

        def release():
            self.app.recorder.say(whole[int(9.8 * RATE):])
            self.assertTrue(_wait(lambda: len(heard) == 3))
            then()
        return self._dictate(self.app, whole[:int(9.8 * RATE)], before_release=release), heard

    def test_a_refused_cut_is_not_tried_again_at_the_end(self):
        # You talk on and let go: the pass from the beginning is given up. Only that is repeated.
        _log, heard = self._with_a_bad_cut(lambda: self.app.recorder.say(voice(0.4, pitch=220)))
        self.assertEqual(self.typed, [said(*self.TALK[:2], (300,), (220,))])
        self.assertEqual((heard, self.app.transcriber.given_up), ([10, 7, 12, 12], 1))

    def test_the_pass_behind_a_refused_cut_is_finished_if_nothing_more_was_said(self):
        log, heard = self._with_a_bad_cut(lambda: None)
        self.assertEqual(self.typed, [said(*self.TALK[:2], (300,))])
        self.assertEqual((heard[:3], self.app.transcriber.given_up), ([10, 7, 12], 0))
        self.assertTrue(len(heard) == 4 and heard[3] < 7, heard)          # only its end, again
        self.assertIn(" ahead=0.", log)

    def test_a_short_rest_does_not_wait_for_a_pass_it_will_not_use(self):
        app = self._app(Sentences())
        engine, (*parts, last) = app.transcriber, self._parts(*self.TALK[:4], (300,))
        released = []

        def release():
            engine.seconds, n = 0.6, len(engine.calls)
            app.recorder.say(last)
            self.assertTrue(_wait(lambda: len(engine.calls) > n))
            engine.seconds = 0.0
            released.append(time.monotonic())
        self._dictate(app, *parts, before_release=release)
        self.assertLess(time.monotonic() - released[0], 0.4)
        self.assertEqual((self.typed, engine.given_up), ([said(*self.TALK[:4], (300,))], 1))
        self.assertLess(engine.calls[-1][1], 8 * RATE)

    def test_behind_two_bad_cuts_it_listens_from_the_beginning(self):
        app, kept = self._app(Sentences()), flow._Kept()
        for n in range(1, 8):
            kept = flow._Kept(n * RATE, "Kept.", (), ("other", "words"), kept)
        got, heard = app._hear_from(kept, talk(*self.TALK))
        self.assertEqual((got.at, got.before, got.tried), (0, None, 7 * RATE))
        self.assertEqual(heard, said(*self.TALK))
        self.assertEqual(len(app.transcriber.calls), 3)

    def test_a_rest_that_begins_otherwise_in_the_end_is_not_typed(self):
        audio = talk(*self.TALK)
        kept = flow._Kept(20 * RATE, "Kept.", (), ("and", "slept"), flow._Kept())
        for end, typed in (("And slept so well.", "Kept. And slept so well."),
                           ("Slept so well.", None)):
            pauses = flow._Pauses()
            pauses.hear(audio[:-1600])
            pauses.mark()
            app = self._app(types.SimpleNamespace(transcribe=lambda _a, end=end: end))
            app._ahead = (pauses, audio[:-1600], "And slept well.", 0.0, kept)
            self.assertEqual(app._heard_ahead(audio), typed and (typed, 0.0))

    def test_it_goes_on_after_two_minutes(self):
        app = self._app(Sentences())
        with mock.patch.object(flow.FlowApp, "_AHEAD_MAX_SECONDS", 14.0):         # instead of 120
            log = self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed, [said(*self.TALK)])
        self.assertRegex(log, r" ahead=0\.\d+s kept=1\d\.\ds")

    def test_two_long_dictations_one_right_after_the_other(self):
        app = self._app(Sentences(seconds=0.05))
        with _quiet():
            for sentences in (self.TALK, self.TALK[::-1]):
                app._request_capture(True)
                self.assertTrue(_wait(lambda: app.recorder.recording))
                for part in self._parts(*sentences):
                    app.recorder.say(part)
                    time.sleep(0.03)                            # sometimes too little for the pass
                app._request_capture(False)
                self.assertTrue(_wait(lambda: not app.recorder.recording))
            self.assertTrue(_wait(lambda: len(self.typed) == 2))
        self.assertEqual(self.typed, [said(*self.TALK), said(*self.TALK[::-1])])

    def test_nothing_is_left_behind(self):
        for trouble in (False, True):
            app = self._app(Sentences())
            hear = app.transcriber.transcribe

            def transcribe(audio, **kw):
                if trouble and app._kept and app._kept[1].at and len(app.transcriber.calls) == 3:
                    app.transcriber.calls.append(("failed", 0))
                    raise RuntimeError("Metal")
                return hear(audio, **kw)
            app.transcriber.transcribe = transcribe
            self.typed.clear()
            log = self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
            self.assertEqual((self.typed, app._ahead, app._kept), ([said(*self.TALK)], None, None))
            self.assertEqual(("in pauses failed" in log, " kept=" in log), (trouble, not trouble))

    def test_what_was_tidied_up_while_you_talked_counts_at_the_end(self):
        asked = []

        class Repairer:
            takes_draft, answers = True, None

            def generate_chat(self, messages, **_kw):
                text = messages[-1]["content"]
                if self.answers and text in self.answers:
                    return self.answers[text]
                asked.append(this := [len(text.split()), "given up"])
                until = time.monotonic() + 0.15
                while time.monotonic() < until:
                    flow._stop_if_unwanted()
                    time.sleep(0.001)
                this[1] = "done"
                if self.answers is not None:
                    self.answers[text] = text
                return text
        for name, value in (("_LOCAL_REPAIRER", Repairer()), ("load_correction_examples", dict),
                            ("_get_local_repairer", lambda _repo: flow._LOCAL_REPAIRER),
                            ("distinctive_terms", lambda *_a, **_k: [])):
            patch = mock.patch.object(flow, name, value)
            patch.start()
            self.addCleanup(patch.stop)

        def fast(n, start):              # n sentences of 12 words each, 4.4 s
            return clip(*(x for k in range(n) for w in range(12) for x in (
                voice(0.2, pitch=100 + 20 * ((start + k + w) % 10)), 0.1 if w < 11 else 0.8)))
        app = self._app(Sentences(), cleanup="local")

        def talk_on():
            self.assertTrue(_wait(lambda: asked))
            app.recorder.say(voice(0.2, pitch=300))             # in the middle of the first piece
            self.assertTrue(_wait(lambda: len(asked) == 2))
            app.recorder.say(clip(0.1, fast(3, 5)))
            self.assertTrue(_wait(lambda: len(asked) == 5 and asked[-1][1] == "done"))
        self._dictate(app, clip(0.6, fast(4, 0)), before_release=talk_on)
        # The first is finished, the last given up, and at the end nothing is left to ask.
        self.assertEqual(asked, [[24, "done"], [24, "given up"], [24, "done"], [25, "done"],
                                 [12, "done"]])

    def test_finished_pieces_are_tidied_up_while_you_talk(self):
        ended = []

        class Repairer:
            takes_draft, answers = True, None

            def generate_chat(self, messages, **_kw):
                text = messages[-1]["content"]
                until = time.monotonic() + 0.15
                while time.monotonic() < until:
                    try:
                        flow._stop_if_unwanted()
                    except BaseException:
                        ended.append(("given up", text))
                        raise
                    time.sleep(0.001)
                ended.append(("done", text))
                return text
        text = " ".join(f"This is sentence number {n} and it has exactly eleven words." for n in "abcdefg")
        flow._AHEAD.wanted = lambda: getattr(flow._AHEAD, "settled", False)     # talking again
        self.addCleanup(setattr, flow._AHEAD, "wanted", None)
        with mock.patch.object(flow, "_get_local_repairer", lambda _repo: Repairer()), \
                mock.patch.object(flow, "load_correction_examples", dict), \
                mock.patch.object(flow, "distinctive_terms", lambda *_a, **_k: []):
            with self.assertRaises(flow._TalkedOn):
                flow.local_repair(text, dict(flow.DEFAULT_CONFIG))
        pieces = flow._in_pieces(text)
        self.assertEqual(ended, [("done", p) for p in pieces[:-1]] + [("given up", pieces[-1])])


class KeptTests(unittest.TestCase):
    """_Kept: where a finished sentence ends, and what is kept of it."""

    def _heard(self, *words):
        heard = flow.Transcript(" ".join(w for w, _at in words))
        heard.words, heard.last_at = tuple(words), words[-1][1]
        heard.pauses = flow._sentence_pauses(words)
        return heard

    def _pauses(self, audio):
        pauses = flow._Pauses()
        pauses.hear(audio)
        return pauses

    def _further(self, kept, heard, audio):
        return kept.further(heard, len(audio), self._pauses(audio))

    WORDS = (("We", 0.6), ("went", 2.6), ("home.", 4.6), ("And", 6.6), ("slept", 7.6), ("well.", 8.4))

    def _audio(self, gap=1.0):
        return clip(0.6, voice(5.0), gap, voice(4.0 - gap), 0.6)

    def test_up_to_the_last_finished_sentence(self):
        kept = self._further(flow._Kept(), self._heard(*self.WORDS), self._audio())
        self.assertEqual((kept.text, kept.behind), ("We went home.", ("and", "slept")))
        self.assertTrue(6.2 < kept.at / RATE < 6.6, kept.at / RATE)     # shortly before "And"
        self.assertEqual(kept.pauses, ((["home"], ["and", "slept"]),))
        self.assertTrue(kept.fits("And slept well."))
        self.assertFalse(kept.fits("Slept well."))
        self.assertFalse(kept.fits(""))
        whole = kept.join(self._heard(("And", 0.2), ("slept.", 1.2), ("Well.", 2.2), ("So.", 3.2)))
        self.assertEqual(whole, "We went home. And slept. Well. So.")
        self.assertEqual(whole.pauses, (*kept.pauses, (["slept"], ["well", "so"])))
        self.assertAlmostEqual(whole.last_at, kept.at / RATE + 3.2)

    def test_a_place_that_was_heard_again_is_not_settled(self):
        # The model may not go blank there next time. What is in front of it is fine.
        heard = self._heard(*self.WORDS)
        for mended, text in ((3.0, ""), (7.5, "We went home.")):
            heard.mended = mended
            self.assertEqual(self._further(flow._Kept(), heard, self._audio()).text, text)

    def test_a_cut_behind_a_cut_goes_by_its_own_seconds(self):
        first = flow._Kept(100 * RATE, "Before.", (), ("we", "went"), flow._Kept())
        audio = np.concatenate([talk((100,), pause=98.2), self._audio()])         # from 100 s on
        self.assertEqual(len(audio) - len(self._audio()), 100 * RATE)
        heard, pauses = self._heard(*self.WORDS), self._pauses(audio)
        self.assertIs(first.further(heard, 108 * RATE, pauses), first)            # "And": 106.6 s
        kept = first.further(heard, len(audio), pauses)
        self.assertEqual((kept.text, kept.before), ("Before. We went home.", first))
        self.assertTrue(106.2 < kept.at / RATE < 106.6, kept.at / RATE)

    def test_what_comes_behind_a_cut_has_to_be_told_apart(self):
        # "No, no, no" without its first word begins like "no, no", too.
        for more, behind in ((("No,", "no,", "no,", "we"), ("no", "no", "no", "we")),
                             (("No,", "no,", "no"), None), (("Okay.",), None)):
            heard = self._heard(*self.WORDS[:3], *((w, 6.6 + 0.4 * i) for i, w in enumerate(more)))
            kept = self._further(flow._Kept(), heard, self._audio())
            self.assertEqual(kept.behind, behind or ())
        kept = flow._Kept(RATE, "So.", (), ("no", "no", "no", "we"), flow._Kept())
        self.assertFalse(kept.fits("No, no, we can't."))

    def test_the_three_signs_have_to_agree(self):
        first = flow._Kept()
        swap = lambda i, w: [*self.WORDS[:i], w, *self.WORDS[i + 1:]]
        for words, audio in (
                (swap(2, ("home", 4.6)), self._audio()),                # no period
                (swap(3, ("and", 6.6)), self._audio()),                 # no capital
                (swap(2, ("home.", 6.2)), self._audio()),               # said without a pause
                (self.WORDS, self._audio(gap=0.05)),                    # it was never quiet
                (self.WORDS[:4], clip(0.6, voice(5.0), 1.0, voice(0.6), 0.1)),   # too fresh
                ([(w, at / 2) for w, at in self.WORDS], self._audio())):         # too short
            self.assertIs(self._further(first, self._heard(*words), audio), first)

    def test_what_came_in_during_the_pass_does_not_count_as_heard(self):
        first, heard, audio = flow._Kept(), self._heard(*self.WORDS), self._audio()
        pauses = self._pauses(audio)                            # it went on recording meanwhile
        self.assertIs(first.further(heard, int(8.0 * RATE), pauses), first)    # "And" at 6.6 s
        self.assertIsNot(first.further(heard, int(8.2 * RATE), pauses), first)

    def test_without_times_nothing_is_kept(self):
        first = flow._Kept()
        self.assertIs(self._further(first, "We went home. And slept well.", self._audio()), first)

    def test_a_cut_that_was_no_good_is_not_made_again(self):
        heard, audio = self._heard(*self.WORDS), self._audio()
        kept = self._further(flow._Kept(), heard, audio)
        again = kept.before._replace(tried=kept.at)
        self.assertIs(self._further(again, heard, audio), again)

    def test_what_has_a_hole_is_not_kept_and_not_believed(self):
        # The model went blank for 4 s of speech, and there is no silence to cut off in front.
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        engine.normalize = False
        audio = clip(0.1, *[x for _ in range(4) for x in (voice(1.8), 0.2)], 0.5, voice(3.0), 0.3)
        whole = [("We", 0.1), ("went", 1.1), ("home.", 2.1), ("And", 4.1), ("slept", 5.1),
                 ("well.", 7.1), ("Then", 8.7), ("it", 9.7), ("rained.", 10.7)]
        behind = flow._Kept(RATE, "So.", (), ("we", "went"), flow._Kept())
        for words, kept_text in ((whole, "We went home. And slept well."), (whole[:2] + whole[5:], "")):
            tokens = [types.SimpleNamespace(text=" " + w, start=at, end=at + 0.9) for w, at in words]
            result = types.SimpleNamespace(text=" ".join(w for w, _at in words),
                                           sentences=[types.SimpleNamespace(tokens=tokens)])
            engine._decode = lambda _audio, result=result: result
            heard = engine.transcribe(audio)
            self.assertEqual((heard, heard.hole), (result.text, not kept_text))
            self.assertEqual(self._further(flow._Kept(), heard, audio).text, kept_text)
            self.assertEqual(behind.fits(heard), bool(kept_text))
            self.assertTrue(flow._Kept().fits(heard))       # from the beginning: it is what it is

    def test_the_words_of_a_second_decode_have_no_times(self):
        token = lambda text, start: types.SimpleNamespace(text=text, start=start)
        result = types.SimpleNamespace(sentences=[types.SimpleNamespace(
            tokens=[token(" We", 0.1), token(" we", 0.4), token("nt", 0.5), token(".", 0.6)])])
        with_pauses = flow.ParakeetTranscriber._with_pauses
        self.assertEqual(with_pauses(None, "We went.", result).words, (("We", 0.1), ("went.", 0.4)))
        self.assertEqual(with_pauses(None, "So we went.", result).words, ())


class SameQuestionTests(unittest.TestCase):
    """_LocalRepairer.generate_chat keeps an answer it gave ahead of the clip for the
    clip itself, and a call that was given up leaves its prompt cache true."""

    def _repairer(self):
        class Tokenizer:
            eos_token_ids, eos_token_id = [99], 99

            def apply_chat_template(self, messages, add_generation_prompt=False, tokenize=False):
                words = " ".join(m["content"] for m in messages).split()
                return ([len(w) for w in words] + [7] * add_generation_prompt if tokenize
                        else " ".join(words))
        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.model, rep.tokenizer, rep._cache, rep._cache_tokens = None, Tokenizer(), None, []
        rep.answers = {}            # as from key-down until the text is typed
        rep._cache_mod = types.SimpleNamespace(
            make_prompt_cache=lambda _m: types.SimpleNamespace(tokens=[], state=[]),
            can_trim_prompt_cache=lambda _c: True, cache_length=lambda c: len(c.tokens),
            trim_prompt_cache=lambda c, n: c.tokens.__delitem__(slice(len(c.tokens) - n, None)))
        rep._cache_mod.make_prompt_cache = lambda _m: Cache()
        self.fed, self.stop = [], False

        def generate(prompt, draft, max_tokens):
            rep._cache.tokens += prompt
            self.fed.append(len(prompt))
            if self.stop:
                raise flow._TalkedOn
            rep._cache.tokens += [1, 2, 3]
            return "answer " + str(len(self.fed))
        rep._generate_from_draft = generate
        rep._proofread = lambda prompt, text, known=None: generate(prompt, text, None)

        class Cache(list):
            def __init__(self):
                super().__init__([types.SimpleNamespace(state=[])])
                self.tokens = []
        fake = types.SimpleNamespace(eval=lambda *_a: None)
        patch = mock.patch.dict(sys.modules, {"mlx": types.SimpleNamespace(core=fake), "mlx.core": fake})
        patch.start()
        self.addCleanup(patch.stop)
        return rep

    def _ask(self, rep, text, system="rules one", **kw):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
        return rep.generate_chat(messages, max_tokens=9, temp=kw.pop("temp", 0.0), draft=text, **kw)

    def test_what_was_asked_ahead_is_not_worked_out_again(self):
        rep = self._repairer()
        first, second = self._ask(rep, "hello there"), self._ask(rep, "and you")
        self.assertEqual((self._ask(rep, "hello there"), self._ask(rep, "and you")),
                         (first, second))
        self.assertEqual(len(self.fed), 2)
        rep.answers = None                                      # typed: nothing is kept
        self.assertNotEqual(self._ask(rep, "hello there"), first)

    def test_it_counts_only_for_the_very_same_question(self):
        for text, system in (("hello you", "rules one"), ("hello there", "rules two")):
            rep = self._repairer()
            first = self._ask(rep, "hello there")
            self.assertNotEqual(self._ask(rep, text, system), first)
            self.assertEqual(len(self.fed), 2)

    def test_talking_on_costs_only_the_new_pieces(self):
        sentence = "The {} tank is half full and somebody should look at the pump before the {} truck comes. "
        early = "".join(sentence.format(w, w) for w in ("first", "second", "third"))
        rep = self._repairer()
        with mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep), \
                mock.patch.object(flow, "load_correction_examples", dict):
            flow.local_repair(early.strip(), dict(flow.DEFAULT_CONFIG))
            before = len(self.fed)
            self.assertEqual(before, 3)
            flow.local_repair((early + sentence.format("last", "last")).strip(), dict(flow.DEFAULT_CONFIG))
        self.assertEqual(len(self.fed) - before, 1)

    def test_a_call_given_up_leaves_a_true_cache(self):
        rep = self._repairer()
        self._ask(rep, "one two", "a bb ccc dddd")
        self.stop = True
        with self.assertRaises(flow._TalkedOn):
            self._ask(rep, "x yy", "a bb zzzzz")                # another prompt, half way
        self.stop = False
        self._ask(rep, "x yy", "a bb ccc dddd")                 # the first one again
        both = rep.tokenizer.apply_chat_template(
            [{"content": "a bb ccc dddd"}, {"content": "x yy"}], tokenize=True)
        self.assertEqual(rep._cache.tokens, both)
        self.assertEqual(rep._cache_tokens, both)
        self.assertEqual(self.fed[-1], 2 + 2 + 1)               # "ccc dddd", "x yy", the prompt end

    def test_a_text_that_grew_brings_only_its_new_words(self):
        rep = self._repairer()
        self._ask(rep, "we went home and")
        self._ask(rep, "we went home and it was late")
        self.assertEqual(self.fed, [2 + 4 + 1, 3 + 1])
        self._ask(rep, "we went out and it was late")           # a word changed: from there on
        self.assertEqual(self.fed[-1], 5 + 1)
        rep.answers = None                                      # typed: only the prompt stays
        self._ask(rep, "we went out")
        self.assertEqual(rep._cache_tokens, rep.tokenizer.apply_chat_template(
            [{"content": "rules one"}], tokenize=True))
        self.assertEqual(rep._cache.tokens, rep._cache_tokens)


class StopTests(unittest.TestCase):
    def test_an_ordinary_pass_never_stops(self):
        flow._stop_if_unwanted()

    def test_only_the_thread_that_works_ahead_is_stopped(self):
        flow._AHEAD.wanted = lambda: False
        self.addCleanup(setattr, flow._AHEAD, "wanted", None)
        with self.assertRaises(flow._TalkedOn):
            flow._stop_if_unwanted()
        ended = []
        thread = threading.Thread(target=lambda: ended.append(flow._stop_if_unwanted()))
        thread.start()
        thread.join()
        self.assertEqual(ended, [None])

    def test_no_fallback_takes_it_for_an_error(self):
        self.assertFalse(issubclass(flow._TalkedOn, Exception))

    @unittest.skipUnless(sys.platform == "darwin", "MLX")
    def test_a_long_computation_stops_in_the_middle(self):
        import mlx.core as mx
        self.addCleanup(setattr, flow._AHEAD, "wanted", None)
        given = []
        flow._AHEAD.wanted = None                        # a clip: nothing is waited for
        flow._stop_inside(mx.zeros(3), given)
        self.assertEqual(given, [])
        flow._AHEAD.wanted = lambda: True                # a pass that is still wanted
        for n in range(3):
            flow._stop_inside(mx.full(3, n), given)
            self.assertEqual([x.tolist() for x in given], [[n] * 3])     # never more on its way
        flow._AHEAD.wanted = lambda: False
        with self.assertRaises(flow._TalkedOn):
            flow._stop_inside(mx.zeros(3), given)
        self.assertEqual(given, [])                      # nothing of it stays in memory

    @unittest.skipUnless(sys.platform == "darwin", "MLX")
    def test_every_second_layer_of_the_encoder_can_stop(self):
        import mlx.core as mx
        from parakeet_mlx.attention import RelPositionMultiHeadAttention as Attention
        layers = [types.SimpleNamespace(self_attn=Attention.__new__(Attention)) for _ in range(9)]
        for layer in layers:
            object.__setattr__(layer.self_attn, "_no_grad", set())
        engine = types.SimpleNamespace(model=types.SimpleNamespace(
            encoder=types.SimpleNamespace(layers=layers)))
        flow.ParakeetTranscriber._use_fast_attention(engine)
        scores, stopped = mx.arange(2 * 3 * 5, dtype=mx.float32).reshape(1, 2, 3, 5), []
        with mock.patch.object(flow, "_stop_inside", lambda _x, given: stopped.append(given) or given.append(1)):
            for i, layer in enumerate(layers):
                got = layer.self_attn.rel_shift(scores)
                self.assertTrue(mx.array_equal(got, flow._shift_in_place(scores)))
                self.assertEqual(len(stopped), i // 2 + 1)
        self.assertEqual(stopped[-1], [])                # with the last layer it lets go of all

    @unittest.skipUnless(sys.platform == "darwin", "MLX")
    def test_the_speech_decoder_stops_between_two_steps(self):
        import mlx.core as mx
        steps = []

        def wanted():
            steps.append(1)
            return len(steps) < 3
        flow._AHEAD.wanted = wanted
        self.addCleanup(setattr, flow._AHEAD, "wanted", None)
        blank = 4
        model = types.SimpleNamespace(
            vocabulary=list("abcd"), durations=[0, 1], time_ratio=0.08, max_symbols=10,
            decoder=lambda _t, _h: (mx.zeros((1, 1, 2)), (mx.zeros((1,)), mx.zeros((1,)))),
            joint=types.SimpleNamespace(
                enc=lambda f: f, pred=lambda p: p,
                joint_net=[lambda x: mx.array([[[[0, 0, 0, 0, 9, 0, 9]]]], dtype=mx.float32)]))
        self.assertEqual(len(model.vocabulary), blank)
        with self.assertRaises(flow._TalkedOn):
            flow._tdt_greedy_decode(model, mx.zeros((1, 50, 2)))
        self.assertEqual(len(steps), 3)


if __name__ == "__main__":
    unittest.main()

"""Settled sentences are heard once more while you talk on, with more on both sides.

No model, microphone or file is touched. The engine is the one of test_work_in_pauses, which
hears every loud stretch as a word named after its pitch; here it also mishears a word as long
as it hasn't heard enough behind it.
"""

from __future__ import annotations

import queue
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402
from tests.test_work_in_pauses import (RATE, Sentences, _wait, _WorkerCase, clip, room,  # noqa: E402
                                       said, talk, voice)


class Hazy(Sentences):
    """Hears "tone340" as "tone999" until there are 12 s behind it. `blank`: a pass of over 16 s
    misses four words near its beginning."""

    def __init__(self, blank=False, **kw):
        super().__init__(**kw)
        self.blank, self.seconds_heard = blank, []

    def transcribe(self, audio, prompt=None, hotwords=None):
        self.seconds_heard.append(round(len(audio) / RATE))
        heard = super().transcribe(audio, prompt, hotwords)
        words = [(w.replace("one340", "one999") if len(audio) / RATE - at < 12 else w, at)
                 for w, at in heard.words]
        if self.blank and len(audio) > 16 * RATE:
            words[1:5] = []
        out = flow.Transcript(" ".join(w for w, _at in words))
        out.words, out.last_at = tuple(words), heard.last_at
        out.pauses = flow._sentence_pauses(words)
        return out


class HeardOnceMoreTests(_WorkerCase):
    TALK = ((100, 200, 140), (240, 180, 340), (300, 100, 260), (140, 220, 160), (200, 280, 120))
    HAZY = said(*TALK).replace("tone340", "tone999")

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(flow.FlowApp, "_ONCE_MORE_WAITS", 0.0)     # see the last test
        patch.start()
        self.addCleanup(patch.stop)

    def _parts(self, *sentences):
        whole, out, at = talk(*sentences), [], 0
        for k in range(1, len(sentences) + 1):
            end = len(talk(*sentences[:k]))
            out.append(whole[at:end])
            at = end
        return out

    def test_a_settled_word_that_was_misheard_is_put_right(self):
        app = self._app(Hazy())
        with mock.patch.object(flow.FlowApp, "_hear_once_more", lambda self, *_a: None):
            self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed.pop(), self.HAZY)            # without it
        log = self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9), before_release=lambda: (
            self.assertTrue(_wait(lambda: all(k.sure for k in app._kept[1].cuts()[1:])))))
        self.assertEqual(self.typed, [said(*self.TALK)])
        self.assertRegex(log, r" ahead=0\.\d+s kept=\d+\.\ds")

    def test_each_cut_gets_one_more_pass_and_the_end_is_heard_as_before(self):
        app = self._app(Hazy())
        self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        heard = app.transcriber.seconds_heard
        with mock.patch.object(flow.FlowApp, "_hear_once_more", lambda self, *_a: None):
            before = self._app(Hazy())
            self._dictate(before, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(heard[-1], before.transcriber.seconds_heard[-1])
        self.assertTrue(0 < len(heard) - len(before.transcriber.seconds_heard) <= 3, heard)

    def test_fewer_words_are_not_believed(self):
        app = self._app(Hazy(blank=True))
        self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed, [self.HAZY])

    def _slow(self, engine, then):
        """The dictation up to a second hearing, which takes long; then() comes meanwhile."""
        app, parts = self._app(engine), self._parts(*self.TALK)
        hear, more = engine.transcribe, []

        def transcribe(audio, **kw):
            engine.seconds = 0.0
            if app._ahead is not None:                    # the pass of this pause is done
                more.append(len(audio))
                engine.seconds = 0.4 if len(more) == 1 else 0.0
            return hear(audio, **kw)
        engine.transcribe = transcribe

        def release():
            self.assertTrue(_wait(lambda: more))
            then(app)
        started = []
        log = self._dictate(app, *parts[:3], before_release=lambda: (
            release(), started.append(time.monotonic())))
        return app, more, log, time.monotonic() - started[0]

    def test_nobody_waits_for_it(self):
        # The key comes up in the middle of it: what was settled is typed as it was.
        engine = Hazy()
        _app, more, _log, waited = self._slow(engine, lambda app: None)
        self.assertEqual(self.typed, [said(*self.TALK[:3]).replace("tone340", "tone999")])
        self.assertEqual((len(more), engine.given_up), (1, 1))
        self.assertLess(waited, 0.3)

    def test_it_goes_on_while_you_talk_and_ends_with_the_next_pause(self):
        engine = Hazy()

        def talk_on(app):
            app.recorder.say(voice(3.2, pitch=140))
            time.sleep(0.1)
            self.assertEqual(engine.given_up, 0)
            app.recorder.say(clip(0.7, seed=5))
            self.assertTrue(_wait(lambda: engine.given_up == 1, 0.2))
            self.assertTrue(_wait(lambda: app._ahead is not None and len(app._ahead[1]) > 15 * RATE))
        _app, more, _log, _waited = self._slow(engine, talk_on)
        self.assertGreaterEqual(len(more), 2)                    # tried again in that pause
        self.assertEqual(self.typed, [said(*self.TALK[:3], (140,)).replace("tone340", "tone999")])

    def test_the_model_for_many_languages_settles_nothing(self):
        app = self._app(Hazy())
        app.transcriber.model_name = "mlx-community/parakeet-tdt-0.6b-v3"
        with mock.patch.object(flow._Kept, "heard_better") as better:
            self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        better.assert_not_called()
        self.assertEqual(self.typed, [said(*self.TALK)])

    def test_somebody_who_never_pauses_is_heard_once_more_too(self):
        # A pass that began without a pause leaves nothing for the finished clip (_ahead).
        app = self._app(Hazy())
        audio = talk(*self.TALK)
        kept = flow._Kept(5 * RATE, "Tone100 tone200 tone999.", (), ("tone240", "tone180"),
                          flow._Kept(), between=4.6)
        app._ahead, app._kept = None, (audio, kept)
        app._hear_once_more(lambda: False, mock.Mock(begins=lambda: False))
        self.assertIsNone(app._ahead)
        self.assertEqual((app._kept[1].text, app._kept[1].sure), ("Tone100 tone200 tone140.", True))

    def test_trouble_with_it_costs_only_the_second_hearing(self):
        app = self._app(Hazy())
        with mock.patch.object(flow._Kept, "heard_better", side_effect=RuntimeError("no")) as better:
            for _ in range(2):
                log = self._dictate(app, *self._parts(*self.TALK), room(0.2, seed=9))
        self.assertEqual(self.typed, [self.HAZY, self.HAZY])
        self.assertEqual(better.call_count, 1)                   # not tried again
        self.assertRegex(log, r" ahead=0\.\d+s kept=\d+\.\ds")    # and all else goes on

    def test_it_waits_until_you_talk_on(self):
        # A pause can be the last one, and then the key comes up any moment.
        app = self._app(Hazy())
        audio = talk(*self.TALK)
        kept = flow._Kept(5 * RATE, "Tone100.", (), ("tone240", "tone180"), flow._Kept(), between=4.6)
        for talks_on_after, queued, passes in ((3, None, 1), (99, 3, 0), (99, None, 1)):
            looks, app._ahead, app._kept = [], None, (audio, kept)
            app.transcriber = Hazy()
            app._work_q = queue.Queue()

            def wait(_seconds):
                looks.append(1)
                if len(looks) == queued:
                    app._work_q.put("clip")
            app._wait_for_clip = wait
            with mock.patch.object(flow.FlowApp, "_ONCE_MORE_WAITS", 0.2):
                app._hear_once_more(lambda: len(looks) < talks_on_after, mock.Mock(begins=lambda: False))
            self.assertEqual(len(looks), min(talks_on_after, queued or 10, 10))
            self.assertEqual(len(app.transcriber.seconds_heard), passes)


class PutRightTests(unittest.TestCase):
    """_put_right and _Kept.heard_better: what a later pass heard, put in place of what was kept."""

    def _right(self, was, now):
        return " ".join(flow._put_right([was.split()], [now.split()])[0])

    def test_only_the_words_that_were_heard_otherwise_change(self):
        for was, now, right in (
                ("I think stand up for Wednesday.", "Async stand up, for Wednesday,",
                 "Async stand up for Wednesday."),
                ("Writer LinkedIn posts about it.", "write a LinkedIn post about it",
                 "Write a LinkedIn post about it."),
                ("It is late, you know.", "It is late. You know?", "It is late, you know."),
                ("We met the prod product team.", "We met the product team", "We met the product team.")):
            self.assertEqual(self._right(was, now), right)

    def test_marks_and_capitals_around_new_words_go_with_them(self):
        self.assertEqual(self._right("Good ideas, he explained that a lot.", "Good ideas. Explain that a lot."),
                         "Good ideas. Explain that a lot.")
        self.assertEqual(self._right("The skills in ranking them.", "The skill is in ranking, them."),
                         "The skill is in ranking them.")

    def test_a_stretch_that_was_passed_over_stays(self):
        was = "The rate we agreed in our contract, agreed to in our contract."
        self.assertEqual(self._right(was, "The rate we agreed to in our contract."), was)
        was = "So the most uh, common complaint was the time."
        self.assertEqual(self._right(was, "So the complaint was time."), "So the complaint was time.")
        self.assertEqual(self._right(was, "The time."), was)
        self.assertEqual(self._right("One two three.", "Four."), "Four.")    # three words, but one is there

    def test_a_stretch_may_go_on_behind_a_cut(self):
        was = [["We", "all", "went", "home."], ["And", "slept", "very", "well."], ["Then", "it", "rained."]]
        for now, right in ((["We all.", "Very well.", "Then it poured"],
                            [*was[:2], ["Then", "it", "poured."]]),
                           (["We all went", "and slept", "Then it rained"],       # one here, two there
                            [["We", "all", "went."], ["And", "slept."], was[2]]),
                           (["", "", ""], was)):
            self.assertEqual(flow._put_right(was, [part.split() for part in now]), right)

    WORDS = [("We", 0.6), ("went", 1.0), ("home.", 2.0), ("And", 6.5), ("slept", 7.0), ("well.", 7.6),
             ("Then", 12.2), ("it", 12.6), ("rained", 13.0), ("a", 13.5), ("lot.", 14.0)]

    def setUp(self):
        self.none = flow._Kept(tried=RATE)
        self.first = flow._Kept(6 * RATE, "We want home.", ((["home"], ["and", "slept"]),),
                                ("and", "slept"), self.none, between=4.2)
        self.second = flow._Kept(12 * RATE, "We want home. And sled well.",
                                 (*self.first.pauses, (["well"], ["then", "it"])), ("then", "it"),
                                 self.first, between=10.0)

    def test_what_was_kept_is_put_right_up_to_a_cut_and_the_rest_stays(self):
        new = self.second.heard_better(self.WORDS, self.none, self.first)
        self.assertEqual((new.text, new.at, new.sure), ("We went home. And sled well.", 12 * RATE, False))
        self.assertEqual((new.before.text, new.before.sure), ("We went home.", True))
        self.assertEqual((new.pauses, new.behind, new.before.before), (self.second.pauses, ("then", "it"), self.none))
        new = self.second.heard_better(self.WORDS, self.none, self.second)
        self.assertEqual([(k.text, k.sure) for k in new.cuts()], [
            ("", False), ("We went home.", True), ("We went home. And slept well.", True)])
        self.assertEqual(new.pauses, self.second.pauses)

    def test_what_is_in_front_of_the_first_cut_a_pass_heard_stays(self):
        words = [("wont", 1.0), *self.WORDS[2:]]                  # the pass began in the middle
        new = self.second.heard_better(words, self.first, self.second)
        self.assertEqual(new.text, "We want home. And slept well.")
        self.assertEqual([k.sure for k in new.cuts()], [False, False, True])

    def test_the_clock_tells_the_cuts_apart(self):
        # "home, I slept well - then": other words around the cuts, a sentence that goes on.
        words = [*self.WORDS[:2], ("home,", 2.0), ("i", 6.4), ("slept", 7.0), ("well", 7.6), ("-", 9.0),
                 ("then", 12.2), *self.WORDS[7:]]
        new = self.second.heard_better(words, self.none, self.second)
        self.assertEqual(new.text, "We went home. I slept well.")

    def test_what_a_pass_did_not_hear_stays(self):
        for words in ([], self.WORDS[6:]):
            new = self.second.heard_better(words, self.none, self.second)
            self.assertEqual((new.text, new.pauses), (self.second.text, self.second.pauses))
            self.assertTrue(new.sure and new.before.sure)         # but it isn't tried again


if __name__ == "__main__":
    unittest.main()

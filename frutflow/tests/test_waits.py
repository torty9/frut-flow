"""What made some dictations wait 0.3 to 4 s after the key came up: work that was done twice, and
models that had to come back from the SSD.

No model, microphone or file is touched.
"""

from __future__ import annotations

import math
import queue
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import flow  # noqa: E402
from test_work_in_pauses import _quiet  # noqa: E402

try:
    import mlx.core as mx
except Exception:  # noqa: BLE001  Windows, or an Intel Mac
    mx = None


class SeveralRepairsTests(unittest.TestCase):
    """Repairs that can be told in advance are confirmed in one pass over the text. Whatever
    is told in advance, every word comes out again, once, in its place."""

    SLIPS = {" their": " there", " dont": " don't", " your": " you're",
             " its": " it's", " to": " too", " monday": " Monday", " want": " wants"}
    PLAIN = " we saw the small garden behind that house where people talked".split(" ")[1:]

    def _engine(self):
        test = self

        class Tokens:
            eos_token_ids, eos_token_id, pieces = {0}, 0, [""]

            def encode(self, text, add_special_tokens=False):
                found = flow.re.findall(r" ?[A-Za-z']+|[^\w\s]", text)
                self.pieces += [p for p in dict.fromkeys(found) if p not in self.pieces]
                return [self.pieces.index(p) for p in found]

            def decode(self, tokens):
                return "".join(self.pieces[t] for t in tokens)

        def wants(read):                     # the text so far, repaired -> its own next token
            at, wrote = 0, False
            for t in read:
                wrote = at in self.wishes and not wrote and t == self.wishes[at][0]
                at += (self.wishes[at][1] if wrote else 1)
            if at in self.wishes and not (wrote and not self.wishes[at][1]):
                return self.wishes[at][0]
            return self.source[at] if at < len(self.source) else 0

        def next_tokens(tokens, n):
            test.passes += 1
            rep._cache += tokens
            test.assertEqual(rep._cache[:1], [-1])                # the prompt is still there
            return [wants(rep._cache[1:k + 1]) for k in range(len(rep._cache) - n, len(rep._cache))]
        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.tokenizer, rep._next_tokens, rep.answers = Tokens(), next_tokens, {}
        rep._cache_mod = types.SimpleNamespace(
            trim_prompt_cache=lambda c, n: c.__delitem__(slice(len(c) - n, None)))
        return rep

    def _ask(self, rep, text, marks=()):
        """The model's own version of `text`: every slip put right, a comma behind each word
        whose number is in `marks`."""
        self.source = rep.tokenizer.encode(text)
        self.wishes, right = {}, []
        for i, t in enumerate(self.source):
            piece = rep.tokenizer.pieces[t]
            fixed = self.SLIPS.get(piece, piece)
            if i in marks and i:
                self.wishes[i] = (rep.tokenizer.encode(",")[0], 0)
                right += [",", piece]
                continue
            if fixed != piece:
                self.wishes[i] = (rep.tokenizer.encode(fixed)[0], 1)
            right.append(fixed)
        rep._cache, self.passes = [], 0
        return rep._proofread([-1], text), "".join(right)

    def test_a_mark_told_in_advance_does_not_take_the_place_of_the_word_behind_it(self):
        rep = self._engine()
        for text in ("We saw the garden behind the house",
                     "We saw the garden behind the house where people talked"):
            got, right = self._ask(rep, text, marks={2, 5})
            self.assertEqual((got, right.count(",")), (right, 2))
            self.assertLessEqual(self.passes, 2)

    def test_what_was_repaired_before_costs_one_pass_when_more_is_said(self):
        rep = self._engine()
        self._ask(rep, "We saw their garden behind your house where people")
        self.assertEqual(self.passes, 2)         # the second repair is told by the first pass
        got, right = self._ask(rep, "We saw their garden behind your house where people talked")
        self.assertEqual((got, self.passes), (right, 1))
        self.assertIn("there garden behind you're house", got)

    def test_every_word_comes_out_again(self):
        import random
        repaired = 0
        for seed in range(400):
            rng, rep = random.Random(seed), self._engine()
            words = [rng.choice(list(self.SLIPS) if rng.random() < 0.3 else self.PLAIN)
                     for _ in range(rng.randint(3, 50))]
            words = [w if w[0] == " " else " " + w for w in words]
            marks = {i for i in range(1, len(words)) if rng.random() < 0.15}
            for end in sorted({len(words), *(rng.randint(2, len(words)) for _ in range(3))}):
                said = "".join(words[:end]).strip()
                got, right = self._ask(rep, said, marks)
                # (The rules leave some slips alone: three in a sentence are another wording.)
                out, slips = got.replace(",", "").split(), 0
                with self.subTest(seed=seed, words=end, said=said, got=got):
                    self.assertEqual(len(out), end)
                    for word, mine, fixed in zip(out, said.split(), right.replace(",", "").split()):
                        self.assertIn(word, (mine, fixed))
                        slips += word != mine
                    repaired += slips
                    self.assertLessEqual(got.count(","), right.count(","))
        self.assertGreater(repaired, 1000)


@unittest.skipIf(mx is None, "needs mlx")
class BringBackTests(unittest.TestCase):
    """After a break the models' memory comes back from the SSD before anything needs it."""

    @staticmethod
    def _model(**arrays):
        return types.SimpleNamespace(model=types.SimpleNamespace(parameters=lambda: arrays))

    def _bring_back(self, models, away):
        """(what it says, [(numbers read, bytes from one to the next)]) with `away` MB on the SSD."""
        read = []

        def tell(_task, _what, info, _size):
            info[15] = away << 20
            return 0
        system = types.SimpleNamespace(mach_task_self=lambda: 1, task_info=tell)
        with mock.patch("ctypes.CDLL", return_value=system), \
                mock.patch.object(np, "max", lambda x: read.append((x.size, x.strides[0]))):
            return flow._bring_back(models), read

    def test_every_4_kb_of_both_models_and_of_the_prompt_that_was_read(self):
        a, b = mx.ones((5000, 4096), dtype=mx.uint8), mx.ones((40, 100), dtype=mx.float32)
        c, keys = mx.ones((8, 8), dtype=mx.bfloat16), mx.ones((1, 2, 300, 4096), dtype=mx.float16)
        mx.eval(a, b, c, keys)                         # (numpy knows no bfloat16: left out)
        one, two = self._model(a=a, c=c), self._model(b=b)
        two._cache = [types.SimpleNamespace(keys=keys, values=None)]
        said, read = self._bring_back([one, two], away=1300)
        self.assertEqual(said, 1300)
        # (Of the small one more, so that numpy lets go of Python: 500 numbers at least.)
        self.assertEqual(sorted(read), sorted([(2000, 4096), (2000, 4096), (1000, 4096),
                                               (4000 // 6 + 1, 24), (1200, 4096)]))

    def test_with_everything_there_nothing_is_done(self):
        self.assertEqual(self._bring_back([self._model(a=mx.ones((9, 9)))], away=3), (0, []))

    def test_it_stops_after_five_seconds(self):
        a = mx.ones((10000, 4096), dtype=mx.uint8)                # 40 MB: five parts
        mx.eval(a)
        clock = iter([0.0, 0.5, 4.9, 5.1, 9.9, 9.9])
        with mock.patch.object(flow, "time", types.SimpleNamespace(monotonic=lambda: next(clock))):
            said, read = self._bring_back([self._model(a=a)], away=1300)
        self.assertEqual((said, len(read)), (1300, 2))

    @unittest.skipUnless(sys.platform == "darwin", "the Mac's own answer")
    def test_the_real_system_can_be_asked(self):
        with mock.patch.object(flow.np, "array", side_effect=AssertionError):
            self.assertIn(flow._bring_back([self._model(a=mx.ones((9, 9)))]), range(0, 10 ** 6))

    def test_it_never_costs_a_dictation(self):
        self.assertEqual(self._bring_back([object()], away=1300), (0, []))

    def _wake(self, waiting, wake=False, idle=60.0):
        """What happens at the key press after a minute's break, or after a night."""
        app, done = flow.FlowApp.__new__(flow.FlowApp), []
        model = lambda name: types.SimpleNamespace(  # noqa: E731
            page_in=lambda: done.append(name), warm_up=lambda: done.append(name) or 0.0)
        app.transcriber, tidying = model("speech"), model("tidying")
        app.cfg, app._work_q = {"cleanup": "local"}, queue.Queue()
        app.recorder = types.SimpleNamespace(
            blocks_so_far=lambda: done.append("sound?") or self.blocks.append(0) or self.blocks)
        self.blocks = []
        app._transcribe_lock = flow._GpuLock()
        app._transcribe_lock.released_at = time.monotonic() - idle
        app._wake_warm_event = threading.Event()
        app._wake_warm_event.set()
        if waiting:
            app._work_q.put("a clip")
        with mock.patch.object(flow, "_LOCAL_REPAIRER", tidying), _quiet(), mock.patch.object(
                flow, "_bring_back", lambda models: done.append(len(models))):
            app._warm_models_after_wake() if wake else app._warm_idle_models()
        return done

    def test_both_models_at_once_and_before_their_first_pass(self):
        # (But the sound comes first: the microphone's own memory was put away as well.)
        self.assertEqual(self._wake(waiting=False), ["sound?"] * 3 + [2, "speech", "tidying"])
        self.assertEqual(self._wake(waiting=False, wake=True), [2, "speech", "tidying"])

    def test_a_recording_without_a_sound_yet_is_waited_for(self):
        # It is an empty list. (None would be: no recording.)
        app, order, sound = flow.FlowApp.__new__(flow.FlowApp), [], []

        def blocks():
            order.append(len(sound))
            if len(order) > 2:
                sound.append(0)
            return sound
        app.cfg, app._work_q, app._transcribe_lock = {"cleanup": "none"}, queue.Queue(), flow._GpuLock()
        app._transcribe_lock.released_at = time.monotonic() - 60.0
        app.transcriber = types.SimpleNamespace(page_in=lambda: None)
        app.recorder = types.SimpleNamespace(blocks_so_far=blocks)
        with mock.patch.object(flow, "_LOCAL_REPAIRER", None), _quiet(), mock.patch.object(
                flow, "_bring_back", lambda _models: order.append(f"memory at {len(sound)}")):
            app._warm_idle_models()
        self.assertEqual(order[-1], "memory at 3")

    def test_also_if_you_have_finished_already(self):
        # "Yes." is over before the first model is back, and needs both.
        self.assertEqual(self._wake(waiting=True)[-1:], [2])

    def test_not_while_you_dictate_one_thing_after_the_other(self):
        self.assertEqual(self._wake(waiting=False, idle=5.0), [])


@unittest.skipIf(mx is None, "needs mlx")
class SideBySideTests(unittest.TestCase):
    """Several sentences in one row are read as if each stood alone."""

    def setUp(self):
        try:
            from mlx_lm.models.qwen2 import Model, ModelArgs
        except Exception:
            self.skipTest("needs mlx-lm")
        mx.random.seed(3)
        self.model = Model(ModelArgs(model_type="qwen2", hidden_size=32, num_hidden_layers=2,
                                     intermediate_size=64, num_attention_heads=4, rms_norm_eps=1e-6,
                                     vocab_size=50, num_key_value_heads=2))
        self.rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        self.rep.model = self.model

    def test_none_sees_the_others(self):
        # The third goes on behind three tokens of the first, the fourth behind one of the second.
        rows = [([1, 2, 3, 4, 5], None, 0), ([7, 9, 3], None, 0), ([8, 8], 0, 3), ([4, 6, 2], 1, 1), ([], 0, 2)]
        together = self.rep._read_branches(rows)
        self.assertEqual(together.shape, (13, 32))
        at = 0
        for tokens, n, k in rows:
            alone = [*(rows[n][0][:k] if n is not None else []), *tokens]
            alone = self.model.model(mx.array([alone]))[0][k:]
            if tokens:
                self.assertLess(mx.abs(together[at:at + len(tokens)] - alone).max().item(), 5e-3)
            at += len(tokens)

    def test_another_kind_of_model_reads_them_one_by_one(self):
        rows = [([1, 2, 3, 4, 5], None, 0), ([8, 8], 0, 3), ([], 0, 2), ([7], None, 0)]
        want = self.rep._read_branches(rows)
        self.rep.model = types.SimpleNamespace(model=lambda x: self.model.model(x))
        self.assertLess(mx.abs(self.rep._read_branches(rows) - want).max().item(), 5e-3)


class _Letters:
    """A tokenizer: every word is a token."""

    def __init__(self):
        self.words = {}

    def encode(self, text, add_special_tokens=False):
        return [self.words.setdefault(w, len(self.words)) for w in text.replace("\n", "\n ").split(" ")]


class _WithAJudge(unittest.TestCase):
    """One that takes as long for so many tokens as the real one, on a clock of its own."""

    def setUp(self):
        self.rep = rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.tokenizer, rep.answers, self.passes, self.now = _Letters(), {}, [], 0.0

        def gains(part, read):
            size = sum(read.values()) + sum(len(p[5]) - 1 for p in part)
            self.passes.append((size, [p[1][2] for p in part]))
            self.now += rep._judge_ms(size) / rep._judge_pace * self.slow / 1000
            return [9.0 if p[1][2] in self.likes else -5.0 for p in part]
        rep._gains, self.likes, self.slow = gains, (), 1.0
        clock = types.SimpleNamespace(perf_counter=lambda: self.now, monotonic=time.monotonic)
        patch = mock.patch.object(flow, "time", clock)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("wanted", "seconds", "noted", "words_first"):
            self.addCleanup(setattr, flow._AHEAD, name, None)


class JudgeTests(_WithAJudge):
    """What it is asked, how much at once, and that nobody has to wait for it."""

    @staticmethod
    def _ask(n, words=30, options=1):
        """A sentence of so many words, and so many other words for its last but one."""
        text = " ".join(f"w{n}-{i}" for i in range(words)) + "."
        at = text.rindex(f" w{n}-{words - 2}") + 1
        return text, [(at, at + len(f"w{n}-{words - 2}"), f"other{n}-{k}") for k in range(options)]

    def test_what_is_said_farther_behind_does_not_count(self):
        # You talk on: the answer about a word is still good if 14 more had followed it.
        text = " ".join(f"w{i}" for i in range(20)) + "."
        for more, passes in (("", 1), (" And so on.", 1)):
            self.rep.weigh([(text + more, [(3, 5, "other")])])
            self.assertEqual(len(self.passes), passes)
        self.rep.weigh([(text, [(text.index("w15"), text.index("w15") + 3, "other")])])
        self.rep.weigh([(text + " And so on.", [(text.index("w15"), text.index("w15") + 3, "other")])])
        self.assertEqual(len(self.passes), 3)

    def test_each_word_is_asked_about_once(self):
        text, options = self._ask(1, options=3)
        self.assertEqual(self.rep.weigh([(text, options[:2])]), [[-5.0, -5.0]])
        self.rep.weigh([(text, options), (text, options[1:])])
        self.assertEqual([asked for _n, asked in self.passes], [["other1-0", "other1-1"], ["other1-2"]])
        self.rep.answers = None                        # no dictation: nothing is remembered
        self.rep.weigh([(text, options)])
        self.assertEqual(len(self.passes), 3)

    def test_the_beginning_of_a_sentence_is_read_once(self):
        self.rep.weigh([self._ask(1, words=60, options=10)])
        self.assertLess(self.passes[0][0], 60 + 10 * 3)          # not eleven times 60

    def test_ahead_of_the_key_a_little_at_a_time(self):
        flow._AHEAD.wanted = lambda: len(self.passes) < 3
        with self.assertRaises(flow._TalkedOn):
            self.rep.weigh([self._ask(n) for n in range(40)])
        self.assertEqual(len(self.passes), 3)
        self.assertTrue(all(n <= self.rep._JUDGE_AHEAD for n, _asked in self.passes), self.passes)
        flow._AHEAD.wanted = lambda: True                       # and what is answered is known
        self.rep.weigh([self._ask(n) for n in range(40)])
        self.assertEqual(sorted(w for _n, asked in self.passes for w in asked),
                         sorted(f"other{n}-0" for n in range(40)))

    def test_one_that_is_too_long_is_asked_all_the_same(self):
        flow._AHEAD.wanted = lambda: True
        self.rep.weigh([self._ask(1, words=300)])
        self.assertEqual(len(self.passes), 1)

    def test_with_the_key_up_only_what_there_is_time_for(self):
        flow._AHEAD.seconds = 0.040
        got = self.rep.weigh([self._ask(n) for n in range(9)])
        self.assertEqual(len(self.passes), 1)
        self.assertLessEqual(self.now, 0.040)
        asked = len(self.passes[0][1])
        self.assertGreater(asked, 1)
        self.assertEqual(got, [[-5.0]] * asked + [[-math.inf]] * (9 - asked))      # the first ones
        self.rep.weigh([self._ask(20)])                        # the time is up
        self.assertEqual(len(self.passes), 1)

    def test_a_slower_mac_asks_less(self):
        self.slow = 3.0
        for n in range(9):                                     # while you talk
            self.rep.weigh([self._ask(n)])
        flow._AHEAD.seconds, before = 0.035, len(self.passes)
        self.assertEqual(self.rep.weigh([self._ask(20)]), [[-math.inf]])
        self.assertEqual(len(self.passes), before)

    def test_one_slow_pass_is_soon_forgotten(self):
        self.slow = 100.0                                      # it had to come back from the SSD
        self.rep.weigh([self._ask(0)])
        self.slow = 1.0
        for n in range(1, 5):
            self.rep.weigh([self._ask(n)])
        flow._AHEAD.seconds = 0.035
        self.assertEqual(self.rep.weigh([self._ask(20)]), [[-5.0]])


class InOneGoTests(_WithAJudge):
    """clean() with a judge: the steps that ask it only note what they would ask."""

    SAID = "We told the hole team about it on Monday. Then the meat went very well. Fine."
    WANT = "We told the whole team about it on Monday. Then the meet went very well. Fine."
    MARKS = "I went to the store. Because we needed milk. He sent it to Laura. Who takes care of it. Fine."

    def _clean(self, text=None, rep=None, **how):
        rep = rep or self.rep

        def tidy(messages, **_kw):
            if getattr(flow._AHEAD, "words_first", None):      # as the real one
                raise flow._TalkedOn
            self.tidying.append(messages[-1]["content"])
            return messages[-1]["content"]
        rep.generate_chat, self.tidying = tidy, []
        with mock.patch.object(flow, "_LOCAL_REPAIRER", rep), \
                mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep):
            return str(flow.clean(text or self.SAID, {**flow.DEFAULT_CONFIG, "cleanup": "local", "learn_vocab": False,
                                                      **how.pop("cfg", {})}, **how))

    def test_one_pass_instead_of_one_after_the_other(self):
        self.likes = ("whole", "meet", " because", " who")
        both, want = (s + " I went to the store" + more for s, more in (
            (self.SAID, ". Because we needed milk."), (self.WANT, " because we needed milk.")))
        self.assertEqual(self._clean(both), want)              # nobody waits: as it comes
        self.assertGreater(len(self.passes), 1)
        del self.passes[:]
        self.rep.answers = {}
        self.assertEqual(self._clean(both, waiting=True), want)       # (the comma came along)
        self.assertEqual(len(self.passes), 1)

    def test_a_comma_is_not_worth_a_pass_with_the_key_up(self):
        self.likes = (" because", " who")
        self.assertEqual(self._clean(self.MARKS, waiting=True), self.MARKS)
        self.assertEqual(self.passes, [])

    def test_the_model_waits_until_the_words_are_settled(self):
        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.tokenizer = types.SimpleNamespace(apply_chat_template=mock.Mock(side_effect=RuntimeError("asked")))
        ask = lambda: rep.generate_chat([{"role": "user", "content": "a"}], max_tokens=9, temp=0.0, draft="a")  # noqa: E731
        rep.answers = {(("user", "a"), 9, 0.0, "a", None): "A."}
        flow._AHEAD.words_first = True
        self.assertEqual(ask(), "A.")                          # what is known is known
        rep.answers = {}
        self.assertRaises(flow._TalkedOn, ask)
        flow._AHEAD.words_first = False
        self.assertRaises(RuntimeError, ask)

    def test_without_time_it_stays_as_it_was_said(self):
        self.likes = ("whole", "meet")
        with mock.patch.object(flow, "_JUDGE_SECONDS", 0.0):
            self.assertEqual(self._clean(waiting=True), self.SAID)
        self.assertEqual(self.passes, [])

    def test_also_if_nothing_was_worked_on_ahead(self):
        self.likes, self.rep.answers = ("whole", "meet"), None
        self.assertEqual(self._clean(waiting=True), self.WANT)
        self.assertEqual((len(self.passes), self.rep.answers), (1, None))

    def test_another_word_comes_in_before_the_model_tidies(self):
        # "If you have a store idea": the ear wasn't sure, so the sentence decides. The model gets
        # the text that comes out, not one after the other.
        heard = flow.Transcript("If you have a store idea, tell me about it.")
        heard.look = lambda: ((4, "store", "story", -0.5),)
        for likes, text in ((("story",), "If you have a story idea, tell me about it."), ((), str(heard))):
            self.likes, self.rep.answers = likes, {}
            del self.passes[:]
            self.assertEqual(self._clean(heard, waiting=True), text)
            self.assertEqual(set(self.tidying), {text})
            self.assertEqual(len(self.passes), 1)
        with mock.patch.object(flow, "_JUDGE_SECONDS", 0.0):   # no time for it: then as it was heard
            self.rep.answers, self.likes = {}, ("story",)
            self.assertEqual(self._clean(heard, waiting=True), str(heard))

    def test_what_was_answered_in_the_pause_is_there(self):
        self.likes = ("whole", "meet")
        flow._AHEAD.wanted = lambda: True
        self._clean()
        flow._AHEAD.wanted, before = None, len(self.passes)
        self.assertEqual(self._clean(waiting=True), self.WANT)
        self.assertEqual(len(self.passes), before)

    def test_if_you_talk_on_the_finished_sentences_are_asked_about(self):
        def answers(messages, **_kw):
            raise flow._TalkedOn
        rep = self.rep
        rep.generate_chat = answers
        text = "He sent it to the hole team on Monday and went home. We can meet at the hole"
        flow._AHEAD.wanted, flow._AHEAD.settled = lambda: True, False
        for at_the_end in (False, True):
            del self.passes[:]
            with mock.patch.object(flow, "_LOCAL_REPAIRER", rep), self.assertRaises(flow._TalkedOn), \
                    mock.patch.object(flow, "_clean", side_effect=lambda *_a, **_k: (rep.weigh([
                        (text[52:] if at_the_end else text[:51], [(18, 22, "whole")])]), answers([]))):
                flow.clean(text, {"cleanup": "local"})
            self.assertEqual(len(self.passes), 0 if at_the_end else 1)
            self.assertFalse(flow._AHEAD.settled)              # as it was: _hear_once_more goes by it

    def test_a_writing_style_is_written_once(self):
        with mock.patch.object(flow, "_clean", return_value=flow.CleanResult("x")) as once:
            self._clean(waiting=True, cfg={"style": "message"})
        self.assertEqual(once.call_count, 1)

    def test_a_judge_that_fails_costs_nothing(self):
        self.rep._gains = mock.Mock(side_effect=RuntimeError("no GPU"))
        self.assertEqual(self._clean(waiting=True), self.SAID)

    def test_what_nobody_was_asked_about(self):
        for said, wrote, typed in (
                # A new sentence gets its capital, another ending of the model's own goes back, ...
                ("On a Friday night we need a reply.", "On a Friday night. we need a reply.",
                 "On a Friday night. We need a reply."),
                ("The surface on the pads is good.", "The surface on the pads are good.",
                 "The surface on the pads is good."),
                # ... and a word that sounds the same is what the model is good at.
                ("I think there car is red.", "I think their car is red.", "I think their car is red.")):
            got = flow._second_look(said, wrote, lambda sentences: [
                [-math.inf] * len(places) for _t, places in sentences])
            self.assertEqual(got, typed)


if __name__ == "__main__":
    unittest.main()

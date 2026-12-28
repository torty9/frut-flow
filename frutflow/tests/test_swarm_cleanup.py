"""Tests for the 2026-12-27 cleanup speed patches. Each class is skipped when its patch is not in flow.py."""
from __future__ import annotations

import inspect
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import flow  # noqa: E402
from test_backend_audit import (DraftedCleanupTests, IdleWarmupTests, _mx, _quiet,  # noqa: E402
                                _start_workers, _wait)
from test_lifecycle import RepairPromptCacheTests  # noqa: E402

DRAFTED, WARMUP, PROMPT_CACHE = DraftedCleanupTests, IdleWarmupTests, RepairPromptCacheTests
del DraftedCleanupTests, IdleWarmupTests, RepairPromptCacheTests      # not to run them twice


@unittest.skipUnless(hasattr(flow._LocalRepairer, "prime"), "priming is not in this flow.py")
class PrimeTests(PROMPT_CACHE):
    """prime() reads the prompt ahead: the dictation then brings only its own words."""

    def _repairer(self):
        rep = super()._repairer()
        rep.read = []

        def model(tokens, cache=None):
            rep.read.append(len(tokens[0]))
            cache[0].offset += len(tokens[0])
        rep.model = model
        fake_mx = sys.modules["mlx.core"]
        fake_mx.array = lambda x: _Rows(x)
        return rep

    def test_the_next_dictation_feeds_only_its_own_turn(self):
        rep = self._repairer()
        rep.generate_chat(self._messages("sys A", "one"), max_tokens=8, temp=0.0)
        new = self._messages("sys B", "two")
        prefix = rep.tokenizer.apply_chat_template(new[:-1], tokenize=True)
        self.assertEqual(rep.prime(new[:-1]), len(prefix))
        self.assertEqual((rep._cache_tokens, len(rep._cache[0])), (prefix, len(prefix)))
        rep.generate_chat(new, max_tokens=8, temp=0.0)
        full = rep.tokenizer.apply_chat_template(new, add_generation_prompt=True, tokenize=True)
        self.assertEqual(rep.calls[-1], (full[len(prefix):], True))

    def test_nothing_is_read_twice(self):
        rep = self._repairer()
        m = self._messages("sys A", "one")
        rep.generate_chat(m, max_tokens=8, temp=0.0)
        self.assertEqual((rep.prime(m[:-1]), rep.read), (0, []))
        longer = m[:-1] + [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}]
        rep.prime(longer)
        self.assertEqual(rep.prime(m[:-1]), 0)               # the shorter prompt is inside it
        self.assertEqual(len(rep._cache_tokens), len(rep._cache[0]))

    def test_a_failed_pass_drops_the_cache(self):
        rep = self._repairer()
        m = self._messages("sys A", "one")

        def broken(tokens, cache=None):
            cache[0].offset += 3
            raise RuntimeError("Metal")
        rep.model = broken
        with self.assertRaises(RuntimeError):
            rep.prime(m[:-1])
        self.assertEqual((rep._cache, rep._cache_tokens), (None, []))
        self.assertEqual(rep.generate_chat(m, max_tokens=8, temp=0.0), "fixed")

    def test_without_the_cache_module_it_does_nothing(self):
        rep = self._repairer()
        rep._cache_mod = None
        self.assertEqual(rep.prime(self._messages("sys A", "one")[:-1]), 0)


class _Rows(list):
    def __getitem__(self, i):
        return [list(self)] if i is None else super().__getitem__(i)


@unittest.skipUnless(hasattr(flow._LocalRepairer, "prime"), "priming is not in this flow.py")
class PrimeAtKeyDownTests(WARMUP):
    """At every key-down the worker reads the prompt for the app in front."""

    class Primer(WARMUP.Model):
        def __init__(self, *a, new=0):
            super().__init__(*a)
            self.prompts, self.new = [], new

        def prime(self, prompt, cache_key="repair"):
            self.prompts.append((cache_key, prompt))
            return self.new

    def _app(self, *, new=5, **kw):
        app = super()._app(**kw)
        flow._LOCAL_REPAIRER = self.rep = self.Primer("cleanup", self.log, new=new)
        for name, value in (("_focused_app_info", ("Notes", "com.apple.Notes", 7)),
                            ("distinctive_terms", ["Vercel"]), ("load_correction_examples", {})):
            p = mock.patch.object(flow, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        return app

    def test_it_is_the_prompt_the_dictation_will_use(self):
        app = self._app(idle=5)
        self.assertEqual(self._dictate(app), ["clip"])                 # no page_in after 5 s
        key, prompt = self.rep.prompts[0]
        self.assertEqual(key, "repair")

        class Engine:
            def generate_chat(_s, messages, **_k):
                self.asked = messages
                return messages[-1]["content"]
        with mock.patch.object(flow, "_get_local_repairer", return_value=Engine()):
            flow.local_repair("we went home", app.cfg, {"app": "Notes"})
        self.assertEqual(self.asked[:-1], prompt)

    def test_a_writing_style_gets_its_own_prompt(self):
        app = self._app(idle=5)
        app.cfg["style"] = "email"
        with _quiet():
            app._warm_idle_models()
        key, prompt = self.rep.prompts[0]
        self.assertEqual(key, "style:email")
        self.assertEqual(prompt, flow._style_messages("email", "any text")[:-1])

    def test_not_for_an_app_whose_cleanup_is_off(self):
        app = self._app(idle=5)
        app.cfg["app_profiles"] = [{"app": "Notes", "cleanup": "basic"}]
        with _quiet():
            app._warm_idle_models()
        self.assertEqual(self.rep.prompts, [])

    def test_a_waiting_clip_goes_first(self):
        app = self._app(idle=5)
        app._work_q.put("a clip")
        app._request_idle_warmup()
        self.assertEqual(app._work_q.qsize(), 1)
        with _quiet():
            app._warm_idle_models()
        self.assertEqual(self.rep.prompts, [])

    def test_a_pause_goes_on_when_there_was_nothing_to_read(self):
        for new, longest in ((0, 5.0), (7, 1.0)):
            app = self._app(idle=8, new=new)
            with _quiet():
                app._warm_idle_models()
            idle = app._gpu_idle_seconds()
            self.assertTrue(idle > longest if new == 0 else idle < longest, idle)


@unittest.skipUnless(hasattr(flow._LocalRepairer, "_next_tokens"), "the one-pass draft is not in this flow.py")
@unittest.skipIf(_mx is None, "needs mlx")
class OnePassTests(DRAFTED):
    """The dictation is read and drafted in the same pass."""

    def test_an_unchanged_short_text_takes_one_pass(self):
        for n in (1, 5, 40, 90):
            text = list(range(2, 2 + n)) if n < 60 else ([7, 9, 11] * n)[:n]
            got, passes = self._write(text, text)
            self.assertEqual((got, passes), (text, 1))

    def test_passes_fill_whole_blocks(self):
        for block in (32, 64):
            self._check_blocks(block)

    def _check_blocks(self, block):
        rep = self._repairer(list(range(2, 50)) * 6)
        rep._GPU_BLOCK = block
        widths = []
        real = rep._next_tokens
        rep._next_tokens = lambda tokens, n: (widths.append(len(tokens)), real(tokens, n))[1]
        rep._generate_from_draft(self.PROMPT, " ".join(map(str, list(range(2, 50)) * 6)), 1000)
        self.assertTrue(len(widths) > 1 and all(w % block == 0 for w in widths[:-1]), widths)

    def test_only_the_wanted_places_are_scored(self):
        scored = []

        class Body:
            embed_tokens = types.SimpleNamespace(
                as_linear=lambda h: (scored.append(h.shape[1]), h)[1])

            def __call__(self, x, cache):
                return _mx.zeros((1, x.shape[1], 8)) + _mx.arange(8)
        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)

        class LM(dict):
            model = Body()
        rep.model, rep._cache = LM(), []
        self.assertEqual((rep._next_tokens([1] * 40, 3), scored), ([7, 7, 7], [3]))


@unittest.skipUnless(hasattr(flow._LocalRepairer, "_draft"), "the look-ahead draft is not in this flow.py")
@unittest.skipIf(_mx is None, "needs mlx")
class LookAheadTests(DRAFTED):
    """The changes the model showed further on go into the next draft; the text stays the model's."""

    def _repairer(self, answer):
        rep = super()._repairer(answer)
        rep.tokenizer.decode = lambda ids: "," if ids[0] >= 44 else str(ids[0])     # 44-49 are marks
        return rep

    def test_a_put_in_mark_costs_one_more_pass(self):
        text = [2 + i % 40 for i in range(60)]
        for at in (5, 30, 58):
            got, passes = self._write(text[:at] + [45] + text[at:], text)
            self.assertEqual(got, text[:at] + [45] + text[at:])
            self.assertLessEqual(passes, 3)

    def test_the_draft_follows_what_was_wanted(self):
        rep = self._repairer([])
        src = [2, 3, 4, 5, 6, 7]
        self.assertEqual(rep._draft(src, 0, 9, {}), (src, [1, 2, 3, 4, 5, 6]))
        self.assertEqual(rep._draft(src, 1, 9, {2: 20}), ([3, 20, 5, 6, 7], [2, 3, 4, 5, 6]))     # another word
        self.assertEqual(rep._draft(src, 1, 9, {2: 5}), ([3, 5, 6, 7], [2, 4, 5, 6]))             # one left out
        self.assertEqual(rep._draft(src, 1, 9, {2: 45}), ([3, 45, 4, 5, 6, 7], [2, 2, 3, 4, 5, 6]))  # a mark put in
        self.assertEqual(rep._draft(src, 1, 2, {2: 45}), ([3, 45], [2, 2]))


@unittest.skipUnless(hasattr(flow._LocalRepairer, "_times"), "the loop stop is not in this flow.py")
@unittest.skipIf(_mx is None, "needs mlx")
class LoopTests(DRAFTED):
    """A model that writes the same lines over and over is stopped; your own words are typed."""

    def test_a_loop_ends_early_with_the_words_you_said(self):
        lines = list(range(2, 27))
        rep = self._repairer([40, 41] + lines * 30)
        with _quiet():
            got = rep._generate_from_draft(self.PROMPT, " ".join(map(str, [40, 41] + lines + [44, 45])), 1000)
        self.assertEqual(got, " ".join(map(str, [40, 41] + lines + [44, 45])))
        self.assertLess(type(rep.model).passes, 110)

    def test_what_you_repeat_yourself_is_not_a_loop(self):
        text = list(range(2, 16)) * 9
        self.assertEqual(self._write(text, text)[0], text)


@unittest.skipUnless(hasattr(flow, "_in_pieces"), "repair in pieces is not in this flow.py")
class PiecesTests(unittest.TestCase):
    S = "This is sentence number {} and it has exactly eleven words."      # 11 words

    def _text(self, n):
        return " ".join(self.S.format(i) for i in range(n))

    def test_the_pieces_are_the_text(self):
        for n in range(1, 30):
            text = self._text(n)
            pieces = flow._in_pieces(text)
            self.assertEqual(" ".join(pieces), text)
            self.assertEqual(len(pieces) > 1, 11 * n > flow._WHOLE_WORDS)
            self.assertTrue(all(len(p.split()) >= flow._PIECE_WORDS for p in pieces[:-1]))
            self.assertTrue(all(len(p.split()) < 40 for p in pieces) or len(pieces) == 1)

    def test_short_or_laid_out_or_unusual_texts_stay_whole(self):
        for text in ("One. Two. Three.", self._text(3), self._text(9).replace(". ", ".\n", 1),
                     self._text(4) + "  Two spaces. " + self._text(4), "word " * 120 + "end"):
            self.assertEqual(flow._in_pieces(text), [text])

    def test_a_short_last_sentence_stays_with_the_one_before(self):
        self.assertTrue(flow._in_pieces(self._text(6) + " That is all.")[-1].endswith("words. That is all."))

    def test_abbreviations_do_not_cut(self):
        text = ("Please tell Dr. Hall that we moved it. " * 12).strip()
        self.assertTrue(all(p.startswith("Please") and p.endswith("it.") for p in flow._in_pieces(text)))

    def test_one_bad_piece_costs_only_its_own_repairs(self):
        asked = []

        class Engine:
            def generate_chat(self, messages, **_k):
                asked.append(messages[-1]["content"])
                return ("Sure, here is a summary." if "the first" in asked[-1]
                        else asked[-1].replace("over their", "over there"))
        text = " ".join(f"Please put the {w} box over their by the door for me."
                        for w in "first big red old new blue tall last".split())
        first = flow._in_pieces(text)[0]
        with mock.patch.object(flow, "_get_local_repairer", return_value=Engine()), \
                mock.patch.object(flow, "distinctive_terms", return_value=[]), \
                mock.patch.object(flow, "load_correction_examples", return_value={}):
            out = flow.local_repair(text, {**flow.DEFAULT_CONFIG, "local_repair_strength": "full"}, {})
        self.assertGreater(len(asked), 1)
        self.assertEqual(out, first + text[len(first):].replace("over their", "over there"))

    def test_a_text_in_pieces_gets_the_same_edits_as_a_short_one(self):
        class Engine:
            def generate_chat(self, messages, **_k):
                return messages[-1]["content"].replace("somebody", "someone").replace("their", "there")
        said = "Please ask somebody to put the box over their by the door."
        for text in (said, " ".join([said] * 6)):
            with mock.patch.object(flow, "_get_local_repairer", return_value=Engine()), \
                    mock.patch.object(flow, "distinctive_terms", return_value=[]), \
                    mock.patch.object(flow, "load_correction_examples", return_value={}):
                out = flow.local_repair(text, {**flow.DEFAULT_CONFIG, "local_repair_strength": "full"}, {})
            self.assertEqual(out, text.replace("their", "there"))


if __name__ == "__main__":
    unittest.main()

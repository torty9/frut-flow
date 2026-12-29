"""With the key up the judge and the tidying model work in one pass: what the tidying would read
first comes along when the judge is asked, and is there if no other word came in. And two smaller
things that made the tidying wait.

No model, microphone or file is touched; the model here is a tiny one that knows nothing.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import flow  # noqa: E402
from test_waits import _WithAJudge  # noqa: E402

try:
    import mlx.core as mx
except Exception:  # noqa: BLE001  Windows, or an Intel Mac
    mx = None


class _Words:
    """A tokenizer: a word with the blank in front of it, or a mark, is a token."""
    eos_token_id, eos_token_ids = 1, {1}

    def __init__(self):
        self.pieces = ["", "", "<user>", "<answer>"]

    def encode(self, text, add_special_tokens=False):
        found = re.findall(r"<\w+>| ?[\w'’]+|\s|[^\w\s]", text)
        self.pieces += [p for p in dict.fromkeys(found) if p not in self.pieces]
        return [self.pieces.index(p) for p in found]

    def decode(self, tokens):
        return "".join(self.pieces[t] if t < len(self.pieces) else " what" for t in tokens)

    def apply_chat_template(self, messages, add_generation_prompt=False, tokenize=False):
        text = "".join("<user>" + m["content"] for m in messages) + "<answer>" * add_generation_prompt
        return self.encode(text) if tokenize else text


@unittest.skipIf(mx is None, "needs mlx")
class _WithATinyModel(unittest.TestCase):
    def setUp(self):
        try:
            from mlx_lm.models import cache
            from mlx_lm.models.qwen2 import Model, ModelArgs
        except Exception:
            self.skipTest("needs mlx-lm")
        mx.random.seed(3)
        self.rep = rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.model = Model(ModelArgs(model_type="qwen2", hidden_size=32, num_hidden_layers=2, intermediate_size=64,
                                    num_attention_heads=4, rms_norm_eps=1e-6, vocab_size=400, num_key_value_heads=2))
        rep.tokenizer, rep.answers, rep.repo_id = _Words(), {}, "tiny"
        rep._cache_mod, rep._cache, rep._cache_tokens = cache, None, []
        self.prompt = [5, 6, 7, 8, 9, 10, 11]
        self._read_the_prompt()
        for name in ("wanted", "seconds", "noted", "later", "changes", "words_first"):
            self.addCleanup(setattr, flow._AHEAD, name, None)

    def _read_the_prompt(self):
        self.rep._keep_shared_prefix([])
        mx.eval(self.rep.model(mx.array([self.prompt]), cache=self.rep._cache))
        self.rep._cache_tokens = list(self.prompt)

    def _held(self):
        return [mx.array(a) for c in self.rep._cache for a in c.state]

    def _near(self, a, b):
        self.assertEqual([x.shape for x in a], [x.shape for x in b])
        self.assertLess(max(mx.abs(x - y).max().item() for x, y in zip(a, b)), 5e-3)


class InOnePassTests(_WithATinyModel):
    ROWS = [([1, 2, 3, 4, 5], None, 0), ([8, 8], 0, 3)]

    def test_neither_sees_the_other(self):
        rep, kept, before = self.rep, [], self._held()
        both = rep._read_branches(self.ROWS, [21, 22, 23], kept)
        self._near(before, self._held())                         # the cache is as it was
        self._near([both[:7]], [rep._read_branches(self.ROWS)])
        self._near([both[7:]], [rep.model.model(mx.array([[21, 22, 23]]), rep._cache)[0]])
        self._near([a[:, :, 7:] for a in self._held()], [a for pair in kept for a in pair])

    def _tell(self, tokens, n):
        """The tidying model wants to read `tokens`; the judge takes them along."""
        rep = self.rep
        rep.answers = {}
        flow._AHEAD.words_first, flow._AHEAD.seconds = True, 0.04
        self.assertRaises(flow._TalkedOn, rep._next_tokens, tokens, n)
        flow._AHEAD.words_first = False
        self.assertTrue(rep.judge([("we saw a store there", (9, 14, "story"))], rep.answers))
        self.assertIsNone(rep._along)

    def test_what_came_along_is_not_read_again(self):
        rep, tokens = self.rep, [21, 22, 23, 24, 25]
        for later, n, still in ((tokens, 3, []), ([21, 22, 33, 24, 25], 2, [3]), ([*tokens, 26], 3, [3]),
                                (tokens, 4, [4]), ([31, 2], 1, [2])):
            want = rep._next_tokens(later, n)
            held = self._held()
            self._read_the_prompt()
            self._tell(tokens, 3)
            with mock.patch.object(type(rep.model.model), "__call__", autospec=True,
                                   side_effect=type(rep.model.model).__call__) as read:
                self.assertEqual(rep._next_tokens(later, n), want)
            self.assertEqual([c.args[1].shape[1] for c in read.call_args_list], still)
            self._near(self._held(), held)
            self.assertIsNone(rep._told)
            self._read_the_prompt()

    def test_only_if_the_prompt_is_still_the_same(self):
        rep = self.rep
        self._tell([21, 22, 23], 2)
        rep._cache_mod.trim_prompt_cache(rep._cache, 2)
        rep._cache_tokens = rep._cache_tokens[:-2]
        want = mx.argmax(rep.model(mx.array([[*self.prompt[:-2], 21, 22, 23]]))[0, -2:], axis=-1).tolist()
        self.assertEqual(rep._next_tokens([21, 22, 23], 2), want)
        self.assertEqual(rep._cache[0].offset, len(self.prompt) - 2 + 3)

    def test_nobody_waits_nothing_comes_along(self):
        rep = self.rep
        rep._along = ([21, 22], 1, rep._cache, rep._cache_tokens)
        rep.judge([("we saw a store there", (9, 14, "story"))], rep.answers)
        self.assertEqual((rep._along, rep._told), (None, None))

    def test_not_more_than_the_fast_kernels_take(self):
        rep = self.rep
        with mock.patch.object(rep, "_read_branches", wraps=rep._read_branches) as read:
            self._tell([21] * 251, 1)
        self.assertEqual(len(read.call_args.args), 1)
        self.assertIsNone(rep._told)


class WholeDictationTests(_WithATinyModel):
    """clean() with the key up: the same text, whether the two work in one pass or in two."""

    SAID = "We should ask at the store about it. I think the hole team wants to know."

    def _clean(self, said, rivals=(), along=True, ms=24.0):
        rep, reads = self.rep, []
        rep.answers = {}
        self._read_the_prompt()
        heard = flow.Transcript(said)
        heard.look = lambda: rivals
        branches, tokens = rep._read_branches, rep._next_tokens

        def next_tokens(new, n):
            told = rep._told
            out = tokens(new, n)
            reads.append("told" if told and list(told[0][0]) == list(new) else "tidying")
            return out

        def read(rows, *more):
            reads.append("both" if more else "judge")
            return branches(rows, *more)
        with mock.patch.multiple(rep, _next_tokens=next_tokens, _read_branches=read, _judge_ms=lambda _tokens: ms,
                                 _ALONG_AT_MOST=256 if along else 0), \
                mock.patch.object(flow, "_LOCAL_REPAIRER", rep), \
                mock.patch.object(flow, "_repair_prompt", lambda *_a: [{"role": "system", "content": "Mend it."}]), \
                mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep):
            text = str(flow.clean(heard, {**flow.DEFAULT_CONFIG, "cleanup": "local", "learn_vocab": False}, waiting=True))
        self.assertEqual((rep._along, rep._told), (None, None))
        return text, reads

    def test_one_pass_instead_of_two(self):
        for rivals in ((), ((5, "store", "story", -1.5),)):
            text, reads = self._clean(self.SAID, rivals)
            self.assertEqual(reads[:2], ["both", "told"])
            apart, reads = self._clean(self.SAID, rivals, along=False)
            self.assertEqual((text, reads[:2]), (apart, ["judge", "tidying"]))

    def test_with_time_to_spare_nothing_is_read_twice(self):
        for marks in ("", " He sent it to Laura. Who takes care of it. Because we needed milk."):
            _text, reads = self._clean(self.SAID + marks, ms=0.5)
            self.assertEqual((reads[:2], reads.count("both")), (["both", "told"], 1))

    def test_where_another_word_is_likely_the_tidying_waits(self):
        _text, reads = self._clean(self.SAID, ((5, "store", "story", 0.5),))
        self.assertEqual(reads[:2], ["judge", "tidying"])

    def test_with_nothing_to_ask_it_is_as_before(self):
        for said in ("We went home early.", "He sent it to Laura. Who takes care of it."):       # (only a mark)
            _text, reads = self._clean(said)
            self.assertEqual(set(reads), {"tidying"})


class ComesAlongTests(_WithAJudge):
    """What the judge is asked while the tidying is still to come."""

    def _asked(self, said, rivals=(), wrote=None):
        def tidy(messages, **_kw):
            if getattr(flow._AHEAD, "words_first", None):
                raise flow._TalkedOn
            return wrote or messages[-1]["content"]
        rep, heard = self.rep, flow.Transcript(said)
        rep.generate_chat, heard.look, rep.answers = tidy, lambda: rivals, {}
        del self.passes[:]
        with mock.patch.object(flow, "_LOCAL_REPAIRER", rep), \
                mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep):
            text = str(flow.clean(heard, {**flow.DEFAULT_CONFIG, "cleanup": "local", "learn_vocab": False}, waiting=True))
        return text, [others for _size, others in self.passes]

    def test_words_that_sound_the_same_are_asked_about_at_once(self):
        self.likes = ("story", "whole")
        first = "The hole team is back at work on Monday. Then we can all sit down and talk. "
        text, passes = self._asked(first + "Do you have a store idea?", ((21, "store", "story", -0.5),))
        self.assertEqual(text, first.replace("hole", "whole") + "Do you have a story idea?")
        self.assertEqual((passes[0][0], "whole" in passes[0], len(passes)), ("story", True, 1))

    def test_so_are_marks_if_there_is_room(self):
        self.likes = (" because", "whole")
        text, passes = self._asked("I told them at once. Because they had asked. Then we all sat down. The hole team did.")
        self.assertEqual((text, len(passes)),
                         ("I told them at once because they had asked. Then we all sat down. The whole team did.", 1))
        text, passes = self._asked("I told them at once. Because they had asked.")               # not worth a pass
        self.assertEqual((text, passes), ("I told them at once. Because they had asked.", []))


    def test_the_judge_pays_only_for_what_it_adds(self):
        # So there is still time for a word that the tidying changed, as if it had not come along.
        rep, alone = self.rep, self.rep._gains

        def gains(part, read, along=None):
            self.now += (rep._judge_ms(60 + 40) - rep._judge_ms(60)) / 1000 if along else 0
            return alone(part, read)
        rep._gains = gains
        for along, left in ((([7] * 40, 1, None, None), 0.040 - 0.014), (None, 0.040 - 0.024)):
            rep.answers, rep._along, flow._AHEAD.seconds = {}, along, 0.040
            self.assertTrue(rep.judge([(" ".join(map(str, range(40))) + " store", (109, 114, "story"))], rep.answers))
            self.assertAlmostEqual(flow._AHEAD.seconds, left, places=6)


class AttemptsTests(unittest.TestCase):
    def _choose(self, says, new):
        says = re.findall(r"\s?[^|]+", says)
        again = next((j for j in range(2, len(says)) if says[j] == new), None)
        return flow._Proof([*says, ""], frozenset()).choose(1, new, again)

    def test_another_word_in_place_of_a_mark_is_not_tried(self):
        # Only your next word is, or what it may have been.
        for says, new in ((" coffee|.", " brand"), (" work|.| It", " remains"), (" lunch|,| more| like", " looks"),
                          (" at| |3", " three")):
            self.assertIsNone(self._choose(says, new), (says, new))
        for says, new, on in ((" stop|.| Then", " then", 2), (" home|,| their| dog", " there", 2),
                              (" well|,| you| know", " you", 3)):
            self.assertEqual(self._choose(says, new), on, (says, new))


class YourTermsTests(unittest.TestCase):
    def test_they_are_worked_out_again_when_a_file_changed(self):
        with tempfile.TemporaryDirectory() as home:
            vocab, corrections = Path(home) / "vocab.json", Path(home) / "corrections.json"

            def write(path, data):
                path.write_text(json.dumps(data))
            words = {w.lower(): {"count": 9, "form": w, "seen": 1} for w in ("Vercel", "HubSpot")}
            write(vocab, words)
            write(corrections, {})
            with mock.patch.multiple(flow, VOCAB_PATH=vocab, CORRECTIONS_PATH=corrections), \
                    mock.patch.object(flow, "_is_distinctive", wraps=flow._is_distinctive) as looked:
                self.assertEqual(sorted(flow.distinctive_terms()), ["HubSpot", "Vercel"])
                flow.distinctive_terms().append("mine")          # (what you get is yours)
                self.assertEqual(sorted(flow.distinctive_terms()), ["HubSpot", "Vercel"])
                self.assertEqual(looked.call_count, 2)
                self.assertEqual(len(flow.distinctive_terms(1)), 1)
                write(corrections, {"superbase": "Supabase"})
                self.assertIn("Supabase", flow.distinctive_terms())
                write(vocab, {**words, "figma": {"count": 9, "form": "FigJam", "seen": 1}})
                self.assertIn("FigJam", flow.distinctive_terms())


if __name__ == "__main__":
    unittest.main()

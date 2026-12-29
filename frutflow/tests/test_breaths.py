"""A breath in front of "and" is no end of a sentence: what the speech model nearly wrote decides."""
from __future__ import annotations

import math
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402

try:
    import mlx.core as _mx
except Exception:  # noqa: BLE001
    _mx = None


def heard(text, *commas):
    """A transcript; `commas`: how much likelier a comma was at each period in front of and, but, so, because."""
    commas, words = list(commas), []
    for n, w in enumerate(text.split()):
        if words and words[-1][0][-1] == "." and w.lower().strip(",") in ("and", "but", "so", "because") and commas:
            words[-1] = (flow._Breath(words[-1][0]), words[-1][1])
            words[-1][0].comma = commas.pop(0)
        words.append((w, 0.3 * n))
    out = flow.Transcript(text)
    out.words, out.pauses = tuple(words), flow._sentence_pauses(words)
    return out


class BreathTests(unittest.TestCase):
    def _typed(self, text, *commas, **cfg):
        cfg = {**flow.DEFAULT_CONFIG, "cleanup": "basic", **cfg}
        return str(flow.clean(heard(text, *commas), cfg, {"app": "Notes", "bundle_id": "com.apple.Notes"}))

    def test_a_breath_is_a_comma(self):
        self.assertEqual(self._typed("Find out why and fix it. And don't change anything else.", -0.3),
                         "Find out why and fix it, and don't change anything else.")
        self.assertEqual(self._typed("It costs nothing to be nice. And usually I roll my eyes at that. But I thought "
                                     "about it.", -2.4, -1.3),
                         "It costs nothing to be nice, and usually I roll my eyes at that, but I thought about it.")
        self.assertEqual(self._typed("Feed the cat first. Because otherwise she'll scream.", -3.5),
                         "Feed the cat first, because otherwise she'll scream.")

    def test_where_the_period_was_clearly_heard_it_stays(self):
        for text, comma in (("That's scary. And I would write things down.", -2.6),
                            ("Send it to me. But please write like a person.", -5.0),
                            ("We stayed at home. Because nobody called us.", -4.5)):
            self.assertEqual(self._typed(text, comma), text)
            self.assertEqual(self._typed(text), text)            # nobody noted anything (Windows, Whisper)

    def test_so_begins_a_sentence(self):
        text = "They make it at home. So demand for coffee is inelastic."
        self.assertEqual(self._typed(text, -0.7), text)

    def test_the_next_point_stays_a_sentence(self):
        for text in ("Hire slow and fire fast. And finally, ship something ugly this week.",
                     "We spend real money on those. And the last thing is timing.",
                     "The kitchen is done. And one more thing, the plumber left his keys here."):
            self.assertEqual(self._typed(text, -0.5), text)
        self.assertEqual(self._typed("Nobody asked for them. And the first real conversation changed the plan.", -1.7),
                         "Nobody asked for them, and the first real conversation changed the plan.")

    def test_because_may_lead_into_the_next_sentence(self):
        text = "I left early. Because of the snow, the trains were late all day."
        self.assertEqual(self._typed(text, -0.5), text)
        self.assertEqual(self._typed("Feed the cat first. Because otherwise, she'll scream at you.", -0.5),
                         "Feed the cat first, because otherwise, she'll scream at you.")

    def test_no_sentence_gets_too_long(self):
        front = "We walked along the river for a while and talked about the house and the garden and the kids."
        behind = "And then we sat down on a bench under the old maple and ate the sandwiches that my mother had made."
        self.assertGreater(len((front + behind).split()), flow._BREATH_MOST_WORDS)
        self.assertEqual(self._typed(f"{front} {behind}", -0.1), f"{front} {behind}")

    def test_abbreviations_and_your_own_marks(self):
        self.assertEqual(self._typed("We meet at the office of Miller Inc. And bring the plans.", -0.5),
                         "We meet at the office of Miller Inc. And bring the plans.")
        self.assertEqual(flow._join_breaths("2. And we go.", heard("2. And we go.", -0.5).pauses), "2. And we go.")
        text = "The first period was good. And we won."
        self.assertEqual(self._typed(text, -0.5), text)          # "period" may have been a mark of yours

    def test_lists_still_go_by_the_periods(self):
        said = ("Action items. Raj pulls the report by Friday. I write up the request. And we meet again on Monday.")
        self.assertEqual(self._typed(said, -0.5).split("\n")[0], "Action items:")
        self.assertIn("\n- We meet again on Monday", self._typed(said, -0.5))
        self.assertEqual(self._typed(said, -0.5), self._typed(said))

    def test_other_languages_and_no_tidying(self):
        text = "Find out why. And fix it."
        self.assertEqual(self._typed(text, -0.5, cleanup="none"), text)
        self.assertEqual(self._typed(text, -0.5, language="de"), text)

    def test_two_places_that_look_alike(self):
        text = "I saw it. And then I left. She saw it. And then she left."
        self.assertEqual(self._typed(text, -0.5, -6.0), text)    # one of the two was clearly a period
        self.assertEqual(self._typed(text, -0.5, -0.8), "I saw it, and then I left. She saw it, and then she left.")
        # An "um" that is gone by now: it stood there only once, so it is the same place.
        said = "I like it. And um we could sell it."
        self.assertEqual(self._typed(said, -0.5), "I like it, and we could sell it.")

    def test_the_judge_is_easier_to_convince_about_so(self):
        def settled(gain, *commas):
            text = "Nobody knows who's answering. So some people get three replies."
            weigh = lambda asked: [[gain] * len(places) for _t, places in asked]
            return flow._settle_marks(text, text, weigh, [p for p in heard(text, *commas).pauses if len(p) > 2])
        joined = "Nobody knows who's answering, so some people get three replies."
        self.assertEqual(settled(2.0, -2.3), joined)
        self.assertNotEqual(settled(2.0, -3.5), joined)
        self.assertNotEqual(settled(1.0, -2.3), joined)
        self.assertNotEqual(settled(2.0), joined)
        self.assertEqual(settled(4.5), joined)


class JudgedTests(unittest.TestCase):
    def _settled(self, text, *likes):
        def weigh(asked):
            return [[sum(6.0 for like in likes if like in t[:a] + other + t[b:]) for a, b, other in places]
                    for t, places in asked]
        return flow._settle_marks(text, text, weigh)

    def test_like_how_much_it_costs(self):
        text = "Answer the questions people ask. Like how much it costs, and where it ships."
        self.assertEqual(self._settled(text, "ask, like how"),
                         "Answer the questions people ask, like how much it costs, and where it ships.")
        text = "He is very patient. Like his father, he never raises his voice."
        self.assertEqual(self._settled(text), text)


class NotedTests(unittest.TestCase):
    def test_pauses_and_breaths_side_by_side(self):
        words = [("We", 0.0), ("won.", 0.3), ("And", 2.0), ("they", 2.3), ("lost.", 2.6), ("Good.", 2.9), ("Bye.", 3.2)]
        self.assertEqual(flow._sentence_pauses(words), ((["won"], ["and", "they"]),))
        words[1] = (flow._Breath("won."), 0.3)
        words[1][0].comma = -1.5
        self.assertEqual(flow._sentence_pauses(words),
                         ((["won"], ["and", "they"]), (["won"], ["and", "they"], -1.5)))

    def test_it_comes_along_with_the_words(self):
        token = lambda text, start, **more: types.SimpleNamespace(text=text, start=start, **more)
        result = types.SimpleNamespace(sentences=[types.SimpleNamespace(tokens=[
            token(" We", 0.1), token(" won", 0.4), token(".", 0.6, comma=-1.0), token(" And", 0.8), token(" left", 1.0),
            token(".", 1.2)])])
        out = flow.ParakeetTranscriber._with_pauses(None, "We won. And left.", result)
        self.assertEqual(out.words, (("We", 0.1), ("won.", 0.4), ("And", 0.8), ("left.", 1.0)))
        self.assertEqual(out.pauses, ((["won"], ["and", "left"], -1.0),))
        kept = flow._Kept(16000, "Hello.", (), ("we", "won"), flow._Kept())
        self.assertEqual(kept.join(out).pauses, out.pauses)

    def test_a_kept_sentence_takes_it_along(self):
        words = [("We", 5.1), ("won.", 5.4), ("And", 6.4), ("left", 6.8), ("them.", 7.2), ("Then", 8.9), ("it", 9.2),
                 ("rained.", 9.5)]
        words[1] = (flow._Breath("won."), 5.4)
        words[1][0].comma = -1.0
        said = flow.Transcript(" ".join(w for w, _at in words))
        said.words = tuple(words)
        pauses = mock.Mock(gap=lambda a, b: int(a * 16000) + 1)
        kept = flow._Kept().further(said, 12 * 16000, pauses)
        self.assertEqual(kept.text, "We won. And left them.")
        self.assertIn((["won"], ["and", "left"], -1.0), kept.pauses)

    @unittest.skipIf(_mx is None, "needs mlx")
    def test_what_the_speech_model_nearly_wrote(self):
        names = [" it", ".", ",", " And", " and", " He"]
        model = types.SimpleNamespace(vocabulary=names)
        def run(*pieces, comma=0.0):
            found = [types.SimpleNamespace(text=names[p]) for p in pieces if p < 6]
            sure = _mx.array([[0.0, 5.0, 5.0 + comma, 0.0, 0.0, 0.0, 0.0]])
            flow._hear_commas(model, found, [(n, p, 1) for n, p in enumerate(pieces)], [(sure, ())] * len(pieces))
            return [getattr(t, "comma", None) for t in found]
        self.assertEqual(run(0, 6, 1, 3, 0, 1, comma=-1.5), [None, -1.5, None, None, None])      # (6: nothing said)
        self.assertEqual(run(0, 1, 5, 0, 1, comma=-1.5), [None] * 5)
        self.assertEqual(run(0, 2, 4), [None, 0.0, None])
        self.assertEqual(run(), [])

    @unittest.skipIf(_mx is None, "needs mlx")
    def test_trouble_costs_no_word(self):
        found = [types.SimpleNamespace(text=t) for t in (" it", ".", " And")]
        with mock.patch("builtins.print"):
            flow._hear_commas(types.SimpleNamespace(vocabulary=["x"]), found, [], [])
        self.assertFalse(hasattr(found[1], "comma"))


if __name__ == "__main__":
    unittest.main()

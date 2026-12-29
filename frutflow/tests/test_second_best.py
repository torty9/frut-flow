"""Words the speech model wasn't sure of: its second and third choice, and the sentence that decides."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402

try:
    import mlx.core as _mx
    import mlx.nn as _nn
    from parakeet_mlx.alignment import AlignedToken, sentences_to_result, tokens_to_sentences
except Exception:  # noqa: BLE001  Windows, or an Intel Mac
    _mx = None


class WholeWordTests(unittest.TestCase):
    def test_pieces_become_whole_words(self):
        said = [" if", " you", " have", " a", " stor", "e", " ide", "a", "."]
        for a, b, new in ((4, 6, [" story"]), (5, 6, ["y"]), (5, 7, ["y", " ide"])):
            self.assertEqual(flow._whole_words(said, a, b, new), (4, "store", "story"))

    def test_an_ending_more_or_less(self):
        said = [" I", " lost", " my", " card", "s", " today", "."]
        self.assertEqual(flow._whole_words(said, 4, 5, []), (3, "cards", "card"))
        self.assertEqual(flow._whole_words(said, 6, 6, ["s"])[:2], (5, "today."))
        self.assertEqual(flow._whole_words(said, 3, 5, [" c", "ar", "t"]), (3, "cards", "cart"))

    def test_one_word_for_two(self):
        said = [" Some", " at", " two", "."]
        self.assertEqual(flow._whole_words(said, 0, 2, [" sum", "mit"]), (0, "Some at", "summit"))

    def test_only_marks_or_only_a_word_more_is_no_other_word(self):
        said = [" Well", ",", " it", " works", "."]
        self.assertIsNone(flow._whole_words(said, 1, 2, ["."]))
        self.assertIsNone(flow._whole_words(said, 2, 2, [" but"]))
        self.assertIsNone(flow._whole_words(said, 2, 3, []))


class WhatMayChangeTests(unittest.TestCase):
    def test_other_words(self):
        for old, new in (("store", "story"), ("Some at", "summit"), ("he", "I"),
                         ("turned out", "churned"), ("Greg", "England"), ("SAE", "SAT"), ("I", "I've"),
                         ("a modest,", "immodest,")):
            self.assertTrue(flow._may_be_rivals(old, new), (old, new))

    def test_never_a_number_or_a_negation(self):
        for old, new in (("150", "850"), ("four", "for"), ("two", "to"), ("$20", "20"), ("6%", "six"),
                         ("not", "now"), ("can", "can't"), ("know", "no"), ("want", "won't")):
            self.assertFalse(flow._may_be_rivals(old, new), (old, new))

    def test_not_the_same_words_written_otherwise(self):
        for old, new in (("health care", "healthcare"), ("I'm", "I am"), ("Kiara's", "Kiara is"),
                         ("'cause", "because"), ("back-end", "back end"), ("They'll", "they will")):
            self.assertFalse(flow._may_be_rivals(old, new), (old, new))

    def test_no_letters_acronyms_addresses_and_words_settled_elsewhere(self):
        for old, new in (("FM", "atmosphere"), ("with J", "which"), ("dude", "d"), ("priya.raman", "priya"),
                         ("flow.py", "flow"), ("their", "there are"), ("flavor", "flavour")):
            self.assertFalse(flow._may_be_rivals(old, new), (old, new))

    def test_no_whole_phrases(self):
        self.assertFalse(flow._may_be_rivals("it is what it", "a"))


class _Rep:
    """Stands in for _LocalRepairer: likes some phrases."""

    def __init__(self, **likes):
        self.likes = {k.replace("_", " "): v for k, v in likes.items()}
        self.asked, self.answers = [], None

    def weigh(self, sentences):
        self.asked += sentences
        worth = lambda t: sum(v for k, v in self.likes.items() if k in t.lower())  # noqa: E731
        return [[worth(t[:a] + other + t[b:]) - worth(t) for a, b, other in places]
                for t, places in sentences]


class SentenceDecidesTests(unittest.TestCase):
    TEXT = "Call me back. As always, if you have a store idea, tell me. Thanks for that."
    RIVALS = ((9, "store", "story", -0.5),)

    def test_the_sentence_needs_another_word(self):
        rep = _Rep(story_idea=12)
        self.assertEqual(flow._settle_rivals(self.TEXT, self.RIVALS, rep),
                         self.TEXT.replace("store", "story"))
        # Asked with the sentence in front of it, up to its own end.
        self.assertEqual(rep.asked, [("Call me back. As always, if you have a store idea, tell me.",
                                      ((39, 44, "story"),))])

    def test_the_marks_stay(self):
        text = 'He did "token caching." That helps, Tomoku, thanks.'
        for rival, likes, want in (((3, 'caching."', "cache", -0.2), "token_cache", 'token cache." That'),
                                   ((6, "Tomoku", "Tomoko", 6.0), "tomoko", "helps, Tomoko, thanks."),
                                   ((2, '"token', "England,", 0.0), "england", '"England caching."')):
            self.assertIn(want, flow._settle_rivals(text, (rival,), _Rep(**{likes: 12})))

    def test_the_capital_of_the_sentence_stays(self):
        text = "We did it. Store ideas are welcome, says Greg today."
        for rival, likes, want in (((3, "Store", "story", 0.0), "story", "it. Story ideas"),
                                   ((8, "Greg", "England", 0.0), "england", "says England today."),
                                   ((8, "Greg", "grey", 0.0), "grey", "says grey today."),
                                   ((0, "We", "he", 0.0), "he did", "He did it.")):
            self.assertIn(want, flow._settle_rivals(text, (rival,), _Rep(**{likes.replace(" ", "_"): 12})))

    def test_what_it_sounded_like_counts(self):
        for sound, gain, taken in ((-0.5, 6, False), (-0.5, 7, True), (-2.4, 11, False), (-2.4, 12, True),
                                   (1.4, 0.9, False), (1.5, 1.1, True), (2.6, 0, True)):
            got = flow._settle_rivals(self.TEXT, ((9, "store", "story", sound),), _Rep(story_idea=gain))
            self.assertEqual("story" in got, taken, (sound, gain))

    def test_only_another_ending_takes_more(self):
        text = "Her waist size changed, so return the belt."
        for gain, taken in ((6, False), (9, True)):
            got = flow._settle_rivals(text, ((5, "return", "returned", -0.1),), _Rep(returned=gain))
            self.assertEqual("returned" in got, taken)
            got = flow._settle_rivals(text, ((5, "return", "retain", -0.1),), _Rep(retain=gain))
            self.assertIn("retain", got)

    def test_the_best_of_several_and_none_across_another(self):
        rivals = ((9, "store", "story", -0.5), (9, "store", "stored", -0.1),
                  (8, "a store", "the story", -0.4), (9, "store idea,", "storage,", -0.2))
        got = flow._settle_rivals(self.TEXT, rivals, _Rep(a_story_idea=12, stored_idea=6, storage=7))
        self.assertEqual(got, self.TEXT.replace("store", "story"))

    def test_a_text_that_was_changed_since_is_left_alone(self):
        rep = _Rep(story_idea=12)
        text = self.TEXT.replace("store", "shop")
        self.assertEqual(flow._settle_rivals(text, self.RIVALS, rep), text)
        self.assertEqual(rep.asked, [])

    def test_a_fragment_says_too_little(self):
        rep = _Rep(peas=99)
        self.assertEqual(flow._settle_rivals("Real peace.", ((1, "peace.", "peas.", -0.1),), rep),
                         "Real peace.")
        self.assertEqual(rep.asked, [])

    def test_a_word_the_cleanup_takes_out_is_not_asked_about(self):
        rep = _Rep(hum=99)
        text = "So I was um going to call her."
        self.assertEqual(flow._settle_rivals(text, ((3, "um", "uh", -0.1),), rep), text)
        self.assertEqual(rep.asked, [])

    def test_words_that_sound_the_same_are_asked_about_as_well(self):
        text = "The new higher orientation starts on Monday."
        got = flow._settle_rivals(text, ((2, "higher", "fire", -1.0),), _Rep(fire=7, hire=6))
        self.assertEqual(got, "The new hire orientation starts on Monday.")
        text = "Make the header green, weight, no, dark green, and the text white."
        got = flow._settle_rivals(text, ((4, "weight,", "white,", -1.1),), _Rep(white=10, wait=5))
        self.assertIn("green, wait, no,", got)

    def test_a_spoken_command_stays_one(self):
        rep = _Rep(lime=99, wine=99)
        text = "Dear Sarah comma new line thanks for the call."
        for rival in ((4, "line", "lime", -0.1), (3, "new line", "wine", -0.1)):
            self.assertEqual(flow._settle_rivals(text, (rival,), rep), text)
        self.assertEqual(rep.asked, [])

    def test_what_was_asked_during_a_pause_is_not_asked_again(self):
        rep = _Rep(story_idea=12)
        rep.answers = {}
        flow._settle_rivals(self.TEXT, self.RIVALS, rep)
        more = self.TEXT + " And one more rode."
        rivals = self.RIVALS + ((19, "rode.", "road.", -0.2),)
        self.assertIn("story", flow._settle_rivals(more, rivals, rep))
        self.assertEqual(len(rep.asked), 2)          # the second sentence once, the last once

    def test_one_change(self):
        for a, b, change in (("a store idea", "a story idea", (2, 7, "story")),
                             ("some at two", "summit two", (0, 7, "summit")),
                             ("in the store", "in the story", (7, 12, "story")),
                             ("cards and all", "card and all", (0, 5, "card"))):
            got = flow._one_change(a, b)
            self.assertEqual(got, change)
            self.assertEqual(a[:got[0]] + got[2] + a[got[1]:], b)


def _heard(text, rivals=(), pauses=()):
    out = flow.Transcript(text)
    out.look, out.pauses = flow._Later(lambda: tuple(rivals)), tuple(pauses)
    return out


class CleanTests(unittest.TestCase):
    CFG = {**flow.DEFAULT_CONFIG, "cleanup": "local", "learn_vocab": False}

    def _clean(self, heard, rep, **cfg):
        with (mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep),
              mock.patch.object(flow, "local_repair", lambda text, *_a, **_k: text),
              redirect_stdout(io.StringIO())):
            return str(flow.clean(heard, {**self.CFG, **cfg}))

    def test_the_words_are_settled_before_anything_else(self):
        heard = _heard("Make the header green, weight, no, dark green.",
                       [(4, "weight,", "wait,", -0.8)])
        self.assertIn("ark green", self._clean(heard, _Rep(wait=11)))
        self.assertNotIn("weight", self._clean(heard, _Rep(wait=11)))
        self.assertIn("store", self._clean(_heard("If you have a store idea, tell me.",
                                                  [(4, "store", "story", -0.5)]), _Rep()))

    def test_only_with_the_model_in_english_and_never_against_a_failure(self):
        heard = _heard("If you have a store idea, tell me.", [(4, "store", "story", -0.5)])
        rep = _Rep(story_idea=12)
        self.assertIn("story", self._clean(heard, rep))
        self.assertIn("store", self._clean(heard, rep, cleanup="basic"))
        self.assertIn("store", self._clean(heard, rep, language="es"))
        self.assertIn("store", self._clean(heard, types.SimpleNamespace(repo_id="Windows")))
        rep.weigh = mock.Mock(side_effect=RuntimeError("no GPU"))
        self.assertIn("store", self._clean(heard, rep))


class HeardOnceMoreTests(unittest.TestCase):
    """_Kept.heard_better puts settled sentences right. Their rivals go along with the words."""

    SAID = ("We went home.", "And sled well.", "Then it rained.")     # settled one after the other
    CUTS = (6.0, 12.0, 18.0)

    def setUp(self):
        def rival(k, old, new):
            return (k, old, new, -1.0)
        self.first = {"went": rival(1, "went", "want"), "sled": rival(1, "sled", "slept"),
                      "well.": rival(2, "well.", "will."), "it": rival(1, "it", "that"),
                      "rained.": rival(2, "rained.", "reigned.")}
        kept = flow._Kept(tried=1)
        for text, cut in zip(self.SAID, self.CUTS):
            heard = _heard(text, [self.first[w] for w in text.split() if w in self.first])
            before = kept
            kept = flow._Kept(int(cut * flow.SAMPLE_RATE), f"{before.text} {text}".strip(), (), ("x", "y"), before,
                              between=cut - 1.5, look=flow._Later(before._rivals, heard, 3))
        self.kept = kept

    def _again(self, now, rivals=()):
        """What the text and its rivals are when a later pass heard the sentences `now`."""
        words, out = [], []
        for text, end in zip(now, self.CUTS):
            words += [(w, end - 5.0 + 0.4 * n) for n, w in enumerate(text.split())]
        for word, new in rivals:
            out.append(([w for w, _at in words].index(word), word, new, -0.5))
        cuts = self.kept.cuts()
        kept = self.kept.heard_better(words, cuts[0], cuts[-1], flow._Later(lambda: tuple(out)))
        said = kept.text.split()
        for k, old, _new, _how in kept.look():
            self.assertEqual(said[k:k + len(old.split())], old.split())       # each at its own word
        return kept.text, [*dict.fromkeys((old, new) for _k, old, new, _how in kept.look())]

    ALL = [("went", "want"), ("sled", "slept"), ("well.", "will."), ("it", "that"), ("rained.", "reigned.")]

    def test_without_a_correction(self):
        cuts = self.kept.cuts()
        kept = self.kept.heard_better([], cuts[0], cuts[-1], flow._Later(lambda: ()))
        self.assertEqual((kept.text, [r[1:3] for r in kept.look()]), (" ".join(self.SAID), self.ALL))

    def test_a_word_that_was_heard_otherwise(self):
        text, rivals = self._again(["We went home.", "And slept well.", "Then it rained."],
                                   [("slept", "sled"), ("rained.", "drained.")])
        self.assertEqual(text, "We went home. And slept well. Then it rained.")
        # What the later pass was sure of has no rivals any more.
        self.assertEqual(rivals, [("slept", "sled"), ("rained.", "drained.")])

    def test_between_the_first_hearing_and_the_later_one_the_sentence_decides(self):
        # "The veseline system" was heard later in place of "the design system".
        text, rivals = self._again(["We went home.", "And slapped well.", "Then it rained."])
        self.assertEqual((text, rivals), ("We went home. And slapped well. Then it rained.", [("slapped", "sled")]))
        words = text.split()
        rival = (words.index("slapped"), "slapped", "sled", flow._HEARD_FIRST)
        for gain, said in ((2, "sled"), (0, "slapped")):
            self.assertIn(said, flow._settle_rivals(text, [rival], _Rep(and_sled=gain)))
        # It stays asked when one more pass hears the same again.
        self.kept = self.kept.heard_better(
            [("We", 1.0), ("went", 1.4), ("home.", 1.8), ("And", 7.0), ("slapped", 7.4), ("well.", 7.8)],
            self.kept.cuts()[0], self.kept.cuts()[2])
        self.assertEqual(self._again(["We went home.", "And slapped well.", "Then it rained."])[1], [("slapped", "sled")])
        # A number or a "not" no sentence can know: what was heard with more around it stays.
        self.assertEqual(self._again(["We went home.", "And not well.", "Then it rained."])[1], [])

    def test_one_that_inserts_a_word_and_one_that_drops_one(self):
        text, rivals = self._again(["We all went home.", "And well.", "Then it rained."],
                                   [("home.", "Rome."), ("well.", "whale."), ("it", "she")])
        self.assertEqual(text, "We all went home. And well. Then it rained.")
        self.assertEqual(rivals, [("home.", "Rome."), ("well.", "whale."), ("it", "she")])

    def test_words_that_stayed_in_spite_of_it_keep_theirs_at_their_new_place(self):
        # The later pass went blank in the last sentence: three words and more missing stay.
        text, rivals = self._again(["We all went home.", "And slept well.", ""], [("slept", "sled")])
        self.assertEqual(text, "We all went home. And slept well. Then it rained.")
        self.assertEqual(rivals, [("slept", "sled"), ("it", "that"), ("rained.", "reigned.")])

    def test_only_the_middle_one(self):
        cuts = self.kept.cuts()
        words = [("And", 7.0), ("then", 7.3), ("sled", 7.7), ("well.", 8.0)]
        kept = self.kept.heard_better(words, cuts[1], cuts[2],
                                      flow._Later(lambda: ((1, "then", "than", -0.5), (2, "sled", "slid", -0.5))))
        self.assertEqual(kept.text, "We went home. And then sled well. Then it rained.")
        self.assertEqual([r[:3] for r in kept.look()], [
            (1, "went", "want"), (4, "then", "than"), (5, "sled", "slid"), (8, "it", "that"),
            (9, "rained.", "reigned.")])
        self.assertEqual([k.text.split() == kept.text.split()[:len(k.text.split())] for k in kept.cuts()], [True] * 4)

    def test_a_rival_for_two_words_needs_both(self):
        was, now = "I had some at two".split(), "I had some food at two".split()
        rivals = [(2, "some at", "summit", -0.1), (3, "at two", "a tour", -0.1), (4, "two", "too", -0.1)]
        self.assertEqual(flow._rivals_moved(rivals, was, now),
                         ([(4, "at two", "a tour", -0.1), (5, "two", "too", -0.1)], {0, 1, 2, 4, 5}))

    def test_the_sound_is_only_asked_when_the_text_is_tidied_up(self):
        asked = []
        cuts = self.kept.cuts()
        kept = self.kept.heard_better([("Then", 13.0)], cuts[0], cuts[-1], flow._Later(lambda: asked.append(1) or ()))
        self.assertEqual(asked, [])
        kept.look()
        kept.look()
        self.assertEqual(asked, [1])


class KeptTests(unittest.TestCase):
    def test_rivals_move_along_with_the_words(self):
        first = _heard("One two three. Four five six.", [(1, "two", "too", -1.0), (4, "five", "fife", -1.0)])
        kept = flow._Kept(at=16000, text="Zero one.", before=flow._Kept(),
                          look=flow._Later(lambda: ((0, "Zero", "Hero", -1.0),)))
        joined = kept.join(first)
        words = joined.split()
        self.assertEqual([(words[k], old) for k, old, _new, _s in joined.look()],
                         [("Zero", "Zero"), ("two", "two"), ("five", "five")])

    def test_a_cut_keeps_those_in_front_of_it(self):
        heard = _heard("One two three. Four five six.", [(1, "two", "too", -1.0), (4, "five", "fife", -1.0)])
        heard.words = (("One", 0.2), ("two", 3.0), ("three.", 5.0), ("Four", 6.0), ("five", 7.0), ("six.", 7.4))
        pauses = types.SimpleNamespace(gap=lambda _a, _b: 5.5 * flow.SAMPLE_RATE)
        kept = flow._Kept().further(heard, int(8 * flow.SAMPLE_RATE), pauses)
        self.assertEqual((kept.text, kept.look()), ("One two three.", ((1, "two", "too", -1.0),)))

    def test_a_transcript_can_go_to_another_process(self):
        import pickle
        heard = _heard("One two three.", [(1, "two", None, lambda _t: 0.0)], [(["three"], ["and", "so"])])
        again = pickle.loads(pickle.dumps(heard))
        self.assertEqual((again, again.pauses, again.look), (heard, heard.pauses, None))

    def test_nothing_is_worked_out_before_somebody_asks_and_only_once(self):
        asked = []
        later = flow._Later(lambda a: asked.append(a) or (1, 2), "sound")
        self.assertEqual(asked, [])
        self.assertEqual((later(), later(), asked), ((1, 2), (1, 2), ["sound"]))
        self.assertEqual(later.args, ())                 # and the sound is let go


class NamesTests(unittest.TestCase):
    """What was written may be a name you use, or one on the screen: then the ear is asked."""

    def _ask(self, old, terms, **sounds):
        self.asked = []

        def ask(text):
            self.asked.append(text)
            return sounds.get(text.replace("'", "_").replace(" ", "_"))
        rivals = [(3, old, None, ask), (5, "store", "story", -0.5)]
        return [r[1:] for r in flow._names_it_may_be(rivals, flow._NameBook(terms)) if r[0] == 3]

    def test_a_name_that_sounds_nearly_as_likely(self):
        got = self._ask("Prius", ["Priya", "Okafor", "Figma"], Priya_s=-2.7, Priya=-8.7)
        self.assertEqual(got, [("Prius", "Priya's", -2.7 + flow._NAME_LEAD)])
        self.assertEqual(self.asked, ["Priya", "Priya's"])      # and nothing else
        self.assertEqual(self._ask("O'Coffar", ["Okafor"], Okafor=-5.3)[0][1], "Okafor")
        self.assertEqual(self._ask("in Figmar", ["Figma"], Figma=-3.0)[0][:2], ("in Figmar", "Figma"))

    def test_no_ordinary_words_off_buttons_and_titles(self):
        learned = ["Pages", "Pauses", "Images", "Wells", "Webinar", "Download", "Vercel", "GitHub"]
        self.assertEqual(set(flow._NameBook(learned).names.values()), {"Webinar", "Vercel", "GitHub"}
                         if not flow._is_ordinary_english("webinar") else {"Vercel", "GitHub"})
        self.assertIn("wells", flow._NameBook(learned, {"welz": "Wells"}).names)

    def test_one_that_does_not(self):
        self.assertEqual(self._ask("Rockbox", ["Dropbox"], Dropbox=-9.0), [])
        self.assertEqual(self._ask("Rockbox", ["Dropbox"]), [])        # it doesn't fit in there at all

    def test_what_is_no_question(self):
        for old, terms in (("Marcus,", ["Marcus"]), ("Marcus's", ["Marcus"]), ("Hey Marcus", ["Marcus"]),
                           ("kitchen", ["Marcus"]), ("Docker file", ["Dockerfile"]), ("150", ["1500"]), ("...", ["Io"])):
            self.assertEqual(self._ask(old, terms, **{t: 0.0 for t in terms}), [], old)
            self.assertEqual(self.asked, [], old)

    def test_your_names_and_what_you_taught_are_left_alone(self):
        rivals = [(0, "frut", "fruit", -0.1), (1, "Marcus", "Marcos", -0.1), (2, "Marcus's", "markers", -0.1),
                  (3, "Versal", "vessel", -0.1), (3, "Versal", None, lambda _t: -9.0), (4, "store", "story", -0.1)]
        got = flow._names_it_may_be(rivals, flow._NameBook(["Marcus", "Vercel"], {"frut": "früt"}))
        self.assertEqual(got, rivals[-1:])                # (Versal: _finish makes it Vercel)

    def test_the_other_rivals_stay_and_no_names_cost_nothing(self):
        rivals = [(5, "store", "story", -0.5), (3, "Prius", None, None)]
        self.assertEqual(flow._names_it_may_be(rivals, flow._NameBook()), rivals[:1])

    def test_few_questions_to_the_ear(self):
        # Each costs a millisecond: three names at most, the likest first ...
        self._ask("Okaffer", ["Okavor", "Okofir", "Okaffar", "Ohkafer", "Okafur", "Hannah"])
        self.assertEqual((len(self.asked), self.asked[0]), (3, "Okaffar"))
        # ... and an ordinary word was most likely said, unless a name looks and sounds much like it.
        for old, name, asked in (("storm", "Sturo", False), ("Storm", "Sturo", True), ("storm", "Storn", True),
                                 ("croc", "Groq", True), ("Rockbox", "Dropbox", True), ("infigma", "Figma", True),
                                 ("Prius", "Hannah", False), ("Gorse", "Ghosh", False)):
            self._ask(old, [name])
            self.assertEqual(self.asked, [name] if asked else [], old)

    def test_a_name_in_two_lists_is_asked_for_once(self):
        asked, yours, screen = [], flow._NameBook(["Okafor"]), flow._NameBook(["OKAFOR", "Okafar"])
        got = flow._names_it_may_be([(0, "Okaffor", None, lambda t: asked.append(t) or -1.0)], yours, screen)
        self.assertEqual(asked, ["Okafor", "Okafar"])            # the way you write it
        self.assertEqual([r[2] for r in got], ["Okafor", "Okafar"])

    def test_a_long_list_blocks_no_second_choice_of_an_ordinary_word(self):
        # "costs" is nearly "Costco", but _finish never makes a name of an ordinary word.
        rivals = [(0, "costs", "cost", -0.5), (0, "costs", None, lambda _t: -9.0), (1, "will", "would", -0.5),
                  (1, "will", None, lambda _t: -9.0), (2, "Versal", "vessel", -0.5), (2, "Versal", None, lambda _t: -9.0)]
        got = flow._names_it_may_be(rivals, flow._NameBook(["Costco", "Jill", "Vercel"]))
        self.assertEqual([r[1:3] for r in got], [("costs", "cost"), ("will", "would")])

    def test_as_quick_with_400_names_and_the_same_without_rapidfuzz(self):
        import itertools
        many = ["".join(p).capitalize() for p in itertools.product(("ka", "mo", "ve", "sha", "tri"), ("la", "ri", "ne", "vo"),
                                                                    ("n", "ra", "x", "li", "do"), ("", "ka", "mo", "ts"))]
        words = ["Kallan", "Morrina", "Vennex", "Shavolis", "the Tridolka", "Trinnedo", "Kalaxes", "storm", "in Movorah"]
        quick = [flow._NameBook(many).look_up(w) for w in words]
        self.assertGreater(len(flow._NameBook(many).names), 380)
        with mock.patch.object(flow, "_rf_extract", None):
            self.assertEqual([flow._NameBook(many).look_up(w) for w in words], quick)
        self.assertGreater(sum(map(bool, quick)), 5, quick)

    def test_the_list_is_only_read_again_when_it_changed(self):
        import json
        with tempfile.TemporaryDirectory() as home:
            used, taught = flow.Path(home) / "vocab.json", flow.Path(home) / "corrections.json"
            with (mock.patch.object(flow, "VOCAB_PATH", used), mock.patch.object(flow, "CORRECTIONS_PATH", taught),
                  mock.patch.object(flow, "_YOUR_NAMES", (None, None, flow._NameBook())),
                  mock.patch.object(flow, "distinctive_terms", wraps=flow.distinctive_terms) as read):
                used.write_text(json.dumps({"okafor": {"form": "Okafor", "count": 3}}))
                books = [flow._your_names() for _ in range(5)]
                self.assertEqual((read.call_count, set(books[0].names)), (1, {"okafor"}))
                self.assertTrue(all(b is books[0] for b in books))
                used.write_text(json.dumps({"okafor": {"form": "Okafor", "count": 14}}))
                self.assertIs(flow._your_names(), books[0])                    # only used once more
                self.assertEqual(read.call_count, 2)
                taught.write_text(json.dumps({"priyah": "Priya"}))
                self.assertEqual(set(flow._your_names().names), {"okafor", "priya"})
                self.assertIsNone(flow._your_names().look_up("Priyah"))        # (taught: _finish)
                self.assertEqual(read.call_count, 3)
                used.unlink()
                self.assertEqual([set(flow._your_names().names) for _ in range(3)], [{"priya"}] * 3)
                self.assertEqual(read.call_count, 4)
        self.assertIs(flow._names_on_screen(("Okafor", "Priya")), flow._names_on_screen(("Okafor", "Priya")))
        flow.FlowApp._keep_answers(False)        # the text is typed: nothing of the screen is kept
        self.assertEqual(flow._names_on_screen.cache_info().currsize, 0)


LETTERS = "abdegiklmnoprstuy"
PAIRS = ["▁b", "▁d", "▁k", "▁m", "▁p", "la", "no", "er", "▁bla", "▁dra", "ra", "▁mer", "▁er", "▁no", "to", "▁to"]


@unittest.skipIf(_mx is None, "needs parakeet-mlx")
class DecoderTests(unittest.TestCase):
    """_rivals on small random networks: they are never sure of anything."""

    WORDS = [*LETTERS, *PAIRS]

    def _model(self, seed):
        from parakeet_mlx.rnnt import (JointArgs, JointNetwork, JointNetworkArgs,
                                       PredictArgs, PredictNetwork, PredictNetworkArgs)
        _mx.random.seed(seed)
        size = len(self.WORDS)
        model = types.SimpleNamespace(
            vocabulary=self.WORDS, durations=[0, 1, 2, 3, 4], max_symbols=10, time_ratio=0.08,
            decoder=PredictNetwork(PredictArgs(True, size, PredictNetworkArgs(8, 2))),
            joint=JointNetwork(JointArgs(size, self.WORDS, JointNetworkArgs(8, "relu", 8, 8), 5)))
        for net in (model.decoder, model.joint):
            net.update(_nn.utils.tree_map(lambda p: p * 4, net.parameters()))
        return model

    def _heard(self, seed):
        """(model, the tokens it writes, [rival, ...])"""
        model, sound = self._model(seed), _mx.random.normal((1, 60, 8), key=_mx.random.key(seed)) * 3
        with mock.patch.object(flow, "_rivals", wraps=flow._rivals) as worked:
            tokens = flow._tdt_greedy_decode(model, sound)[0][0]
            worked.assert_not_called()                   # only when somebody asks
            rivals = flow._rivals_by_word(tokens)
            self.assertLessEqual(worked.call_count, 1)
        return model, tokens, rivals

    def test_every_rival_stands_at_the_word_it_would_replace(self):
        checked = 0
        for seed in range(8):
            _model, tokens, rivals = self._heard(seed)
            words = "".join(t.text for t in tokens).split()
            for k, old, new, worth in rivals:
                self.assertEqual(old.split(), words[k:k + len(old.split())])
                if new is not None:
                    checked += 1
                    self.assertNotEqual(old, new)
                    self.assertLess(worth, 60.0)
        self.assertGreater(checked, 20)

    def test_a_word_that_was_handed_on_as_a_copy_keeps_its_rivals(self):
        # The periods that come back (_marks_from) and mended places are put into copies.
        import copy
        model, tokens, rivals = self._heard(3)
        self.assertGreater(len(rivals), 3)
        copies = [copy.copy(t) for t in tokens]
        for t in copies:
            t.text = t.text.upper()
        copies.insert(2, AlignedToken(5, ".", 0.1, 0.0))
        self.assertEqual([r[0] for r in flow._rivals_by_word(copies)], [r[0] for r in rivals])

    def test_side_by_side_is_the_same_as_one_by_one(self):
        model = self._model(3)
        h, c = _mx.random.normal((2, 5, 8)), _mx.random.normal((2, 5, 8))
        pieces = _mx.array([1, 4, 4, 0, 9])
        out, h2, c2 = flow._piece_on(model, pieces, h, c)
        for n in range(5):
            alone, (h1, c1) = model.decoder(pieces[n:n + 1][None], (h[:, n:n + 1], c[:, n:n + 1]))
            for a, b in ((out[n], alone[0, 0]), (h2[:, n], h1[:, 0]), (c2[:, n], c1[:, 0])):
                self.assertLess(_mx.abs(a - b).max().item(), 0.01, n)     # (rounding)

    def test_the_best_way_is_found(self):
        # Against every way there is, for a word of one or two pieces.
        checked = 0
        for seed in range(4):
            model, _tokens, rivals = self._heard(seed)
            for ask in [r[3] for r in rivals if r[2] is None]:
                _model, sound, state, was, at_the_end = ask.__wrapped__.args
                if len(sound) <= 6:
                    want = self._by_hand(model, sound, state, at_the_end, flow._pieces_of(" bla", tuple(self.WORDS)))
                    got = ask("bla")
                    checked += got is not None
                    self.assertAlmostEqual(got or 0.0, want - was if want > -1e9 else 0.0, delta=0.1)
        self.assertGreater(checked, 3)

    @staticmethod
    def _by_hand(model, sound, state, at_the_end, pieces):
        blank = len(model.vocabulary)

        def go(at, done, predicted, h, c):
            if at >= len(sound):
                return 0.0 if done == len(pieces) and (at == len(sound) or at_the_end) else -1e10
            x = sound[at:at + 1] + predicted
            for layer in model.joint.joint_net:
                x = layer(x)
            names = (x[0, :blank + 1] - _mx.logsumexp(x[0, :blank + 1])).tolist()
            jumps = (x[0, blank + 1:] - _mx.logsumexp(x[0, blank + 1:])).tolist()
            best = -1e10
            for jump, share in enumerate(jumps):
                if jump:
                    best = max(best, names[blank] + share + go(at + jump, done, predicted, h, c))
                if done < len(pieces):
                    out, (h2, c2) = model.decoder(_mx.array([[pieces[done]]]), (h, c))
                    best = max(best, names[pieces[done]] + share
                               + go(at + jump, done + 1, model.joint.pred(out[0]), h2, c2))
            return best
        predicted, h, c = state
        return go(0, 0, predicted[0], h, c)

    def test_a_sure_model_has_none(self):
        model, features = self._model(1), _mx.random.normal((1, 60, 8), key=_mx.random.key(1)) * 3
        for part in ("weight", "bias"):
            model.joint.joint_net[-1][part] = model.joint.joint_net[-1][part] * 10_000
        with mock.patch.object(flow, "_piece_on") as asked:
            tokens = flow._tdt_greedy_decode(model, features)[0][0]
            self.assertEqual(flow._rivals_by_word(tokens), ())
        self.assertGreater(len(tokens), 5)
        asked.assert_not_called()

    def test_a_failure_costs_no_word(self):
        with mock.patch.object(flow, "_whole_words", side_effect=RuntimeError), redirect_stdout(io.StringIO()) as log:
            _model, tokens, _rivals = self._heard(2)
        self.assertGreater(len(tokens), 5)
        self.assertIn("couldn't look for what else", log.getvalue())

    def test_the_transcript_knows_the_word_they_belong_to(self):
        def token(text, start, *rivals):
            t = AlignedToken(1, text, start, 0.08)
            t.look, t.number = lambda: {7: list(rivals)}, 7
            return t
        tokens = [token(" if", 0.1), token(" you", 0.3), token(" have", 0.5), token(" a", 0.7),
                  token(" stor", 0.9, ("store", "story", -0.4)), token("e", 1.0), token(" idea", 1.2), token(".", 1.4)]
        engine = flow.ParakeetTranscriber.__new__(flow.ParakeetTranscriber)
        result = sentences_to_result(tokens_to_sentences(tokens))
        heard = engine._with_pauses(result.text, result)
        self.assertEqual(heard.look(), ((4, "store", "story", -0.4),))
        self.assertEqual(heard.split()[4], "store")
        self.assertIsNone(engine._with_pauses("Decoded again.", result).look)


if __name__ == "__main__":
    unittest.main()

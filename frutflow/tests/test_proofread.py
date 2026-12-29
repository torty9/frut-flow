"""The repair keeps your words: what the tidying model may change, and how few passes over
the text it needs for that (flow._LocalRepairer._proofread, _Proof, _misheard).

No model is loaded. The fake one below wants whatever a test tells it to, and answers
only a context that is exactly the prompt and the text so far, so a prompt cache that is
one token too long or too short shows at once.
"""

from __future__ import annotations

import random
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    import mlx.core as mx
except Exception:  # noqa: BLE001  Windows
    mx = None

NONE = frozenset()


class MisheardTests(unittest.TestCase):
    """Full: which word may take the place of the one that was written?"""

    def test_a_word_that_sounds_the_same(self):
        for a, b in (("brake", "break"), ("mail", "male"), ("levy", "levee"), ("versal", "vercel"),
                     ("patience", "patients"), ("rout", "route"), ("very", "vary"), ("of", "off")):
            self.assertTrue(flow._misheard(a, b, {"vercel"}), (a, b))

    def test_a_word_that_sounds_nearly_the_same(self):
        for a, b in (("sever", "server"), ("statue", "statute")):
            self.assertTrue(flow._misheard(a, b), (a, b))

    def test_a_long_garbled_word_becomes_the_one_it_almost_is(self):
        for a, b in (("estatuaries", "estuaries"), ("prouncing", "pouncing")):
            self.assertTrue(flow._misheard(a, b), (a, b))
        self.assertTrue(flow._misheard("cubernetes", "kubernetes", {"kubernetes"}))

    def test_code_words_and_clippings_are_not_garbled_words(self):
        for a, b in (("stat", "start"), ("numpy", "lumpy"), ("pytest", "latest"), ("vercel", "vessel"),
                     ("postgres", "posters"), ("supabase", "database"), ("supabase", "suitcase"),
                     ("mutex", "mute"), ("codec", "code"), ("regex", "reflex"), ("oauth", "oath"),
                     ("axum", "axiom"), ("xcode", "code"), ("javascript", "script"),
                     ("airpods", "airports"), ("approx", "approximate"), ("legit", "legitimate"),
                     ("collab", "collaboration"), ("repro", "reproduce"), ("struct", "strut"),
                     ("numeric", "numerical"), ("contrib", "contribute")):
            self.assertFalse(flow._misheard(a, b), (a, b))

    def test_another_wording_never(self):
        for a, b in (("which", "that"), ("occupied", "occupying"), ("somebody", "someone"),
                     ("because", "as"), ("effected", "achieved"), ("lunch", "dinner"),
                     ("house", "horses"), ("voice", "vocals"), ("improving", "improve"),
                     ("test", "tests"), ("server", "servers"), ("this", "that"), ("a", "the"),
                     ("two", "too"), ("hola", "hello"), ("versal", "vercel"),
                     ("normally", "normal"), ("real", "really")):
            self.assertFalse(flow._misheard(a, b), (a, b))

    def test_a_british_spelling_is_no_mistake(self):
        for a, b in (("realise", "realize"), ("colour", "color"), ("centre", "center"),
                     ("artefacts", "artifacts"), ("travelled", "traveled"), ("grey", "gray"),
                     ("dialogue", "dialog"), ("organisation", "organization"),
                     ("learnt", "learned"), ("spelt", "spelled")):
            self.assertFalse(flow._misheard(a, b), (a, b))

    def test_a_name_only_becomes_one_of_yours(self):
        said = "store it in the super base table"
        self.assertEqual(flow._light_merge(said, said.replace("super base", "Supabase"),
                                           {"supabase"}), "store it in the Supabase table")
        self.assertEqual(flow._light_merge(said, said.replace("super base", "Supabase"), NONE), said)

    def test_one_word_written_as_two(self):
        said = "Put the lap top in the work shop and bring me some thing to eat."
        right = "Put the laptop in the workshop and bring me something to eat."
        self.assertEqual(flow._light_merge(said, right, NONE), right)
        self.assertEqual(flow._light_merge(said, right), said)                 # Light: as before
        for said, new in (("we may be late", "we maybe late"), ("take it a part", "take it apart"),
                          ("we go every day", "we go everyday"), ("in to the room", "into the room")):
            self.assertEqual(flow._light_merge(said, new, NONE), said)

    def test_light_repairs_no_misheard_words(self):
        said = "We walked along the levy."
        self.assertEqual(flow._light_merge(said, "We walked along the levee."), said)
        self.assertEqual(flow._light_merge(said, "We walked along the levee.", NONE),
                         "We walked along the levee.")

    def test_an_ing_you_said_stays(self):
        for a, b in (("improving", "improve"), ("singing", "sing")):
            self.assertFalse(flow._light_word_ok(a, b), (a, b))
        for a, b in (("make", "making"), ("bring", "brings"), ("thing", "things")):
            self.assertTrue(flow._light_word_ok(a, b), (a, b))

    def test_no_ing_behind_to(self):
        for said, new in (("We used to swim here.", "We used to swimming here."),
                          ("Due to thing like this.", "Due to things like this.")):
            self.assertEqual(flow._light_merge(said, new), new if "Due" in new else said)

    def test_accents_are_neither_put_on_nor_off(self):
        for said, new, right in (
                ("We ate chhappan there.", "We ate chh\u0101pp\u0101n, there.", "We ate chhappan, there."),
                ("Zo\u00eb is here.", "Zoe is here.", "Zo\u00eb is here."),
                ("i saw zoe there.", "I saw Zo\u00eb there.", "I saw Zoe there."),
                ("dont do it.", "Don't do it.", "Don't do it.")):
            self.assertEqual(flow._light_merge(said, new), right)

    def test_affect_and_effect_with_their_endings(self):
        for a, b in (("effected", "affected"), ("affects", "effects"), ("excepted", "accepted"), ("insure", "ensure")):
            self.assertTrue(flow._light_word_ok(a, b), (a, b))
        self.assertEqual(flow._light_merge("The outage effected all users.", "The outage affected all users."),
                         "The outage affected all users.")

    def test_two_slips_in_three_words(self):
        self.assertEqual(flow._light_merge("Your to late.", "You're too late."), "You're too late.")
        self.assertEqual(flow._light_merge("Is it late?", "Yes, very late."), "Is it late?")


class ProofTests(unittest.TestCase):
    """The model wants another token than yours. What now?"""

    def _choose(self, says, p, new, known=NONE):
        says = re.findall(r"\s?[^|]+", says)
        again = next((j for j in range(p + 1, len(says)) if says[j] == new), None)
        return flow._Proof([*says, ""], known).choose(p, new, again)

    def test_your_wording_stays(self):
        for says, p, new in ((" which| he| bought", 0, " that"), (" that| occupied| the", 0, " occupying"),
                             (" that| occupied| the", 1, " occupying"), (" somebody| made", 0, " someone"),
                             (" could| maybe| go", 1, " go"), (" like| two| weeks", 0, " last"),
                             (" gonna| be", 0, " going"), (" can|'t| go", 0, " could"),
                             (" is| improving| it", 1, " improve"), (" five| people", 0, " four")):
            self.assertIsNone(self._choose(says, p, new), (says, new))

    def test_where_your_text_goes_on(self):
        for says, p, new, on in ((" there| team| won", 0, " their", 1), (" i| think", 0, " I", 1),
                                 (" don|t| know", 1, "'t", 2), (" follow| up| work", 1, "-up", 2),
                                 (" is| make| a", 1, " making", 2), (" home| and", 1, ",", 1),
                                 (" al|ot| of", 0, " a", 2), (" the| the| cat", 1, " cat", 3),
                                 (" home|,| and", 1, " and", 3), (" home|,| and", 1, ".", 2),
                                 (" to| cold| too", 0, " too", 1), (" stop|.| Then", 1, " then", 2)):
            self.assertEqual(self._choose(says, p, new), on, (says, new))

    def test_a_mark_that_is_there_already_is_not_put_in_again(self):
        # "At 9 a..m.", "example..com": the model spells ".m" as two tokens.
        for says, p, new in ((" 9| a|.m|.| We", 2, "."), (" example|.com| is", 1, "."),
                             (" branch|.how| do", 1, "."), (" don|'t| go", 1, "'")):
            self.assertIsNone(self._choose(says, p, new), (says, new))

    def test_a_small_word_may_be_misheard_too(self):
        self.assertEqual(self._choose(" it| of| and", 1, " off"), 2)
        self.assertIsNone(self._choose(" it| of| and", 1, " off", None))           # not for Light
        self.assertIsNone(self._choose(" which| he| bought", 0, " that"))

    def test_a_time_of_day(self):
        proof = flow._Proof([" meet", " me", " at", " ", "3", " ", "3", "0", ""], NONE)
        self.assertEqual(proof.choose(5, ":"), 6)
        self.assertTrue(proof.is_repair(5, ":", 6))                 # "at 3:30"
        self.assertIsNone(proof.choose(6, ":"))

    def test_what_may_become_a_repair_is_followed(self):
        for says, p, new in (("Your| ready", 0, "You"), (" lets| start", 0, " let"),
                             (" al|ot| of| a", 0, " a"), (" they|'re| team", 0, " their"),
                             (" the| the| meeting", 1, " meeting"), (" super| base", 0, " Sup"),
                             (" I| was| I| was| thinking", 2, " thinking"), (" stop|.| Then", 1, " then")):
            self.assertIsNotNone(self._choose(says, p, new, {"supabase"}), (says, new))

    def test_no_word_is_made_longer(self):
        # A lost end is put back where it was lost, by the speech model (_finish_words).
        self.assertIsNone(self._choose(" a| con|sp|ic|u| pul|pit", 5, "ous"))
        self.assertIsNone(self._choose(" the| cat| sat", 2, "alogue"))

    def test_nothing_is_stuck_to_a_word(self):
        for says, p, new in ((" the| word| yes", 1, ' "word'), (" the| word| yes", 1, " (word"),
                             (" home| -| and", 1, ","), (" cafe| there", 0, " caf\u00e9")):
            self.assertIsNone(self._choose(says, p, new), (says, new))

    def test_marks_lines_and_the_end_are_yours(self):
        for says, p, new in ((" free|?", 1, "."), (" home|.| And", 1, ","), (" tea|,| milk", 1, ";"),
                             (" 1|5|0", 0, " $"), (" list|.\n|Tea", 1, "."), (" tea|\n|Milk", 0, " tea\n")):
            self.assertIsNone(self._choose(says, p, new), (says, new))
        self.assertIsNone(flow._Proof([" done", ""]).choose(1, " and"))


@unittest.skipIf(mx is None, "needs mlx")
class ProofreadTests(unittest.TestCase):
    """The loop: the text is yours with only the repairs in it, in very few passes."""

    PROMPT = [7, 8, 9]

    def _run(self, text, wishes, known=NONE, wild=None):
        """(text, passes). `wishes`: {number of the word in `text`: (words it stands for,
        what the model writes instead)}. Tokens are words, or pieces of long ones.
        `wild`: (the last piece written, its place) -> the piece it wants next. Without mlx,
        for hundreds of texts."""
        ids: dict = {}
        def number(piece):
            return ids.setdefault(piece, len(ids) + 20)
        def encode(s, add_special_tokens=False):
            return [number(p) for w in re.findall(r"\s*[^\s.,?!;]+|[.,?!;]", s)
                    for p in re.findall(r"\s*'?[^']{1,9}|'", w)]
        words = re.findall(r"\s*\S+", text)
        starts = [len(encode("".join(words[:i]))) for i in range(len(words) + 1)]
        source = encode(text)
        wants = {starts[i]: (starts[i + n], encode(new)) for i, (n, new) in wishes.items()}
        test, END = self, 0

        class Model:
            passes = 0

            def __call__(self, tokens, cache=None):
                Model.passes += 1
                rows = []
                for t in tokens[0].tolist():
                    cache.append(t)
                    rows.append([float(i == self.after(cache)) for i in range(400)])
                return mx.array([rows])

            def after(self, cache):
                n = len(test.PROMPT)
                if cache[:n] != test.PROMPT[:len(cache)]:
                    return 1                                # a wrong prompt: nonsense
                at, wish = 0, []
                for t in cache[n:]:                         # where in the text are we?
                    if wish and t == wish[0]:
                        wish = wish[1:]
                        at = go_on if not wish else at
                    elif at < len(source) and t == source[at]:
                        at, wish = at + 1, []
                    elif at in wants and not wants[at][1] and t == source[wants[at][0]]:
                        at = wants[at][0] + 1               # it left something out
                    elif at in wants and wants[at][1][:1] == [t]:
                        go_on, wish = wants[at][0], wants[at][1][1:]
                        at = go_on if not wish else at
                    else:
                        return 1
                if wish:
                    return wish[0]
                if at in wants and (not cache[n:] or cache[-1] != (wants[at][1] or [0])[-1]):
                    return wants[at][1][0] if wants[at][1] else source[wants[at][0]]
                return source[at] if at < len(source) else END

        rep = flow._LocalRepairer.__new__(flow._LocalRepairer)
        rep.model, rep._cache = Model(), []
        rep._cache_mod = types.SimpleNamespace(
            trim_prompt_cache=lambda c, n: c.__delitem__(slice(len(c) - n, None)))
        rep.tokenizer = types.SimpleNamespace(
            eos_token_ids={END}, eos_token_id=END, encode=encode,
            decode=lambda t: "".join(next((p for p, i in ids.items() if i == x), "\u2047") for x in t))
        def next_tokens(tokens, n):
            Model.passes += 1
            self.assertLess(Model.passes, 12 * len(source), "it goes round in circles")
            rep._cache += tokens
            at = range(len(rep._cache) - n, len(rep._cache))
            names = {i: p for p, i in ids.items()}
            wants = [wild(names.get(rep._cache[k], ""), k - 2) for k in at]
            return [END if piece is None else number(piece) for piece in wants]
        if wild is not None:
            rep._next_tokens = next_tokens
        out = rep._proofread(list(self.PROMPT), text, known)
        self.assertEqual(rep._cache[:3], self.PROMPT)
        return out, Model.passes

    def test_an_unchanged_text_takes_one_pass(self):
        for text in ("Yes.", "We went home, and it was late.", "The pump is fine. " * 9):
            self.assertEqual(self._run(text.strip(), {}), (text.strip(), 1))

    def test_rewording_costs_nothing(self):
        text = "Somebody told me that he bought the one which costs less because it works."
        got = self._run(text, {0: (1, "Someone"), 2: (1, " us"), 5: (2, " got it"), 8: (1, " that"),
                               11: (1, " as"), 13: (1, " functions")})
        self.assertEqual(got, (text, 1))

    def test_a_repair_behind_a_refused_rewording_is_kept(self):
        out, passes = self._run("Somebody put it over their because it is late",
                                {0: (1, "Someone"), 4: (1, " there"), 5: (1, " as"), 7: (1, " was")})
        self.assertEqual((out, passes), ("Somebody put it over there because it is late", 2))

    def test_a_repair_of_several_tokens(self):
        out, passes = self._run("I think your ready for the long trip now.", {2: (1, " you're")})
        self.assertEqual(out, "I think you're ready for the long trip now.")
        self.assertLessEqual(passes, 3)
        self.assertEqual(self._run("we have alot of time", {2: (1, " a lot")})[0], "we have a lot of time")

    def test_two_repairs_side_by_side(self):
        self.assertEqual(self._run("Its to cold to go", {0: (1, "It's"), 1: (1, " too")})[0],
                         "It's too cold to go")
        self.assertEqual(self._run("I think your to late", {2: (1, " you're"), 3: (1, " too")})[0],
                         "I think you're too late")
        self.assertEqual(self._run("I think your very late", {2: (1, " you're"), 3: (1, " really")})[0],
                         "I think you're very late")

    def test_have_and_an_only_in_front_of_the_word_they_are_for(self):
        for said, wishes, out in (
                ("We should of course go", {2: (1, " have"), 3: (1, " asked")}, None),
                ("That was a crazy idea", {2: (1, " an"), 3: (1, " insane")}, None),
                ("You should of told me", {2: (1, " have")}, "You should have told me"),
                ("He could of went home", {2: (1, " have"), 3: (1, " gone")}, "He could have gone home"),
                ("I ate a apples", {2: (1, " an"), 3: (1, " apple")}, "I ate an apple")):
            self.assertEqual(self._run(said, wishes)[0], out or said)

    def test_a_long_text_is_not_read_to_its_end_for_every_edit(self):
        said = "Put it over their and then we go home because it is late and cold"
        with mock.patch.object(flow._LocalRepairer, "_DRAFT_TOKENS", 5):
            self.assertEqual(self._run(said, {3: (1, " there")}), (said.replace("their", "there"), 3))

    def test_the_first_and_the_last_word(self):
        self.assertEqual(self._run("Your late", {0: (1, "You're")})[0], "You're late")
        self.assertEqual(self._run("I will be their", {3: (1, " there")})[0], "I will be there")
        self.assertEqual(self._run("I think your", {2: (1, " you're")})[0], "I think you're")

    def test_a_stutter_goes_a_word_does_not(self):
        self.assertEqual(self._run("We saw the the big house", {3: (1, "")})[0], "We saw the big house")
        self.assertEqual(self._run("We saw the very big house", {3: (1, "")})[0], "We saw the very big house")

    def test_only_a_comma_in_front_of_a_link_costs_no_pass(self):
        self.assertEqual(self._run("We went home and it was late", {3: (0, ",")}),
                         ("We went home, and it was late", 1))
        # A pair: the first pass wants the second one, too, so another confirms both.
        self.assertEqual(self._run("That is however not true and I know it",
                                   {2: (0, ","), 3: (0, ","), 5: (0, ",")}),
                         ("That is, however, not true, and I know it", 2))

    def test_it_always_comes_to_an_end(self):
        # A comma behind every comma, a stop in the middle: nothing may keep it at one place.
        for text, passes in (("Yes we can", 2), ("Yes and so", 1)):
            self.assertEqual(self._run(text, {}, wild=lambda last, n: ","),
                             (", ".join(text.split()), passes))
        self.assertEqual(self._run("we call them call them", {}, wild=lambda last, n: None),
                         ("we call them call them", 1))
        self.assertEqual(self._run("so um uh um", {}, wild=lambda last, n: None), ("so um uh um", 1))
        pieces = [",", ".", "'t", "'", " the", " the", " a", " an", " have", " their", " um", " it",
                  "it", " its", "'s", None]
        for seed in range(150):
            text = " ".join(random.Random(seed).choices(
                ("the", "their", "um", "it", "its", "a", "dont", "have", "it.", "um,"), k=20))
            out, _passes = self._run(text, {}, wild=lambda last, n: random.Random(
                f"{seed} {last} {n % 3}").choice(pieces))
            self.assertGreaterEqual(len(out.split()), 5)

    def test_nothing_is_ever_lost_or_made_up(self):
        # Whatever the model wants, at whatever places: your words come out, in your order, with
        # nothing but the repairs in between.
        rng = random.Random(4)
        plain = ("we", "saw", "the", "small", "garden", "behind", "house", "where", "people",
                 "talked", "about", "music", "until", "midnight", "and", "nobody", "left")
        slips = {"their": "there", "alot": "a lot", "dont": "don't", "your": "you're", "peer": "pier"}
        other = ("something", "else", "wanted", "completely", "a", "new", "sentence", "of", "that")
        for _ in range(120):
            words, wishes, right = [], {}, []
            for i in range(rng.randint(1, 45)):
                if rng.random() < 0.12:
                    slip = rng.choice(list(slips))
                    words.append(slip)
                    wishes[i] = (1, slips[slip])
                    right.append(slips[slip])
                    continue
                words.append(rng.choice(plain))
                right.append(words[-1])
                if rng.random() < 0.25:                      # another wording, more, or less
                    wishes[i] = (rng.randint(0, 2), " ".join(rng.sample(other, rng.randint(1, 3))))
            wishes = {i: (min(n, len(words) - i), (" " if i else "") + new)
                      for i, (n, new) in wishes.items()}
            out, passes = self._run(" ".join(words), wishes)
            got = out.replace(",", "").split()
            said = flow._LETTERS_RE.findall(" ".join(words).replace("'", ""))
            back = " ".join(got).replace("a lot", "alot").replace("'", "").replace("there", "their") \
                .replace("youre", "your").replace("pier", "peer").split()
            self.assertEqual(back, said)
            self.assertLess(passes, 4 + 4 * len(wishes))


class FullRepairTests(unittest.TestCase):
    """The whole step, with a model that answers with a finished text (as on Windows)."""

    def _repair(self, said, answer, terms=(), **cfg):
        class Engine:
            def generate_chat(self, messages, **kw):
                self.asked = kw
                return answer
        self.engine = Engine()
        self.engine.takes_draft = cfg.pop("draft", False)
        with mock.patch.object(flow, "_get_local_repairer", return_value=self.engine), \
                mock.patch.object(flow, "distinctive_terms", return_value=list(terms)), \
                mock.patch.object(flow, "load_correction_examples", return_value={}):
            return flow.local_repair(said, {**flow.DEFAULT_CONFIG, **cfg}, {})

    def test_the_words_you_said_stay(self):
        for said, answer in (
                ("The house that occupied the corner was sold.", "The house occupying the corner was sold."),
                ("He took the one which was cheaper.", "He took the one that was cheaper."),
                ("The change was effected last year.", "The change was achieved last year."),
                ("So we could maybe go later.", "So we could go later."),
                ("I want somebody to look at it because it leaks.", "I want someone to look at it as it leaks.")):
            self.assertEqual(self._repair(said, answer), said)

    def test_misheard_words_are_repaired_beside_a_refused_rewording(self):
        self.assertEqual(
            self._repair("I want somebody to look at the levy behind they're house.",
                         "I want someone to look at the levee behind their house."),
            "I want somebody to look at the levee behind their house.")

    def test_a_long_text_gets_the_same_repairs(self):
        said = " ".join(["I want somebody to look at the levy before it rains."] * 5)
        self.assertGreater(len(flow._in_pieces(said)), 1)
        one = flow._in_pieces(said)[0]
        self.assertEqual(self._repair(one, one.replace("levy", "levee").replace("somebody", "someone")),
                         one.replace("levy", "levee"))

    def test_the_engine_is_told_to_keep_your_words_only_in_english(self):
        self._repair("we went home", "we went home", ["Vercel"], draft=True)
        self.assertEqual(self.engine.asked["keep"], (frozenset({"vercel"}),))
        self._repair("we went home", "we went home", draft=True, local_repair_strength="light")
        self.assertEqual(self.engine.asked["keep"], (None,))
        self._repair("nos fuimos a casa", "nos fuimos a casa", draft=True, language="es")
        self.assertNotIn("keep", self.engine.asked)

    def test_another_language_is_repaired_as_before(self):
        self.assertEqual(self._repair("la valla es muy alta y larga", "la vaya es muy alta y larga",
                                      language="es"), "la vaya es muy alta y larga")


if __name__ == "__main__":
    unittest.main()

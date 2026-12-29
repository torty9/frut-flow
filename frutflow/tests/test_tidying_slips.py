"""What the tidying model itself did wrong in the big test of 2026-12-28: words that were heard
right and typed wrong. No model is loaded."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402
import tests.test_proofread as proofread  # noqa: E402
import tests.test_second_look as second_look  # noqa: E402


class AnotherEnding(unittest.TestCase):
    def _look(self, text, said, **likes):
        return flow._second_look(said, text, second_look._Judge(**likes))

    def test_in_two_words_it_needs_reasons_too(self):
        # "They almost die" in a video chat: "Almost die." became "Almost died.", unweighed.
        self.assertEqual(self._look("Almost died.", "Almost die.", almost_died=4), "Almost die.")
        self.assertEqual(self._look("Try again.", "Try agains.", try_again=12), "Try again.")
        self.assertEqual(self._look("Peace.", "Peace.", piece=99), "Peace.")


class YourGrammar(unittest.TestCase):
    def _look(self, text, said, **likes):
        return flow._second_look(said, text, second_look._Judge(**likes))

    def test_an_agreement_that_was_heard_right_needs_reasons(self):
        # Heard right, typed wrong: "Dow Jones for example have the", "the pads is so good".
        for said, typed in (("The surface on the pads is so good.", "The surface on the pads are so good."),
                            ("The team have finished the work.", "The team has finished the work."),
                            ("If I was you I would go.", "If I were you I would go."),
                            ("I seen it yesterday.", "I saw it yesterday.")):
            self.assertEqual(self._look(typed, said, **{typed[:-1].replace(" ", "_"): 5}), said)
            self.assertEqual(self._look(typed, said, **{typed[:-1].replace(" ", "_"): 7}), typed)

    def test_a_plain_slip_and_a_sound_alike_need_fewer(self):
        for said, typed in (("He don't have a car.", "He doesn't have a car."), ("They was late.", "They were late."),
                            ("We has time.", "We have time."), ("It have a bug.", "It has a bug."),
                            ("Wait a hour.", "Wait an hour."), ("This apples are bad.", "These apples are bad.")):
            self.assertEqual(self._look(typed, said, **{typed[:-1].replace(" ", "_"): 3}), typed)
        # "What does he do", "if it were me": right as they are.
        self.assertEqual(self._look("What does he does?", "What does he do?", he_do=2), "What does he do?")
        self.assertEqual(self._look("If it was me I would go.", "If it were me I would go.", it_was=3),
                         "If it were me I would go.")


class SaidTwiceAndMeant(unittest.TestCase):
    def test_the_model_may_not_drop_it(self):
        for said, short in (("It was a long long day.", "It was a long day."), ("I am so so sorry.", "I am so sorry."),
                            ("She has a big big problem.", "She has a big problem."),
                            ("Now now, don't be sad.", "Now, don't be sad."),
                            ("No no that is wrong.", "No that is wrong.")):
            self.assertEqual(flow._light_merge(said, short).replace(",", ""), said.replace(",", ""))

    def test_a_stumble_goes(self):
        for said, short in (("It's money for for a drink.", "It's money for a drink."),
                            ("It's really quite quite amazing.", "It's really quite amazing."),
                            ("I want want to leave.", "I want to leave."), ("I don't don't know.", "I don't know."),
                            ("The report report is ready.", "The report is ready."),
                            ("I was thinking, I was thinking that we go.", "I was thinking that we go.")):
            self.assertEqual(flow._light_merge(said, short), short)

    @unittest.skipIf(proofread.mx is None, "needs mlx")
    def test_it_costs_no_pass(self):
        run = proofread.ProofreadTests("test_an_unchanged_text_takes_one_pass")._run
        self.assertEqual(run("It was a long long day", {4: (1, "")}), ("It was a long long day", 1))
        self.assertEqual(run("It was for for a drink", {3: (1, "")})[0], "It was for a drink")


class TheFirstLetter(unittest.TestCase):
    def test_it_stays_a_capital_when_the_first_word_goes(self):
        # "Are are you are you following that trend?" was typed as "are you are you ...".
        self.assertEqual(flow._light_merge("Are are you coming?", "are you coming?"), "Are you coming?")
        self.assertEqual(flow._light_merge("are you coming?", "are you coming?"), "are you coming?")


@unittest.skipIf(proofread.mx is None, "needs mlx")
class ANewSentence(unittest.TestCase):
    PROMPT, _run = proofread.ProofreadTests.PROMPT, proofread.ProofreadTests._run

    def test_no_comma_in_front_of_a_capital(self):
        # "this would be great And it was." was typed as "great, And it was."
        self.assertEqual(self._run("It would be great And it was", {4: (0, ",")}),
                         ("It would be great. And it was", 1))
        self.assertEqual(self._run("It would be great and it was", {4: (0, ",")}),
                         ("It would be great, and it was", 1))


if __name__ == "__main__":
    unittest.main()

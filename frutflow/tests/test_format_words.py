"""Words and amounts the text rules used to lose or change (audit, 2026-12-27).

Every input is what the speech model really writes for the sentence; "stays" means the
rules have nothing to do here."""
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "fuzzy_correct": False,
         "learn_vocab": False}


def typed(text, language="en", **context):
    with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
        return str(flow.clean(text, {**BASIC, "language": language}, context, undo=True))


class Words(unittest.TestCase):
    def stays(self, *said, language="en"):
        for s in said:
            with self.subTest(said=s):
                self.assertEqual(typed(s, language), s)

    def becomes(self, *cases, language="en"):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said, language), want)


class CountedThingsAreNoList(Words):                                       # LIST-1
    def test_how_many_is_not_which_one(self):
        self.stays(
            "We have one big truck, two small vans, and three old trailers.",
            "There is one new message, two missed calls, and three open tickets.",
            "I need 1 large pizza, 2 small salads, and 3 diet cokes.",
            "We have one paint job today and two repair jobs tomorrow and three work orders for "
            "Friday.",
            "There was one bad review, two good reviews, and three great ones.",
            "The house has several rooms: one full bathroom, two half bathrooms, and three big "
            "bedrooms.",
            "I like the red one I bought, the other two we sold, and the last three I gave away.")

    def test_numbers_inside_sentences(self):
        self.stays(
            "I had one good meeting today. There are two open questions from the client. We also "
            "need three signed copies of the contract.",
            "I bought one new laptop. It came with two free months of support. We need three more "
            "of those.",
            "One customer called. Two other customers wrote an email. Three more came by.",
            "One guy called about the house, two other guys want to see it, three more people sent "
            "an email.")

    def test_real_lists_still_are(self):
        self.becomes(
            ("There are a few things to do 1 fix the button 2 send the invoices 3 call the "
             "painters.",
             "There are a few things to do:\n1. Fix the button\n2. Send the invoices\n3. Call the "
             "painters"),
            ("Shopping list, one, milk, two, paper towels, three, light bulbs.",
             "Shopping list:\n1. Milk\n2. Paper towels\n3. Light bulbs"),
            ("We need one a new ladder two two gallons of paint three nobody wants this.",
             "We need:\n1. A new ladder\n2. Two gallons of paint\n3. Nobody wants this"))


class SentencesWithCommasAreNoList(Words):                                 # COMMA-1
    def test_a_sentence_behind_a_period(self):
        self.stays(
            "Here are my thoughts. The page is slow, old, and ugly.",
            "I don't know what to do. The car is old, broken, and ugly.",
            "There are so many things to see. Paris, Rome, and London are all great.",
            "I have a lot to do. Monday, Tuesday, and Wednesday are full.",
            "Put it on the list. Thanks, Tom, Anna, and Mike.",
            "We moved it to the following week. Tom was sick, Anna was away, and Mike was late.")

    def test_lists_behind_a_period(self):
        self.becomes(
            ("Here's what I need. Milk, eggs, and bread.",
             "Here's what I need:\n- Milk\n- Eggs\n- Bread"),
            ("Here are the rules. No shoes, no food, and no pets.",
             "Here are the rules:\n- No shoes\n- No food\n- No pets"),
            ("Here are the changes. The header is too big, the footer is broken, and the button is "
             "missing.",
             "Here are the changes:\n- The header is too big\n- The footer is broken\n- The button "
             "is missing"))


class Amounts(Words):
    def test_the_scale_belongs_to_both_numbers(self):                      # RANGE-1
        self.stays(
            "It costs four to five hundred dollars.", "It costs four or five hundred dollars.",
            "It's like four, five hundred dollars.", "It costs 4 or 5 hundred dollars.",
            "The budget is between forty and fifty thousand dollars.",
            "We expect ten to fifteen thousand people.", "It's maybe three, four million dollars.",
            "The rent is between 2 and 3 thousand.", "It costs 2 to 3 million dollars.",
            "The total is two thousand, three hundred and fifty dollars.")
        self.becomes(
            ("It costs one hundred to two hundred dollars.", "It costs $100 to $200."),
            ("It costs fifty to one hundred dollars.", "It costs $50 to $100."),
            ("We raised two to three million dollars.", "We raised $2 to $3 million."),
            ("In 2020, five hundred people came.", "In 2020, 500 people came."))

    def test_a_decimal_is_not_a_time(self):                                # TIME-1
        self.stays(
            "Multiply it by 1.25.", "Divide it by 2.54 to get inches.",
            "Increase the padding by 1.25.", "We locked in at 6.25.",
            "The loan is at 6.25 right now.", "Set the zoom at 1.25.",
            "The line height should be around 1.45.", "It weighs around two fifty.",
            "Bake it at 3.25 for an hour.", "Eggs are at 4.50.",
            "We upgraded from 1.10 to 1.13 yesterday.", "It works since 5.14.")
        self.becomes(
            ("The meeting is at 4.25.", "The meeting is at 4:25."),
            ("The train leaves at 5.50.", "The train leaves at 5:50."),
            ("I was up until 2.50.", "I was up until 2:50."),
            ("Send it by 2.30.", "Send it by 2:30."),
            ("The bus leaves at 7.42.", "The bus leaves at 7:42."),
            ("I've been up since 5.30.", "I've been up since 5:30."))

    def test_small_ones(self):                                             # SMALL-1
        self.stays("I for one am happy with it.", "It was popular in the nineteen nineties.",
                   "It was point five percent.",
                   "It costs two thousand a hundred and fifty dollars.")
        self.becomes(
            ("The briefing is at fourteen hundred hours.", "The briefing is at 1400 hours."),
            ("I live at four thirty Maple Avenue.", "I live at 430 Maple Avenue."),
            ("It's at 5 p.m., sorry, 6.", "It's at 6 p.m."),
            ("We should hire two people. Scratch that. Three people.",
             "We should hire three people."))


class SaidTwice(Words):                                                    # REPEAT-1
    def test_idioms_and_ends_of_clauses(self):
        self.stays(
            "I'd like to meet face to face to discuss the contract.",
            "Can you test this end to end to make sure it works?",
            "We check in from time to time to see how it's going.",
            "Let's do meetings back to back to back.",
            "Pass a pointer to a pointer to the struct.",
            "That's what it comes down to, to be honest.", "I got an A, a B, and a C.")

    def test_slips_of_the_tongue(self):
        self.becomes(
            ("I want to I want to go home.", "I want to go home."),
            ("So we need to, we need to move the date.", "So we need to move the date."),
            ("I was in the the kitchen.", "I was in the kitchen."),
            ("I want to, to go home.", "I want to go home."))


class NamesOfTwoWords(Words):                                              # NAME-1
    def test_half_a_name_is_not_corrected(self):
        self.stays("We're flying to San Diego, no, Dallas.", "I'm from New York, actually, Brooklyn.",
                   "Send it to Sarah Miller, sorry, Dave.", "We use Google Drive, sorry, Dropbox.")

    def test_a_name_behind_the_first_word(self):
        self.becomes(("Tell Mark, I mean Mike, that the call moved.",
                      "Tell Mike that the call moved."),
                     ("Call Mark, sorry, Mike.", "Call Mike."))


class SignsAsThings(Words):
    def test_the_noun_period(self):                                        # PERIOD-1
        self.stays(
            "What is the payback period?", "You can cancel within a 30-day period.",
            "It's only available for a limited period.", "Sales went up over a six-week period.",
            "We'll measure it over a 12-month period and then decide.",
            "We're still in the billing period.", "It lived in the Jurassic period.",
            "I'm not going, period!")

    def test_the_command_period(self):
        self.becomes(
            ("I will be there tomorrow period.", "I will be there tomorrow."),
            ("We're done with the trial, period.", "We're done with the trial."),
            ("I'm busy period.", "I'm busy."), ("That's final period.", "That's final."),
            ("I like it period but it's too expensive period.", "I like it. But it's too expensive."))

    def test_talking_about_signs(self):                                    # SPOKEN-1
        self.stays(
            "How many open quotes do we have this week? We need to close quotes by Friday.",
            "Use a double dash before the flag.", "Remove the trailing comma.",
            "Please don't use the long dash in my emails.", "Give me the emails comma separated.",
            "Export it as comma-separated values.",
            "Make sure there is no trailing new line at the end of the file.",
            "Repeat this for every n in the list.",
            "There is a big question mark over the deal.", "We have a brand new line of drinks.",
            "What hashtag should we use for the launch?", "We need a catchy hashtag.",
            "I want to underscore that this is important.", "I have to dash, see you later.")
        self.becomes(
            ("The color is blue dash not green.", "The color is blue - not green."),
            ("Tell her open quote I'll be late close quote.", "Tell her \"I'll be late\"."),
            ("It's too long comma cut it.", "It's too long, cut it."),
            ("Milk new line eggs new line bread.", "Milk\nEggs\nBread"))


class OrdersToTheReader(Words):                                            # UNDO-1
    def test_an_instruction_is_typed(self):
        self.stays("The header looks wrong. Undo that.",
                   "I ordered the wrong one. Cancel that, please.",
                   "Delete that. Then add a new line.",
                   "Okay, delete that. And then deploy it.")

    def test_taking_back_your_own_words(self):
        self.becomes(("Buy milk. Call Ann. No wait, delete that.", "Buy milk."),
                     ("Send it on Friday. Scratch that. Send it on Monday.", "Send it on Monday."),
                     ("Delete that.", ""), ("Okay, delete that.", ""))


class OtherLanguages(Words):
    def test_spanish_nouns(self):                                          # ES-1
        self.stays("El tren sale a las tres en punto.", "Lo quiero y punto.", "Tengo dos puntos.",
                   "Quita la última coma.", language="es")

    def test_automatic_leaves_other_languages_alone(self):                 # LANG-1
        self.stays("Wir treffen uns um 3 Uhr.", "Eu quero um café e um pão.",
                   "Mario e Anna vengono domani.", language="auto")
        self.becomes(("Um, call me tomorrow.", "Call me tomorrow."), language="auto")


@unittest.skipUnless(flow.FUZZY_AVAILABLE, "needs jellyfish and rapidfuzz")
class VocabularyLeavesWordsAlone(unittest.TestCase):                       # FUZZY-1
    def test_everyday_words_and_known_names(self):
        words = frozenset("march russia send me an we meet in he flew to deploy it".split())
        with mock.patch.object(flow, "_ENGLISH_WORDS", words), \
                mock.patch.object(flow, "_ENGLISH_PROPER_NOUNS", frozenset(("march", "russia"))):
            for s in ("Send me an email.", "We meet in March.", "He flew to Russia."):
                self.assertEqual(flow.fuzzy_correct_text(s, ["Emil", "Marc", "Rosa"]), s)
            self.assertEqual(flow.fuzzy_correct_text("Deploy it to Versal.", ["Vercel"]),
                             "Deploy it to Vercel.")


class Speed(unittest.TestCase):                                            # SPEED-1
    def test_plain_text_and_a_row_of_ums(self):
        plain = "So we talked about the plan for the week and nobody had anything to add. " * 28
        for text, limit in ((plain, 0.03), ("um, " * 500, 0.1)):       # (6 ms alone, twice that beside other suites)
            best = 9.0
            for _ in range(5):
                start = time.perf_counter()
                typed(text)
                best = min(best, time.perf_counter() - start)
            self.assertLess(best, limit)


class YourOwnUndoPhrases(unittest.TestCase):
    """"Delete that." behind a sentence may be meant for whoever reads it. A phrase you added to
    undo_phrases yourself is meant for früt Flow."""

    def test_they_take_back_the_sentence_before(self):
        cfg = {**flow.DEFAULT_CONFIG,
               "undo_phrases": flow.DEFAULT_CONFIG["undo_phrases"] + ["Strike that", "vergiss das"]}
        for said, kept in (
                ("Let's meet at five. Strike that. Let's meet at six.", ("Let's meet at six.", 0)),
                ("Wir treffen uns um fünf. Vergiss das.", ("", 0)),
                ("Strike that.", ("", 1)),
                ("If it rains, strike that.", ("If it rains, strike that.", 0)),
                ("The header looks wrong. Undo that.", ("The header looks wrong. Undo that.", 0)),
                ("The header looks wrong. Scratch that.", ("", 0))):
            self.assertEqual(flow.apply_undo(said, cfg), kept, said)


if __name__ == "__main__":
    unittest.main()

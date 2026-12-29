"""Everyday sentences that the rules for spoken numbers and for code once spoiled, or that two of
them spoiled together. A price is only written where nothing else can be meant."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow  # noqa: E402


def typed(said):
    return flow.tidy_numbers(flow.basic_cleanup(said))


class AttackedTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(flow, "_dollars_at_home", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)

    def _becomes(self, *pairs):
        for said, want in pairs:
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)
                self.assertEqual(typed(want), want)               # twice changes nothing

    def _stays(self, *texts):
        self._becomes(*[(t, t) for t in texts])

    def test_a_whole_bill_or_a_part_of_it(self):
        self._stays("Dinner was one eighty for the two of us.", "Dinner cost two forty and nobody was full.",
                    "I paid one eighty for dinner.", "Gas was one ninety for the whole trip.",
                    "Milk costs us two forty a month.", "The burgers were two eighty for the party.",
                    "Our cost per lead is one eighty right now.", "The price per case is two forty.",
                    "The pro plan is one ninety nine a month.", "Our gym membership is three ninety nine a year.",
                    "The champagne is two fifty a bottle.", "She charges one fifty a page.",
                    "Gas was twelve fifty yesterday on the new well.", "The coffee was at one eighty when I poured it.")
        self._becomes(("The latte was six seventy five.", "The latte was $6.75."),
                      ("Water is two fifty a bottle.", "Water is $2.50 a bottle."),
                      ("Netflix is seventeen ninety nine a month.", "Netflix is $17.99 a month."),
                      ("Gas is back up to three twenty nine.", "Gas is back up to $3.29."))

    def test_somewhere_between_the_two(self):
        self._stays("She charges fifty sixty an hour.", "They paid him twenty thirty an hour.",
                    "He makes twenty twenty five an hour.", "My truck gets fifteen forty a gallon.",
                    "It has one sixty a can.")
        self._becomes(("I make twenty two fifty an hour.", "I make $22.50 an hour."))

    def test_what_costs_hundreds(self):
        self._stays("The burger was $8.50, which is $10 less than the steak.", "My rent is $45.50 more than last year.",
                    "The rent on my storage unit is eighty nine fifty.", "The rent for the tables was $85.50.",
                    "I found a laptop at Costco. It was twelve ninety nine plus tax.")
        self._becomes(("My rent is fifteen fifty.", "My rent is $1,550."),
                      ("The rent for our apartment is nineteen fifty.", "The rent for our apartment is $1,950."))

    def test_numbers_that_are_something_else(self):
        self._stays("It was twenty four seven when I left the game.", "It was 24-7 and then they scored twice.",
                    "Two three four, five six seven, eight nine ten.", "A class of thirteen fourteen kids.",
                    "I finished the race in ten sixty four.", "The score ended in three two two for us.",
                    "We are going up one fifty until the end of the year.", "I ordered eleven fifty series cards.")
        self._becomes(("Gas was $3.15 when I stopped.", "Gas was $3.15 when I stopped."),
                      ("My card ends in one two three four.", "My card ends in 1234."),
                      ("I feel like I work twenty four seven.", "I feel like I work 24/7."))

    def test_words_from_code_in_ordinary_talk(self):
        self._stays("Let's make it a sync with the design team.", "Can we make it a sync instead of an email?",
                    "I asked GPT 3 questions and it got one wrong.", "I need to return Nan her casserole dish.",
                    "Meet us at the San Diego Zoo stand by the gate.", "Give it a try catch you later.",
                    "We should show this on click and hide it on blur.", "Open that on click, not on hover.",
                    "Move your cursor to Claude and paste it.", "User_ID is the first column.",
                    "The use state of the machine is unknown.", "Can you use slash review the new form?")
        self._becomes(("Is GPT 5 better than Claude?", "Is GPT-5 better than Claude?"),
                      ("Use a try catch and show a toast.", "Use a try-catch and show a toast."),
                      ("Then type slash clear.", "Then type /clear."))

    def test_a_dash_between_words(self):
        for said in ("I told Claude about the plan dash b is the backup.", "Claude has three plans dash C is the best one.",
                     "And dash dash wait for it, he said yes.", "I love this dash dash seriously.",
                     "I like it with dash dash cheese on top.", "The install dash dash Tuesday I think.",
                     "There's a package called gold dash best for families."):
            with self.subTest(said=said):
                self.assertNotRegex(typed(said), r"--\w|(?<!\w)-\w|\w-\w")
        self._becomes(("Don't use dash dash force.", "Don't use --force."),
                      ("Start it with dash dash port 8080.", "Start it with --port 8080."),
                      ("Look in tilde slash dot ssh slash config.", "Look in ~/.ssh/config."))

    def test_both_kinds_in_one_text(self):
        self._becomes(
            ("It is on port three thousand or five thousand.", "It is on port 3000 or 5000."),
            ("Run it with dash dash port three thousand.", "Run it with --port 3000."),
            ("The cart on localhost three thousand slash cart says the average order was thirty six fifty.",
             "The cart on localhost:3000/cart says the average order was $36.50."),
            ("I get a four oh four error on slash api slash orders, call me at five one two, five five five, oh one two three.",
             "I get a 404 error on /api/orders, call me at 512-555-0123."))

    def test_a_site_taught_as_a_word_stays_a_site_in_an_address(self):
        with mock.patch.object(flow, "load_corrections", return_value={"claude.ai": "Claude", "fruit.energy": "frut.energy"}):
            self.assertEqual(flow.apply_corrections("Open https://claude.ai/new, mail a@claude.ai or support@fruit.energy."),
                             "Open https://claude.ai/new, mail a@claude.ai or support@frut.energy.")

    def test_another_page_teaches_nothing(self):
        for was, now in (("acme.com/blog", "acme.com/blogs"), ("acme.com/api/v1", "acme.com/api/v2"),
                         ("acme.com/2025", "acme.com/2026")):
            with self.subTest(was=was):
                self.assertEqual(flow._addresses_put_right(f"Go to {was} today.", f"Go to {now} today."), [])
        self.assertEqual(flow._addresses_put_right("Go to fruit.energy/fruit flow today.", "Go to frut.energy/frutflow today."),
                         [("fruit.energy", "frut.energy"), ("fruit.energy/fruit flow", "frut.energy/frutflow")])

    def test_only_a_word_gives_way_to_the_site_on_the_screen(self):
        with mock.patch.object(flow, "load_corrections", return_value={}):
            self.assertEqual(flow._sites_as_they_are("Mail support@fruit.energy.", ["frut.energy"]), "Mail support@frut.energy.")
            self.assertEqual(flow._sites_as_they_are("Mail support@frut.energy.", ["fruit.energy"]), "Mail support@frut.energy.")


if __name__ == "__main__":
    unittest.main()

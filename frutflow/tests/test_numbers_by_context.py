"""Numbers whose kind only the words around them tell: a price, a year, a road, an oven, a phone number.
Most inputs are what the speech model wrote, or what the app typed, when somebody said the sentence."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class Shapes(unittest.TestCase):
    def setUp(self):
        at_home = mock.patch.object(flow, "_dollars_at_home", lambda: True)
        at_home.start()
        self.addCleanup(at_home.stop)

    def _typed(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow.tidy_numbers(said), typed)
                self.assertEqual(flow.tidy_numbers(typed), typed)       # twice changes nothing

    def _same(self, *texts):
        self._typed(*((t, t) for t in texts))


class PriceTests(Shapes):
    def test_dollars_and_cents(self):
        self._typed(("The average order was thirty-six fifty.", "The average order was $36.50."),
                    ("The average order was 36.50.", "The average order was $36.50."),
                    ("Coffee is up to five seventy five at that place.", "Coffee is up to $5.75 at that place."),
                    ("Coffee was 3.50 today.", "Coffee was $3.50 today."),
                    ("Lunch was fourteen seventy five and coffee was four fifty.",
                     "Lunch was $14.75 and coffee was $4.50."),
                    ("Gas went from two ninety nine to three forty nine.", "Gas went from $2.99 to $3.49."),
                    ("Gas is three nineteen a gallon.", "Gas is $3.19 a gallon."),
                    ("at 3.50 a gallon", "at $3.50 a gallon"),
                    ("He makes twenty two fifty an hour.", "He makes $22.50 an hour."),
                    ("It was twelve ninety nine plus tax.", "It was $12.99 plus tax."),
                    ("I paid eighteen seventy five for lunch.", "I paid $18.75 for lunch."),
                    ("The total came to one twenty three fifty with tax.", "The total came to $123.50 with tax."),
                    ("We sent the invoice. The total was 48.50 and it's still open.",
                     "We sent the invoice. The total was $48.50 and it's still open."))

    def test_a_series_is_written_alike(self):
        self._typed(("Gas was two ninety nine last week, three oh nine on Monday, and three nineteen today.",
                     "Gas was $2.99 last week, $3.09 on Monday, and $3.19 today."),
                    ("We sold twelve forty cans on Monday, eleven sixty on Tuesday.",
                     "We sold 1,240 cans on Monday, 1,160 on Tuesday."),
                    ("Rent was nineteen fifty in May, twenty fifty in June.", "Rent was $1,950 in May, $2,050 in June."),
                    ("Coffee is four fifty and I'm there at three fifteen.", "Coffee is $4.50 and I'm there at 3:15."),
                    ("The invoice was 48.50, so please refund the 48.50.",
                     "The invoice was $48.50, so please refund the $48.50."))
        self._same("It cost $48.50 and is 48.50 inches wide.")

    def test_left_open(self):
        # A price, but $12.50 or $1,250? A time? Neither? Then it stays as it was said.
        self._same("I paid twelve fifty for the bike.", "The invoice is for twelve eighty.", "The flight was four fifty.",
                   "Lunch was twelve fifty.", "Coffee is nine thirty with Sam.", "My lawyer charges four fifty an hour.",
                   "The camera was eleven ninety nine plus tax.", "The machine makes twelve fifty an hour.",
                   "The gas came in at twelve fifty a day.", "It cost forty fifty people their jobs.",
                   "It cost me ten fifteen minutes.", "It's one fifty a slice, that's a lot of calories.",
                   "Health insurance is four ninety five a month.", "Around 4:30 the beer was gone.",
                   "The price went from 6 to 7.30.", "The total was 48.50 inches.", "We measured it and the total was 48.50.",
                   "The angle came to 48.50.", "We paid 3.25 in interest.", "The price is 1.25 million.", "I paid 12.50 euros.")

    def test_what_costs_hundreds(self):
        self._typed(("My rent is fifteen fifty a month.", "My rent is $1,550 a month."),
                    ("The mortgage payment is 22.40.", "The mortgage payment is $2,240."),
                    ("I pay $9.50 in rent.", "I pay $950 in rent."),
                    ("The laptop was $13.49 at Best Buy.", "The laptop was $1,349 at Best Buy."),
                    ("The invoice comes to $12.80, which is 150 more than we agreed.",
                     "The invoice comes to $1,280, which is 150 more than we agreed."))
        self._same("The rent is $12.50 a square foot.", "The laptop case was $13.49.", "The iPhone is $14.99 a month.",
                   "The mortgage rate is six twenty five.", "Rent was up two fifty.",
                   "The invoice is $12.80, which is $1.50 more than we agreed.", "It's $12.80, which is 150 more steps.")

    def test_a_dollar_twenty_five(self):
        self._typed(("The box is a dollar twenty five.", "The box is $1.25."),
                    ("She charges a dollar fifty a page.", "She charges $1.50 a page."),
                    ("It's three dollars fifty for the small one.", "It's $3.50 for the small one."),
                    ("A dollar oh five with tax.", "$1.05 with tax."),
                    ("He owes me a hundred and twenty five dollars and thirty cents.", "He owes me $125.30."))
        self._typed(("It cost a dollar ten years ago.", "It cost a dollar 10 years ago."),
                    ("I gave him a dollar fifty times.", "I gave him a dollar 50 times."))
        self._same("One dollar and five people.", "A dollar a day.")

    def test_where_nobody_pays_in_dollars(self):
        with mock.patch.object(flow, "_dollars_at_home", lambda: False):
            self._same("The average order was thirty-six fifty.", "Coffee was 3.50 today.", "My rent is fifteen fifty.")
        self._same("It was £20 and I paid 12.50 of it.")


class YearTests(Shapes):
    def test_every_century(self):
        self._typed(("In the summer of seventeen eighty-seven, 55 men met.", "In the summer of 1787, 55 men met."),
                    ("In the summer of seventeen eighty seven fifty five men met.", "In the summer of 1787, 55 men met."),
                    ("In fourteen ninety two Columbus crossed the Atlantic.", "In 1492 Columbus crossed the Atlantic."),
                    ("In ten sixty six, William invaded England.", "In 1066, William invaded England."),
                    ("The Magna Carta was signed in twelve fifteen.", "The Magna Carta was signed in 1215."),
                    ("In thirteen forty eight the plague hit Europe.", "In 1348 the plague hit Europe."),
                    ("The class of two thousand and nine.", "The class of 2009."),
                    ("I drive a two thousand and twelve Honda.", "I drive a 2012 Honda."))
        self._same("I'll be there in fifteen twenty.", "He came in ten fifteen.", "I clocked in eleven thirty.",
                   "In ten twenty years nobody will care.", "A total of seventeen eighty seven.",
                   "The class of ten fifteen kids was loud.")

    def test_from_one_to_another(self):
        self._typed(("It doubled between nineteen ninety and twenty twenty.", "It doubled between 1990 and 2020."),
                    ("The Civil War was from eighteen sixty one to eighteen sixty five.",
                     "The Civil War was from 1861 to 1865."),
                    ("From nineteen ninety to two thousand and five we lived there.", "From 1990 to 2005 we lived there."))
        self._typed(("From ten thirty to eleven fifteen I'm busy.", "From 10:30 to 11:15 I'm busy."))
        self._same("Raise it from seventeen fifty to nineteen fifty.", "We went from twelve fifty to thirteen seventy five.")

    def test_decades(self):
        self._typed(("They married in the nineteen fifties.", "They married in the 1950s."),
                    ("It was popular in the nineteen nineties.", "It was popular in the 1990s."),
                    ("In the late eighteen hundreds oil was found.", "In the late 1800s oil was found."),
                    ("Back in the two thousands everybody had an iPod.", "Back in the 2000s everybody had an iPod."))
        self._same("In the eighteen fifties and sixties whaling was big.", "I have nineteen twenties in my wallet.", "He's in his twenties.", "The seventies were better.",
                   "I have fifteen hundreds and ten twenties.")


class PlaceTests(Shapes):
    def test_roads(self):
        self._typed(("Take a left on Two Oh Six. Go down Two Oh Six till you get to the light.",
                     "Take a left on 206. Go down 206 till you get to the light."),
                    ("Turn right on six twenty.", "Turn right on 620."), ("Get on the four oh five.", "Get on the 405."))
        self._typed(("Turn right at two fifteen.", "Turn right at 2:15."), ("Get off at two oh five.", "Get off at 2:05."))
        self._same("Prices went down two fifty.", "We're down two oh at the half.", "Turn it on two fifteen to be safe.",
                   "He turned left on two wheels.", "I got on two or three times.")

    def test_houses(self):
        self._typed(("Ship it to two four one eight Barton Hills Drive.", "Ship it to 2418 Barton Hills Drive."),
                    ("It's at 2 4 1 8 Barton Hills Drive.", "It's at 2418 Barton Hills Drive."),
                    ("It's at five thousand Burnet Road.", "It's at 5000 Burnet Road."))

    def test_ovens_and_scales(self):
        self._typed(("Bake it at three fifty for forty five minutes.", "Bake it at 350 for 45 minutes."),
                    ("Heat the oven to four twenty five.", "Heat the oven to 425."),
                    ("I weigh one ninety five.", "I weigh 195."))
        self._same("Take it out of the oven at three fifty.", "Put it in the oven at three fifteen.",
                   "Bake at four thirty.", "She weighed seven eleven at birth.")

    def test_what_was_sold(self):
        self._typed(("We sold twelve forty cans in the first week.", "We sold 1,240 cans in the first week."),
                    ("We sold 12 forty cans in the first week.", "We sold 1,240 cans in the first week."))
        self._same("We sold ten fifteen cans.", "We sold twelve twenty ounce cans.", "They shipped twelve twelve packs.",
                   "We made eleven thirty reservations.", "He printed eleven fifty times.")


class DigitTests(Shapes):
    def test_phone_numbers(self):
        self._typed(("Put five one two - five five five - 0147 on the label.", "Put 512-555-0147 on the label."),
                    ("My number is five one two. Five five five. Zero one four seven.", "My number is 512-555-0147."),
                    ("My number is 512 555 0147.", "My number is 512-555-0147."),
                    ("My cell is four one five triple five oh one double two.", "My cell is 415-555-0122."),
                    ("Call one eight hundred five five five oh one four seven.", "Call 1-800-555-0147."),
                    ("Call plus one five one two five five five oh one four seven.", "Call +1 512-555-0147."),
                    ("Call extension two three.", "Call extension 23."), ("Call nine one one.", "Call 911."))
        self._same("The sizes are 256, 512, 1024.", "Text the numbers 200, 300, 4000 to Bob.",
                   "We need two four or five of them.", "The order number is 5125550147.",
                   "One two three four five six seven eight nine ten", "After nine eleven everything changed.")
        self._typed(("Text five five nine one one.", "Text 55911."))

    def test_codes(self):
        self._typed(("My order number is eighty eight two thirteen.", "My order number is 88213."),
                    ("Order eight eight two one three never showed up.", "Order 88213 never showed up."),
                    ("My confirmation number is four seven double nine two.", "My confirmation number is 47992."),
                    ("The last four digits are one two three four.", "The last four digits are 1234."),
                    ("The code is 4 7 1 9.", "The code is 4719."),
                    ("Use code twenty twenty seven at checkout.", "Use code 2027 at checkout."),
                    ("I got a four oh four error.", "I got a 404 error."),
                    ("We're open twenty four seven.", "We're open 24/7."), ("We're open 24-7.", "We're open 24/7."))
        self._same("Order 8821 three times came back.", "I called extension 0147 two times.",
                   "The code two people wrote is broken.", "The code took ten fifteen minutes.",
                   "He hit a double two times.", "The Eagles won 24-7.", "They won twenty four seven.")


class TimeAndMeasureTests(Shapes):
    def test_from_when_to_when(self):
        self._typed(("The meeting is ten thirty to eleven fifteen.", "The meeting is 10:30 to 11:15."),
                    ("Class is 115 to 245 on Tuesdays.", "Class is 1:15 to 2:45 on Tuesdays."),
                    ("Can we do 3.15 or 3.30?", "Can we do 3:15 or 3:30?"))
        self._same("They won the game 115 to 130.", "The final was 115 to 130 on Sunday.", "Can you do two fifty?",
                   "Could we do two fifteen for both?", "Can we do 2.15 per unit?")

    def test_one_point_five(self):
        self._typed(("The board is one point five inches thick.", "The board is 1.5 inches thick."),
                    ("That's one point five times as much.", "That's 1.5 times as much."),
                    ("It went from eight point four million to eleven million.", "It went from 8.4 million to 11 million."),
                    ("It rose from two point five to four percent.", "It rose from 2.5 to 4%."),
                    ("We raised two point five to three million dollars.", "We raised $2.5 to $3 million."))
        self._same("At one point five inches of snow fell.", "I made one point two hours ago.",
                   "At one point two or three people left.", "At one point two people left.")


if __name__ == "__main__":
    unittest.main()

"""Numbers, times, dates, codes and addresses the way the speech model writes them when it leaves
them as words, or gets them half right. Every input is what it really wrote for the sentence."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class Shapes(unittest.TestCase):
    def _typed(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow.tidy_numbers(said), typed)
                self.assertEqual(flow.tidy_numbers(typed), typed)       # twice changes nothing

    def _same(self, *texts):
        self._typed(*((t, t) for t in texts))


class AmountTests(Shapes):
    def test_euros(self):
        self._typed(("Transfer two hundred and fifty Euros to the landlord.", "Transfer €250 to the landlord."),
                    ("I have a fifty euro note.", "I have a €50 note."),
                    ("It costs three euros and fifty cents.", "It costs €3.50."))
        self._same("It costs one euro.", "He paid in euros.", "The euro fell again.")

    def test_a_half_more(self):
        self._typed(("It's worth about two and a half million dollars.", "It's worth about $2.5 million."),
                    ("About one and a half million people came.", "About 1.5 million people came."))
        self._same("We waited two and a half hours.", "A million and a half people came.")

    def test_a_point_on_both_sides(self):
        self._typed(("Revenue is up from one point four to one point nine million.",
                     "Revenue is up from 1.4 to 1.9 million."),
                    ("Conversion went from two point one to three point four percent.",
                     "Conversion went from 2.1 to 3.4%."))
        self._same("Scale it from one point one five to one point three zero.",
                   "At one point two or three people left.")

    def test_a_year_or_an_amount(self):
        self._typed(("The twenty twenty six budget is done.", "The 2026 budget is done."),
                    ("He turned twenty one in twenty twenty one.", "He turned 21 in 2021."))
        self._same("We bought twenty twenty six packs of soda.", "I paid twenty twenty five for it.",
                   "One in ten people.")

    def test_a_dollar_behind_a_hyphen(self):
        self._typed(("Give him a five-dollar tip.", "Give him a $5 tip."),
                    ("A twenty-dollar bill.", "A $20 bill."))
        self._same("A million-dollar question.", "A hundred-dollar bill.")

    def test_percent(self):
        self._typed(("The result was a 34 percent increase.", "The result was a 34% increase."),
                    ("I'm ninety nine per cent sure.", "I'm 99% sure."),
                    ("I'm not a hundred percent sure.", "I'm not 100% sure."))
        self._same("Interest rates fell by half a percent.", "Thirty-five percent is a lot.")

    def test_a_limit_is_a_number(self):
        self._typed(("Keep it under a hundred words.", "Keep it under 100 words."),
                    ("Your first hundred users will teach you a lot.", "Your first 100 users will teach you a lot."),
                    ("Over a thousand people signed up.", "Over 1,000 people signed up."))
        self._same("I told you a hundred times.", "It's better than a thousand words.", "We have a thousand followers.", "A few hundred people came.",
                   "Over a million people came.", "She has a hundred things to do.")

    def test_pounds_of_weight(self):
        self._typed(("I can bench £200.", "I can bench 200 pounds."),
                    ("We got £3,900. He gives $50 for every £100 we collect.",
                     "We got 3,900 pounds. He gives $50 for every 100 pounds we collect."))
        self._same("The flight was £300.", "It costs £1.5 million.")

    def test_below_zero(self):
        self._typed(("The temperature dropped to minus four overnight.", "The temperature dropped to -4 overnight."),
                    ("It's minus ten degrees in Chicago.", "It's -10 degrees in Chicago."),
                    ("It was negative five this morning.", "It was -5 this morning."))
        self._same("Ten minus four is six.", "It's minus the tax.", "Plus or minus 5%.",
                   "I tested negative two times.", "It was negative two times in a row.")

    def test_alike_on_both_sides(self):
        self._same("A table for two, not ten.", "We did three things instead of twelve.",
                   "He's five foot eleven.", "She's five feet eleven inches tall.")
        self._typed(("We need six chairs instead of twenty five.", "We need six chairs instead of 25."),
                    ("On a scale of one to ten, how bad is it?", "On a scale of 1 to 10, how bad is it?"),
                    ("a satisfaction score from one to five", "a satisfaction score from 1 to 5"))
        self._typed(("The kids are five, eight, and eleven.", "The kids are five, eight, and eleven."),
                    ("The kids are ten, twelve, and thirteen.", "The kids are 10, 12, and 13."))
        self._same("The rate went from two to three.", "We scored three to two.", "Pick a number from one to nine.")


    def test_two_numbers_that_are_one(self):
        self._typed(("It's an eighty twenty split.", "It's an 80/20 split."),
                    ("He offered me one twenty K.", "He offered me 120K."),
                    ("I maxed out my four oh one K.", "I maxed out my 401K."),
                    ("Export it in ten eighty P.", "Export it in 1080p."),
                    ("My blood pressure is one twenty over eighty.", "My blood pressure is 120 over 80."))
        self._same("I ran five ten K races.", "It's fifty fifty.", "We're four fifty over budget.",
                   "The meeting is at ten eighty p.m.")


class UnitTests(Shapes):
    def test_a_measure_in_front_of_a_thing(self):
        self._typed(("Can you build me a sixteen week plan?", "Can you build me a 16-week plan?"),
                    ("I need a 500 gigabyte drive.", "I need a 500-gigabyte drive."),
                    ("It has a 2.8 star rating.", "It has a 2.8-star rating."),
                    ("Add a one second delay.", "Add a one-second delay."),
                    ("The 30 day trial ends soon.", "The 30-day trial ends soon."),
                    ("We took a ten-minute break.", "We took a 10-minute break."))
        self._same("The two car seats are red.", "I need 2 page numbers.", "I have two story ideas.",
                   "We have 3 day passes left.", "Wait one second please.", "One day people will laugh about it.",
                   "The two second graders sat down.", "It's a thirty-second spot.", "The thirty-second floor.",
                   "He's 6 foot tall.", "The order is a two three day wait.", "Set 30-60-90 day goals.")

    def test_ages(self):
        self._typed(("A ten year old could do this.", "A 10-year-old could do this."),
                    ("so that a twelve-year-old would understand", "so that a 12-year-old would understand"),
                    ("My three year old loves it.", "My three-year-old loves it."),
                    ("My 34 year-old sister.", "My 34-year-old sister."),
                    ("a 48-hour old backup", "a 48-hour-old backup"))
        self._typed(("I have two four year olds at home.", "I have two four-year-olds at home."))
        self._same("He is 12 years old.", "The model is a two three year old car.")


class TimeTests(Shapes):
    def test_what_goes_with_a_time(self):
        self._typed(("My shift is from 8 to 4.30.", "My shift is from 8 to 4:30."),
                    ("The meeting got pushed to 2.15.", "The meeting got pushed to 2:15."),
                    ("Can you move it back to two fifteen?", "Can you move it back to 2:15?"),
                    ("Let's do 3.30 instead.", "Let's do 3:30 instead."),
                    ("How about four fifteen?", "How about 4:15?"),
                    ("Does five thirty work for you?", "Does 5:30 work for you?"),
                    ("Set an alarm for 545 AM.", "Set an alarm for 5:45 AM."),
                    ("Turn off eightam alarm.", "Turn off 8am alarm."),
                    ("The train leaves at six o five.", "The train leaves at 6:05."),
                    ("Book the room from 115 to 245 on Thursday.", "Book the room from 1:15 to 2:45 on Thursday."),
                    ("He moved the stand-up to 945.", "He moved the stand-up to 9:45."))
        self._same("We moved to 3.10 last month.", "The price moved to 2.15.", "How about two fifty?",
                   "Let's do 1.15 times that.", "How about three thirty an hour?", "Does two fifty work for you?",
                   "The slider moved to 0.45.", "Let's do 1.15 for the line height.", "We grew from 115 to 245 on Thursday.",
                   "We moved the limit to 945.", "Move the box to 330 Main Street.", "He has 130 am I right?", "Tune to 1010 AM radio.",
                   "Three thirty works.", "at five o'clock")

    def test_the_correction_with_a_hyphen(self):
        self.assertEqual(flow._resolve_corrections("Be there at six, no, six-thirty."), "Be there at six-thirty.")


class DateTests(Shapes):
    def test_the_day_of_a_named_month(self):
        self._typed(("We leave on the twenty third of June.", "We leave on the 23rd of June."),
                    ("Her birthday is the ninth of November.", "Her birthday is the 9th of November."),
                    ("On the third of March we closed the books.", "On the 3rd of March we closed the books."))
        self._same("The Fourth of July party is at our place.", "We barbecue on the fourth of July.",
                   "the fifth of March", "The first of many mistakes.", "The first week of May is busy.",
                   "A third of March was rainy.")

    def test_the_day_behind_a_weekday(self):
        self._typed(("Let's meet on Monday the twelfth.", "Let's meet on Monday the 12th."),
                    ("Tuesday the fourteenth works better for me.", "Tuesday the 14th works better for me."),
                    ("Can we push it to the eighteenth?", "Can we push it to the 18th?"),
                    ("We fly out on the twelfth and come back on the nineteenth.",
                     "We fly out on the 12th and come back on the 19th."))
        self._same("On Friday the thirteenth floor was closed.", "On Monday the first thing I did was sleep.",
                   "On Monday the second I walked in the phone rang.", "On Monday the second of three talks starts.",
                   "Move it to the second row.", "Move it to the second.",
                   "I'm off from the tenth to the fifteenth.")

    def test_two_days_of_one_month(self):
        self._typed(("We are closed December twenty fourth and twenty fifth.", "We are closed December 24 and 25."),
                    ("It's October ninth through the eleventh.", "It's October 9 through the 11th."))
        self._same("January first, second and third", "On March second and third graders visited.")


class CodeTests(Shapes):
    def test_places_and_roads(self):
        self._typed(("The room number is three twelve.", "The room number is 312."),
                    ("Take I thirty five north to exit two fifty.", "Take I-35 north to exit 250."),
                    ("Fix issue number three forty two.", "Fix issue number 342."),
                    ("Send it to P.O. Box three forty.", "Send it to P.O. Box 340."),
                    ("My seat is twenty-two A.", "My seat is 22A."), ("Go to gate b twelve.", "Go to gate B12."),
                    ("It's apartment four B.", "It's apartment 4B."),
                    ("The inspection for twelve forty Birchwood Lane is Friday.",
                     "The inspection for 1240 Birchwood Lane is Friday."),
                    ("I'm at eleven forty Willow Creek Drive.", "I'm at 1140 Willow Creek Drive."),
                    ("My flight number is Delta fourteen twenty two.", "My flight number is Delta 1422."),
                    ("It's on line twelve, column five.", "It's on line 12, column 5."),
                    ("It runs on port eight thousand.", "It runs on port 8000."),
                    ("It's running at localhost: 3000.", "It's running at localhost:3000."))
        self._same("In room four thirty people waited.", "The box four people carried was heavy.",
                   "The flight is four thirty.", "You and I two should talk.", "In room 12 A man was waiting.",
                   "The suite two floors up is nicer.")

    def test_quarters_and_digits_one_by_one(self):
        self._typed(("We're rolling that into Q four.", "We're rolling that into Q4."),
                    ("Q three twenty twenty six was good.", "Q3 2026 was good."),
                    ("That's Bill four four one seven.", "That's Bill 4417."),
                    ("It ends in eight eight four one.", "It ends in 8841."),
                    ("Text me at 2145-550173.", "Text me at 214-555-0173."))
        self._same("Press Q two times.", "It's as easy as one two three four.", "Testing one two one two.",
                   "Five four three two one zero.", "The part number is 2145-550173.")

    def test_the_letter_in_front_is_not_lost(self):
        self.assertEqual(flow.basic_cleanup("Go to gate b twelve."), "Go to gate b twelve.")
        self.assertEqual(flow.tidy_numbers(flow.basic_cleanup("Tag it as v one point four point two.")),
                         "Tag it as v1.4.2.")
        self.assertEqual(flow.basic_cleanup("We are going to c cook tonight."), "We are going to cook tonight.")

    def test_a_code_letter_by_letter(self):
        for said, typed in (("My plate is K J R 5 5 2 1.", "My plate is KJR5521."),
                            ("The confirmation code is A B C 1 2 3 D E F.", "The confirmation code is ABC123DEF."),
                            ("The model number is W R X 5 5 5 S D H Z.", "The model number is WRX555SDHZ."),
                            ("Meet me at gate M five.", "Meet me at gate M5.")):
            self.assertEqual(flow.tidy_numbers(flow.basic_cleanup(said)), typed)

    def test_a_title_is_no_name(self):
        for text in ("Hi, Mr. Smith, I'm writing about the open position.", "Hello, Mrs. Jones. I have a question."):
            self.assertEqual(flow._lay_out(text), text)
        self.assertEqual(flow._lay_out("Hey, Marcus. I've started on the draft."), "Hey Marcus, I've started on the draft.")


class AddressTests(unittest.TestCase):
    def _typed(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow.basic_cleanup(said), typed)
                self.assertEqual(flow.basic_cleanup(typed), typed)

    def _same(self, *texts):
        self._typed(*((t, t) for t in texts))

    def test_there_is_no_eo(self):
        self._typed(("The docs are at docs.acme.eo slash api.", "The docs are at docs.acme.io/api."),
                    ("My work email is tom at brightpath.eo.", "My work email is tom@brightpath.io."))

    def test_files(self):
        self._typed(("So in billing.t's the function returns zero.", "So in billing.ts the function returns zero."),
                    ("Look in source slash lib slash auth. ts", "Look in source/lib/auth.ts"),
                    ("It's in documents slash taxes slash twenty twenty six.", "It's in documents/taxes/2026."),
                    ("Put it in the src slash components folder.", "Put it in the src/components folder."),
                    ("Create a branch called feature slash dark dash mode.",
                     "Create a branch called feature/dark-mode."))
        self._same("I like it. Py is a language.", "Send it to Mr. T's office.")

    def test_a_name_cut_in_two(self):
        self._typed(("Contact Raman at priya. Raman at northwind.io for anything urgent.",
                     "Contact Raman at priya.raman@northwind.io for anything urgent."),
                    ("My email is john dotsmith at outlook dot com.", "My email is john.smith@outlook.com."))
        self._same("Contact me at work. Laura at northwind.io knows more.",
                   "Email Tom. Laura at acme.com has the file.", "Reach me at Starbucks. Sarah at acme.com will join.",
                   "Let's meet at Starbucks. Sarah at northwind.io will join.",
                   "My email is down. Laura at acme.com can help.")

    def test_ci_cd(self):
        self._typed(("The CI C D pipeline failed.", "The CI/CD pipeline failed."),
                    ("Set up CICD for this repo.", "Set up CI/CD for this repo."),
                    ("We moved our c i slash c d to GitHub.", "We moved our CI/CD to GitHub."))
        self._same("The music is on a CD.", "I see CDs everywhere.")

if __name__ == "__main__":
    unittest.main()

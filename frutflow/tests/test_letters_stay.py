"""The tidying model does what it reads: "Make the title all caps." came back as "MAKE THE TITLE ALL
CAPS.", and "Make everything lowercase." too. Its words were refused before; its capitals, stars
and quotation marks were not. The answers here are what the model wrote, or what it could write."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402


class LettersStayTests(unittest.TestCase):
    def typed(self, *cases):
        for said, model, want in cases:
            with self.subTest(said=said, model=model):
                self.assertEqual(flow._light_merge(said, model, ()), want)

    def test_it_does_not_shout(self):
        for said in ("Make the title all caps.", "Make everything lowercase.", "Put it in uppercase.",
                     "Can you put the word sale in capital letters?", "Type it in all caps so people can read it.",
                     "Give it to us."):
            self.typed((said, said.upper(), said))
        self.typed(("Make the headline in all caps, please.", "Make THE headline IN ALL CAPS, please.",
                    "Make the headline in all caps, please."),
                   ("Put it in uppercase.", "Put IT in UPPERCASE.", "Put it in uppercase."),
                   ("Can you edit this in cap cut?", "CAN YOU EDIT THIS IN Cap cut?", "Can you edit this in Cap cut?"),
                   ("Put the word sale in capital letters.", "Put the word SALE in capital letters.",
                    "Put the word sale in capital letters."))

    def test_it_writes_no_headlines(self):
        self.typed(("Make the title bigger.", "Make The Title Bigger.", "Make the title bigger."),
                   ("Use title case for the headings. Then send it to me.",
                    "Use Title Case For The Headings. Then send it to me.",
                    "Use title case for the headings. Then send it to me."),
                   ("Is it a yes or a no?", "Is It A Yes Or A No?", "Is it a yes or a no?"))

    def test_nothing_goes_small_that_is_a_name(self):
        self.typed(("Write to John in lowercase.", "write to john in lowercase.", "Write to John in lowercase."),
                   ("Make everything lowercase. Tell Anna about it.", "make everything lowercase. tell anna about it.",
                    "Make everything lowercase. Tell Anna about it."))
        self.typed(("The Pages are fine.", "The pages are fine.", "The pages are fine."))     # no name

    def test_no_stars_and_no_quotation_marks_around_it(self):
        self.typed(("Make it bold.", "**Make it bold.**", "Make it bold."),
                   ("Make the first word bold.", "Make the first word **bold**.", "Make the first word bold."),
                   ("Put the title in quotes.", '"Put the title in quotes."', "Put the title in quotes."),
                   ("Put the title in quotes. Then send it.", '“Put the title in quotes.” Then send it.',
                    "Put the title in quotes. Then send it."),
                   ("Rename a `test` to a `check`.", "Rename a `test` to a `check`.", "Rename a `test` to a `check`."),
                   ("It says go and then stop.", 'It says "go" and then "stop".', 'It says "go" and then "stop".'))

    def test_capitals_that_belong_there_still_come(self):
        self.typed(("I need this asap.", "I need this ASAP.", "I need this ASAP."),
                   ("The nasa page is down.", "The NASA page is down.", "The NASA page is down."),
                   ("Push it to github from my iphone.", "Push it to GitHub from my iPhone.",
                    "Push it to GitHub from my iPhone."),
                   ("It needs a usb-c cable.", "It needs a USB-C cable.", "It needs a USB-C cable."),
                   ("Ask the it department.", "Ask the IT department.", "Ask the IT department."),
                   ("The us market is slow.", "The US market is slow.", "The US market is slow."),
                   ("Buy led lights.", "Buy LED lights.", "Buy LED lights."),
                   ("Call the swat team.", "Call the SWAT team.", "Call the SWAT team."),
                   ("See you at 7 am on friday.", "See you at 7 AM on Friday.", "See you at 7 AM on Friday."),
                   ("Post it in slack and teams.", "Post it in Slack and Teams.", "Post it in Slack and Teams."),
                   ("Call the red cross.", "Call the Red Cross.", "Call the Red Cross."),
                   ("The new york times wrote about it.", "The New York Times wrote about it.",
                    "The New York Times wrote about it."),
                   ("The lord of the rings is long.", "The Lord of the Rings is long.", "The Lord of the Rings is long."),
                   ("It works. we can go now.", "It works. We can go now.", "It works. We can go now."),
                   ("It says ERROR in red.", "It says ERROR in red.", "It says ERROR in red."))


if __name__ == "__main__":
    unittest.main()

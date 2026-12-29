"""Mail addresses, sites and paths the way they are spoken: "ops at northwind dot io"."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class SpokenAddressTests(unittest.TestCase):
    def _typed(self, pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow.basic_cleanup(said), typed)
                self.assertEqual(flow.basic_cleanup(typed), typed)      # twice changes nothing

    def _same(self, *texts):
        self._typed([(t, t) for t in texts])

    def test_a_name_with_a_sign_in_it_is_an_address(self):
        self._typed([
            ("You can reach me at laura.jenson at gmail.com.",
             "You can reach me at laura.jenson@gmail.com."),
            ("You can reach me at Laura dot Jensen at gmail dot com.",
             "You can reach me at laura.jensen@gmail.com."),
            ("Her email is k underscore patel at outlook dot com.",       # the k was lost
             "Her email is k_patel@outlook.com."),
            ("My email is d. Ramirez at example.com.", "My email is d.ramirez@example.com."),
            ("CC maria.lopez at contoso.com and me.", "CC maria.lopez@contoso.com and me."),
        ])

    def test_a_plain_name_needs_a_sentence_about_mail(self):
        self._typed([
            ("The username should be ops at northwind.io.",
             "The username should be ops@northwind.io."),
            ("If anything changes, email me at fooddrive at eastsidehelps.org.",
             "If anything changes, email me at fooddrive@eastsidehelps.org."),
            ("Send the invoice to billing at Northstar-Studio.com.",
             "Send the invoice to billing@northstar-studio.com."),
            ("Forward it to sales at contoso.com and info at contoso.com.",
             "Forward it to sales@contoso.com and info@contoso.com."),
            ("Send it to sales at contoso.com, support at contoso.com, and info at contoso.com.",
             "Send it to sales@contoso.com, support@contoso.com, and info@contoso.com."),
        ])
        self._same("I work at example.com.", "Contact us at northwind.io.",
                   "Sign up at northwind.app today.", "She works at stripe.com.",
                   "Take a look at northwind.io and tell me what you think.",
                   "I sent the team at acme.com a message.",
                   "Please send me the link, it's live at example.com.",
                   "You can find the contact form at example.com.",
                   "I bought it at amazon.com.", "Meet me at Booking.com's office at 5.")

    def test_a_mail_service_is_always_mail(self):
        self._typed([
            ("Email Laura at gmail.com.", "Email laura@gmail.com."),
            ("My email is laura jensen at gmail.com.", "My email is laurajensen@gmail.com."),
            ("My address is john smith 22 at gmail dot com, thanks.",
             "My address is johnsmith22@gmail.com, thanks."),
        ])
        self._same("My email is at gmail.com.", "I have two accounts at gmail.com.")

    def test_sites_and_what_comes_behind_them(self):
        self._typed([
            ("The docs are at docs dot acme dot io slash api.", "The docs are at docs.acme.io/api."),
            ("Go to example.com slash pricing and click on the yearly plan.",
             "Go to example.com/pricing and click on the yearly plan."),
            ("Registration link is summit.northwind.io slash register. So please nudge anyone.",
             "Registration link is summit.northwind.io/register. So please nudge anyone."),
            ("WWW dot facebook.com.", "www.facebook.com."),
            ("Go to frut dot energy slash frutflow.", "Go to frut.energy/frutflow."),
        ])
        self._same("The dot com bubble burst in 2000.", "Connect the dot to the line.",
                   "Her Slack dot is green.")

    def test_paths_and_pairs(self):
        self._typed([
            ("It's in source slash components slash header dot tsx.",
             "It's in source/components/header.tsx."),
            ("Tracking sheets are under budget slash 2026.", "Tracking sheets are under budget/2026."),
            ("The CI slash CD pipeline is red.", "The CI/CD pipeline is red."),
            ("Is it and slash or?", "Is it and/or?"),
            ("The support is 24 slash 7.", "The support is 24/7."),
        ])
        self._same("We have to slash 2026 budgets.", "They will slash prices again.",
                   "Put a slash in front of the name.", "Companies slash costs when sales drop.")

    def test_a_person_or_a_thing_at_a_company_is_no_address(self):
        self._same("I sent the contract to Mike at Cars.com.", "Can you reach out to Sarah at Monday.com?",
                   "Our contact is Laura at Booking.com.", "I spent $50 at Amazon.com last night.",
                   "I ordered the iPhone 15 at Apple.com.", "Download the W-9 at irs.gov.",
                   "I have a follow-up at Booking.com tomorrow.", "The invoice can be paid at northwind.io.",
                   "Reply to this email or register at acme.com.", "I looked at yahoo.com and there was nothing.",
                   "There's an outage at gmail.com this morning.", "Go to your settings at outlook.com.",
                   "Let's go with plan B. Look at Booking.com for rooms.", "I use Node.js at nodejs.org.",
                   "Send it to my sister Laura Jensen at gmail.com.", "Compare Booking.com slash Expedia prices.",
                   "I bought it at the polka dot shop.", "The TV uses quantum dot tech.",
                   "Your email is registered at northwind.io.", "My email was hacked at yahoo.com.",
                   "The address is wrong at Amazon.com.", "My username is bluefox at Chess.com.",
                   "Reset password at gmail.com.", "I set up an email alias at gmail.com.",
                   "Jobs at Booking.com.", "I ordered the polka dot dress at asos.com.",
                   "We bought a quantum dot TV.", "We released v2.0 at northwind.io.",
                   "He's ranked No.1 at Chess.com.")

    def test_an_address_and_nothing_else(self):
        self._typed([("John at gmail dot com.", "john@gmail.com."), ("Info at northwind.io", "info@northwind.io"),
                     ("Laura dot Jensen at northwind.io", "laura.jensen@northwind.io")])
        self._same("Sarah at Monday.com", "News at yahoo.com is bad today.".replace("News", "The news"),
                   "Look at yahoo.com.", "Everything at gmail.com is down.")

    def test_the_whole_name_or_nothing(self):
        self._typed([
            ("My email is laura dot jensen 82 at gmail.com.", "My email is laura.jensen82@gmail.com."),
            ("My email is laura underscore jensen at gmail.com.", "My email is laura_jensen@gmail.com."),
            ("My old email was laura jensen at gmail.com.", "My old email was laurajensen@gmail.com."),
            ("CC laura jensen at gmail.com.", "CC laurajensen@gmail.com."),
            ("My email is still laura at gmail.com.", "My email is still laura@gmail.com."),
            ("Here's my email dash laura at gmail.com.", "Here's my email - laura@gmail.com."),
        ])
        self._same("My email is mike the plumber at gmail.com.")

    def test_a_dash_in_front_of_a_site_is_a_pause(self):
        self.assertEqual(flow.basic_cleanup("My website dash northwind dot com."), "My website - northwind.com.")
        self.assertEqual(flow.basic_cleanup("Go to north dash star dot com."), "Go to north-star.com.")
        self.assertEqual(flow.basic_cleanup("The best site to visit dash booking dot com."),
                         "The best site to visit - booking.com.")

    def test_a_path_that_begins_with_its_slash(self):
        self._typed([
            ("Create an endpoint at slash API slash users.", "Create an endpoint at /api/users."),
            ("When I open slash admin slash users I get a blank page.",
             "When I open /admin/users I get a blank page."),
            ("Rename the route from slash items slash all to slash items.",
             "Rename the route from /items/all to /items."),
            ("Go to https colon slash slash northwind dot com slash about.",
             "Go to https://northwind.com/about."),
            ("Edit slash etc slash hosts and add this line.", "Edit /etc/hosts and add this line."),
            ("What does slash API slash users return?", "What does /api/users return?"),
            ("Our slash about slash team page is outdated.", "Our /about/team page is outdated."),
            ("Open localhost 3000 slash admin slash users.", "Open localhost:3000/admin/users."),
        ])

    def test_words_with_slashes_between_them_are_no_path(self):
        self._typed([
            ("We need add slash edit slash delete buttons.", "We need add/edit/delete buttons."),
            ("The pronouns are she slash her slash hers.", "The pronouns are she/her/hers."),
            ("Answer yes slash no slash maybe.", "Answer yes/no/maybe."),
            ("Give it read slash write slash execute permissions.", "Give it read/write/execute permissions."),
            ("We ran an A slash B slash C test.", "We ran an A/B/C test."),
        ])

    def test_a_verb_behind_a_path_stays_a_verb(self):
        self.assertEqual(flow.basic_cleanup("Open slash admin slash users and slash prices by half."),
                         "Open /admin/users and slash prices by half.")

    def test_long_texts_without_an_end_take_no_time(self):
        import time
        for part in ("we looked at acme.com and then at northwind.io and ", "source slash lib slash format slash ",
                     "north dash wind dash star dot blue underscore "):
            start = time.perf_counter()
            flow.basic_cleanup((part * 400)[:16000])
            self.assertLess(time.perf_counter() - start, 3.0, part)      # (it takes 0.1 s)

    def test_slash_and_a_number(self):
        self._typed([("We meet on 1 slash 15 slash 2027.", "We meet on 1/15/2027."),
                     ("Use the 50 slash 30 slash 20 rule.", "Use the 50/30/20 rule.")])
        self._same("We'll slash 10 positions next year.", "Help me slash 200 words from this essay.",
                   "Companies slash 2,000 jobs every quarter.", "Press slash 2 to jump to the search box.")

    def test_a_single_letter_that_is_part_of_a_name_stays(self):
        self.assertEqual(flow.basic_cleanup("The file is k underscore values."),
                         "The file is k_values.")


if __name__ == "__main__":
    unittest.main()

"""Flags, paths, ports, hooks and file names, as people say them to a coding agent, and web and
email addresses that follow your own spelling."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow  # noqa: E402


class SaidToAnAgentTests(unittest.TestCase):
    def _typed(self, *pairs):
        for said, typed in pairs:
            with self.subTest(said=said):
                self.assertEqual(flow.basic_cleanup(said), typed)
                self.assertEqual(flow.basic_cleanup(typed), typed)      # twice changes nothing

    def _same(self, *texts):
        self._typed(*[(t, t) for t in texts])

    def test_flags(self):
        self._typed(
            ("Never use dash dash force on main.", "Never use --force on main."),
            ("Don't commit with dash dash no dash verify.", "Don't commit with --no-verify."),
            ("Don't commit with dash dash, no dash verify.", "Don't commit with --no-verify."),
            ("Try it with the dash dash dry dash run flag first.", "Try it with the --dry-run flag first."),
            ("Install it with npm install dash dash save dash dev.", "Install it with npm install --save-dev."),
            ("Do a pip install dash r requirements.txt.", "Do a pip install -r requirements.txt."),
            ("Run git commit dash a dash m and push it.", "Run git commit -a -m and push it."),
            ("Run Git Checkout Dash B feature slash dark dash mode.", "Run Git Checkout -b feature/dark-mode."),
            ("Run ls-la in that folder.", "Run ls -la in that folder."),
            ("Run docker run dash p 8080 colon 80 nginx.", "Run Docker run -p 8080:80 nginx."),
            ("Run git log dash dash one line.", "Run git log --oneline."),
            ("Run clawed dash dash resume and pick the last one.", "Run claude --resume and pick the last one."),
            ("Run it with dash V so I can see the details.", "Run it with -v so I can see the details."),
            ("Do a chmod plus x on the script.", "Do a chmod +x on the script."))

    def test_a_dash_that_is_no_flag(self):
        for said in ("I was thinking dash dash maybe we should wait.", "Use a double dash before the flag.",
                     "I use Docker dash a lot of people do.", "Git is great dash I use it every day.",
                     "We moved to Docker dash it was painful.", "Say dash dash when you want a long dash.",
                     "Dot dot dash dash is Morse code."):
            with self.subTest(said=said):
                self.assertNotRegex(flow.basic_cleanup(said), r"--\w|(?<!\w)-\w")

    def test_branches_and_files_with_dashes(self):
        self._typed(
            ("Create a branch called fix slash login dash redirect.", "Create a branch called fix/login-redirect."),
            ("Create a branch called Update Dash Checkout Dash Flow.", "Create a branch called update-checkout-flow."),
            ("Create a file called report dash final dot pdf.", "Create a file called report-final.pdf."),
            ("A folder called receipts dash important.", "A folder called receipts - important."),
            ("A branch called main dash don't touch it.", "A branch called main - don't touch it."))

    def test_paths(self):
        self._typed(
            ("It's in tilde slash downloads slash logs.", "It's in ~/Downloads/logs."),
            ("Import it from at slash lib slash db.", "Import it from @/lib/db."),
            ("Put it on app.brightleaf.com/slash login.", "Put it on app.brightleaf.com/login."),
            ("Put it on app.brightleaf. com slash login.", "Put it on app.brightleaf.com/login."),
            ("The callback is https://slash app.acme.com slash callback.", "The callback is https://app.acme.com/callback."),
            ("Clone github.com slash vercel slash next dot js.", "Clone github.com/vercel/next.js."),
            ("It's in the .claude slash skills folder.", "It's in the .claude/skills folder."),
            ("It's in the dot claud slash skills folder.", "It's in the .claude/skills folder."),
            ("The slash API slash v one slash users endpoint is slow.", "The /api/v1/users endpoint is slow."),
            ("The slash a P I slash orders route times out.", "The /api/orders route times out."),
            ("It's in tilde slash dot claude slash settings dot json.", "It's in ~/.claude/settings.json."))
        self._same("We talked about dot com stocks.", "In the early dot com days everybody was rich.",
                   "I like fruit. Energy drinks not so much.", "We import it from at least two sources.")

    def test_ports(self):
        self._typed(
            ("Open localhost three thousand.", "Open localhost:3000."),
            ("Open local host 3000.", "Open localhost:3000."),
            ("It runs on localhist colon 8080.", "It runs on localhost:8080."),
            ("Open localhost colon eighty eighty slash admin.", "Open localhost:8080/admin."),
            ("Kill the process on port fifty one seventy three.", "Kill the process on port 5173."))
        self._same("The local host 2,000 people talked to was funny.", "Localhost is fine.")

    def test_dot_files(self):
        self._typed(
            ("Set stripe underscore secret underscore key in the .nv file.", "Set STRIPE_SECRET_KEY in the .env file."),
            ("Put it in dot env dot local.", "Put it in .env.local."), ("Read it from process.nv.", "Read it from process.env."),
            ("Is dot env in the dot git ignore?", "Is .env in the .gitignore?"),
            ("Check.env.example, a key is missing.", "Check .env.example, a key is missing."),
            ("Look in dot and dot example.", "Look in .env.example."),
            ("The column is called last underscore login underscore at.", "The column is called last_login_at."),
            ("It comes from an env var called database underscore URL.", "It comes from an env var called DATABASE_URL."),
            ("It comes from an NVAR called database underscore URL.", "It comes from an env var called DATABASE_URL."),
            ("Add a user underscore ID column.", "Add a user_id column."))
        self._same("The dot and file icons look alike.", "The last underscore matters.", "The file is my_report_US.pdf.", "The variable user_name is empty.")

    def test_slash_commands(self):
        self._typed(("Run slash compact when the context gets long.", "Run /compact when the context gets long."),
                    ("Type slash clear and start over.", "Type /clear and start over."),
                    ("Use the slash clear command first.", "Use the /clear command first."),
                    ("Add a type slash model field.", "Add a type/model field."))
        self._same("I like to run slash walk in the morning.", "They will slash prices and clear the stock.", "Type slash to open the menu.")

    def test_react(self):
        self._typed(
            ("The bug is where use effects runs twice.", "The bug is where useEffect runs twice."),
            ("Move it out of the use effect.", "Move it out of the useEffect."),
            ("The UState hook is called twice.", "The useState hook is called twice."),
            ("There are three use effects in this file.", "There are three useEffects in this file."),
            ("The on-click handler never fires.", "The onClick handler never fires."),
            ("Add an on change to the input.", "Add an onChange to the input."),
            ("The handle submit function gets called twice.", "The handleSubmit function gets called twice."))
        self._same("How do I use effects in the video?", "Use state law instead of federal law.",
                   "Do these components use state or props?", "In use state parks are crowded.",
                   "How the drug use effects runs in families is unclear.", "The on hover color is too dark.",
                   "On click, the menu opens.", "How do you handle change?", "The door handle change was easy.")

    def test_a_name_is_written_as_the_language_does_it(self):
        self._typed(
            ("Rename get user data to fetch user, and return null instead of throwing an error.",
             "Rename getUserData to fetchUser, and return null instead of throwing an error."),
            ("Rename getUserData to fetch user everywhere.", "Rename getUserData to fetchUser everywhere."),
            ("In billing.ts the calculate prorated amount function is wrong.",
             "In billing.ts the calculateProratedAmount function is wrong."),
            ("In main.py the parse date function is wrong.", "In main.py the parse_date function is wrong."),
            ("Set is loading to false in Header.tsx.", "Set isLoading to false in Header.tsx."))
        self._same("Rename get user data to fetch user.",                    # which language? nobody can tell
                   "The calculate total function is wrong.", "Rename getUserData to something shorter.",
                   "Rename get started to sign up free in Header.tsx.", "The search function is broken in app.tsx.",
                   "The add to cart function is broken in cart.tsx.",
                   "The method called active recall works in Swift and in life.")

    def test_words_from_code(self):
        self._typed(
            ("Make it a sync and wrap it in a try catch.", "Make it async and wrap it in a try-catch."),
            ("Replace the long if else chain.", "Replace the long if-else chain."),
            ("Change it from a get request to a post request.", "Change it from a GET request to a POST request."),
            ("It crashes in json.parse.", "It crashes in JSON.parse."), ("We use NextJS and TRPC.", "We use Next.js and tRPC."),
            ("Use the Shad CN button.", "Use the shadcn button."), ("Compare GPT5 and GPT40.", "Compare GPT-5 and GPT-4o."),
            ("Delete node modules and install again.", "Delete node_modules and install again."))
        self._same("Let me try catch him before he leaves.", "Make it a sync we do every Monday.", "Make it a sink, not a tub.",
                   "We get requests like this every day.", "He's a playwright and a director.", "I use Node.js at nodejs.org.",
                   "What's the key value here?", "The console logs are full of errors.", "Which node modules do we need?")

    def test_three_tools_in_a_row_are_a_list(self):
        self._typed(
            ("I tried Codex Cursor in Claude Code this week.", "I tried Codex, Cursor, and Claude Code this week."),
            ("We compared Claude Codex and Gemini.", "We compared Claude, Codex, and Gemini."),
            ("Does it work in cursor, windsurf, and VS Code?", "Does it work in Cursor, Windsurf, and VS Code?"),
            ("I switched from cursor to clawed code.", "I switched from Cursor to Claude Code."))
        self._same("I run Claude Code in Cursor.", "Move the cursor, Claude, and click on save.", "Compare Claude and Codex.",
                   "I use Copilot in VS Code.", "We went to windsurf and surf in Portugal.")

    def test_only_if_you_want_names_and_forms(self):
        said = "Move it out of the use effect."
        self.assertEqual(flow.basic_cleanup(said, names=False), said)
        self.assertEqual(flow.basic_cleanup("Never use dash dash force.", forms=False).count("--"), 0)

    def test_the_judge_is_asked(self):
        def asked(text):
            return [text[a:b] + " -> " + other for a, b, other, _need in flow._doubts(text)]
        self.assertEqual(asked("Fix the core's headers."), ["core's -> CORS"])
        self.assertEqual(asked("Make the flag a bullion."), ["bullion -> boolean"])
        self.assertEqual(asked("Make the function a sink."), ["a sink -> async"])
        self.assertEqual(asked("Paste the trace back."), ["trace back -> traceback"])
        for text in ("The kitchen has a sink.", "We can trace back every order.", "The core's strength is trust."):
            self.assertEqual(asked(text), [])

    def test_what_you_taught_wins(self):
        with mock.patch.object(flow, "load_corrections", return_value={"use effect": "UseEffect"}):
            self.assertEqual(flow.basic_cleanup("Move it out of the use effect."), "Move it out of the use effect.")

    def test_long_texts_take_no_time(self):
        import time
        for part in ("git dash and use dash dash with ", "rename get user data to fetch the ", "a branch called main dash dash ",
                     "tilde slash home slash user slash ", "localhost colon three thousand and ", "use effect of the handle on change "):
            start = time.perf_counter()
            flow.basic_cleanup((part * 600)[:16000])
            self.assertLess(time.perf_counter() - start, 3.0, part)


class YourOwnSiteTests(unittest.TestCase):
    TAUGHT = {"fruit.energy": "frut.energy", "fruit.energy/fruit flow": "frut.energy/frutflow", "versal": "Vercel"}

    def test_a_site_you_taught_is_right_in_every_address(self):
        with mock.patch.object(flow, "load_corrections", return_value=self.TAUGHT):
            for text, typed in (
                    ("Go to fruit.energy/fruit flow, download it.", "Go to frut.energy/frutflow, download it."),
                    ("Go to fruit.energy/fruitflow.", "Go to frut.energy/frutflow."),
                    ("Mail support@fruit.energy now.", "Mail support@frut.energy now."),
                    ("See https://www.fruit.energy/pricing.", "See https://www.frut.energy/pricing."),
                    ("fruit.energy.com is another one, my-fruit.energy too.",
                     "fruit.energy.com is another one, my-fruit.energy too."),
                    ("I like fruit. Energy is up.", "I like fruit. Energy is up."),
                    ("see https://versal.example/versal", "see https://versal.example/versal")):
                with self.subTest(text=text):
                    self.assertEqual(flow.apply_corrections(text), typed)

    def learned(self, pasted, current):
        got = []
        with mock.patch.object(flow, "_ax_read_value", return_value=current), mock.patch.object(
                flow, "add_correction", side_effect=lambda heard, correct, **_: got.append((heard, correct))), \
                mock.patch("builtins.print"):
            flow.learn_from_edit(object(), pasted)
        return got

    def test_put_right_once_is_learned_for_good(self):
        self.assertEqual(self.learned("Go to fruit.energy/fruit flow, download it.", "Go to frut.energy/frutflow, download it."),
                         [("fruit.energy", "frut.energy"), ("fruit.energy/fruit flow", "frut.energy/frutflow")])
        self.assertEqual(self.learned("Send an email to support@fruit.energy.", "Send an email to support@frut.energy."),
                         [("fruit.energy", "frut.energy")])           # and nothing about "fruit"
        self.assertEqual(self.learned("We deploy to Versal every day.", "We deploy to Vercel every day."),
                         [("Versal", "Vercel")])

    def test_another_site_is_another_mind(self):
        for pasted, current in (("Go to acme.com/pricing today.", "Go to acme.com/login today."),
                                ("Is it booking.com or not?", "Is it bookings.com or not?"),
                                ("Send it to support@fruit.energy.", "Send it to hello@acme.energy.")):
            self.assertEqual(self.learned(pasted, current), [])

    def test_the_site_on_the_screen(self):
        sites = flow.sites_in_sight("Best,\nMaria\nhttps://www.frut.energy/frutflow or support@frut.energy.", "Inbox")
        self.assertEqual(sites, ["frut.energy"])
        for text, typed in (("Mail support@fruit.energy now.", "Mail support@frut.energy now."),
                            ("Go to app.fruit.energy/login.", "Go to app.frut.energy/login."),
                            ("I like fruit.", "I like fruit."), ("See fruits.energy.", "See fruits.energy."),
                            ("Mail tom@gmail.com.", "Mail tom@gmail.com.")):
            with self.subTest(text=text):
                self.assertEqual(flow._sites_as_they_are(text, sites), typed)
        self.assertEqual(flow._sites_as_they_are("Mail tom@gmail.com.", ["gmial.com"]), "Mail tom@gmail.com.")
        with mock.patch.object(flow, "load_corrections", return_value=self.TAUGHT):          # what you taught stays
            self.assertEqual(flow._sites_as_they_are("Go to frut.energy.", ["fruit.energy"]), "Go to frut.energy.")

    def test_a_field_full_of_letters_takes_no_time(self):
        import time
        for field in ("a" * 12000, "a." * 6000, "acme.com " * 1300):
            start = time.perf_counter()
            flow.sites_in_sight(field)
            self.assertLess(time.perf_counter() - start, 0.5)


if __name__ == "__main__":
    unittest.main()

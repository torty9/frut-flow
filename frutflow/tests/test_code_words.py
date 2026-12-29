"""Technical words, the signs the speech model has no letter for, the apostrophe it can't hear,
and names that sound the same."""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402

CFG = dict(flow.DEFAULT_CONFIG, cleanup="basic", learn_vocab=False)


def tidy(text, **context):
    return str(flow.clean(text, CFG, {"app": "Claude", "terms": [], **context}))


class SignTests(unittest.TestCase):
    """Parakeet writes "<unk>" for "+" and "&"."""

    def test_the_language_and_the_grade(self):
        for heard, typed in (
                ("The engine is written in C<unk>.", "The engine is written in C++."),
                ("He's a C<unk> developer.", "He's a C++ developer."),
                ("It's a C<unk> and Python project.", "It's a C++ and Python project."),
                ("I only got a C<unk> on the test.", "I only got a C+ on the test."),
                ("She got an A<unk> and a C<unk>.", "She got an A+ and a C+."),
                ("I use Notepad<unk><unk> for that.", "I use Notepad++ for that.")):
            self.assertEqual(tidy(heard), typed)

    def test_and_between_two_names(self):
        for heard, typed in (
                ("We'll do a Q<unk>A at the end.", "We'll do a Q&A at the end."),
                ("I have to call AT<unk>T about it.", "I have to call AT&T about it."),
                ("Meet me at Barnes <unk> Noble.", "Meet me at Barnes & Noble."),
                ("Is it on Disney<unk> or not?", "Is it on Disney+ or not?"),
                ("The show is 18<unk> only.", "The show is 18+ only.")):
            self.assertEqual(tidy(heard), typed)

    def test_what_means_nothing_still_goes(self):
        self.assertEqual(tidy("<unk>" * 40), "")
        self.assertEqual(tidy("Hello there " + "<unk>" * 5), "Hello there")
        self.assertEqual(tidy("He said <unk> and left."), "He said and left.")
        self.assertEqual(tidy("Send it to <unk> Anna."), "Send it to Anna.")


# One thing each entry of _CODE_NAMES is heard as, in a sentence that has room for it.
HEARD = """
We use postguzz for that. -> Postgres|We use postgers QL for that. -> PostgreSQL|
Is SQL light enough? -> SQLite|Compare the other Quens with it. -> Qwens|Fix the web hooks first. -> webhooks|
Make it item potent. -> idempotent|The Veet and React build is slow. -> Vite|Ask GitHub co-pilot. -> Copilot|
Look at the data dog alert. -> Datadog|Upload it to hugging phase. -> Hugging Face|
It's written with fast API. -> FastAPI|Run it with Olama. -> Ollama|Use a pie dantic model. -> Pydantic|
It's written in Swift UI. -> SwiftUI|It only runs on Mac OS. -> macOS|Upload it to Test Flight. -> TestFlight|
Is tensor flow still a thing? -> TensorFlow|Use lang chain for that. -> LangChain|
Put it into notebook LM. -> NotebookLM|The V-test suite is slow. -> Vitest|
Open the Jupiter notebook. -> Jupyter|Fix the ES lint warnings. -> ESLint|Fix the Docker file. -> Dockerfile|
Run py test again. -> pytest|Restart Ngin X please. -> nginx|I rewrote it in Sveld. -> Svelte|
Deploy it to NetLifi. -> Netlify|It's in hub spot. -> HubSpot|The N8N flow failed. -> n8n|
Is Deep Seek cheaper? -> DeepSeek|Use the Open AI one. -> OpenAI|Set up O Auth first. -> OAuth|
Keep the web socket open. -> WebSocket|Make it isync. -> async|Convert it with FFM peg. -> FFmpeg|
We booked an air B and B. -> Airbnb|Add a doc string to it. -> docstring|Pass the kw args along. -> kwargs|
The fav icon is missing. -> favicon|It's a mono repo. -> monorepo|Search the code base. -> codebase|
Start a sub agent. -> subagent|The SOC two audit is in May. -> SOC 2|Read it from EMV VARS. -> env vars|
Check the ENV file. -> env|Activate the VENV first. -> venv|You should de-bounce it. -> debounce|
The input is de-bounced. -> debounced|We can do evolves later. -> evals|Update the read-me. -> README|
Retry with exponential backup. -> backoff|We trained a lora on it. -> LoRA|The CICD job is slow. -> CI/CD|
Let's run an A-B test. -> A/B test|We do a lot of A B testing. -> A/B testing|
Write the change log first. -> changelog|Make a new work tree for it. -> worktree|
Add it to the git ignore. -> .gitignore|Write that into the claw.md. -> CLAUDE.md|
Look at the Package.json again. -> package.json|Open the Launch.json again. -> launch.json|
Look at my Settings.json again. -> settings.json|I have it open in cursor. -> Cursor
"""


class CodeNamesTests(unittest.TestCase):
    PAIRS = [tuple(p.split(" -> ")) for p in HEARD.replace("\n", "").split("|")]

    def test_every_entry_is_found(self):
        used = set()
        for sentence, name in self.PAIRS:
            self.assertIn(f"{name}", tidy(sentence), sentence)
            m = flow._CODE_NAMES_RE.search(sentence)
            self.assertIsNotNone(m, sentence)
            used.add(next(i for i in range(len(flow._CODE_NAMES)) if m[f"n{i}"]))
        self.assertEqual(sorted(set(range(len(flow._CODE_NAMES))) - used), [])
        self.assertEqual(flow._CODE_NAMES_RE.groups, len(flow._CODE_NAMES) + 1)

    def test_never_inside_an_address_a_path_or_an_identifier(self):
        for sentence, _name in self.PAIRS:
            heard = flow._CODE_NAMES_RE.search(sentence).group()
            if ".json" in heard or ".md" in heard:
                self.assertEqual(flow._code_names(f"docs/{heard}"), f"docs/{heard}")
                continue
            glued = heard.replace(" ", "-")
            for text in (f"src/{glued}/index", f"{glued}.py", f"my_{glued}_test", f"@{glued}", f"{glued}@acme.com",
                         f"{glued}/readme.txt", f"www.{glued}.io", f"--{glued}", f"laura.{glued}@acme.com",
                         f"{heard} dot com", f"slash {heard} slash test", f"test underscore {heard}",
                         f"{heard} underscore two", f"{heard} dash old", f"admin dot {heard}"):
                self.assertEqual(flow._code_names(text), text)

    def test_names_of_people_stay_names(self):
        for text, typed in (
                ("My email is laura dot jensen at gmail dot com.", "My email is laura.jensen@gmail.com."),
                ("My email is lora at acme dot io.", "My email is lora@acme.io."),
                ("Write to quinn at acme dot io.", "Write to quinn at acme.io."),
                ("It's quinn underscore hall at acme dot io.", "It's quinn_hall@acme.io.")):
            self.assertEqual(tidy(text), typed)
        for text in ("Tell Laura that Lora called.", "Quinn is picking up the kids.", "Ask Quinn about it.",
                     "The laura at the front desk knows.", "Lama is my neighbor's name."):
            self.assertEqual(tidy(text), text)

    def test_ordinary_words_stay(self):
        for text in (
                "Jupiter is the largest planet.", "The test flight was a success.",
                "The dock strings of lights look great.", "The Dalai Lama gave a talk.", "Oh llamas are cute!",
                "The hub spots a problem right away.", "They deep seek the truth.", "My area code base is wrong.",
                "The society evolves over time.", "Docker files a complaint every week.",
                "Turn it back off and on again.", "The deal comes with back office support.",
                "We're hugging phase two of the plan.", "Engine X is louder than engine Y.",
                "The KP is on vacation.", "A fast API saves us money.", "The mac OS X days are long gone.",
                "The heart has four valves.", "My fav icon is Prince.", "Doc strings his guitar every week.",
                "Data dog food is expensive.", "Open AI Studio and create a key.", "How do I post GraphQL queries?",
                "Run it through ffmpeg first.", "I sync my phone every night.", "Walk from the SOC to the garage.",
                "We work trees all summer.", "I'll change log levels tomorrow.",
                "The read me a story phase is over.", "Read me the letter.",
                "Is that a change log files need?", "The cursor is stuck.", "Move the text with cursor keys.",
                "We use cursor pagination there.", "Open cloud.md first."):
            self.assertEqual(tidy(text), text)

    def test_two_letters_and_and(self):
        self.assertEqual(tidy("Our R and D budget doubled."), "Our R&D budget doubled.")
        self.assertEqual(tidy("We stayed at a small B and B."), "We stayed at a small B&B.")
        self.assertEqual(tidy("The S and P 500 is down."), "The S&P 500 is down.")
        self.assertEqual(tidy("I'm with A T and T."), "I'm with AT&T.")
        for text in ("There is one letter between R and D.", "Plan B and B plus are fine.",
                     "Exits P and L are closed.", "H and M are my initials.", "Read questions Q and A.",
                     "She takes vitamins A and B.", "Press H and M at the same time.",
                     "Set P and L to zero."):
            self.assertEqual(tidy(text), text)

    def test_letters_that_make_an_acronym(self):
        self.assertEqual(tidy("I was watching T V all day."), "I was watching TV all day.")
        self.assertEqual(tidy("The A C display is dead."), "The AC display is dead.")
        self.assertEqual(tidy("Most LLMS are bad at it."), "Most LLMs are bad at it.")
        for text in ("Plan A I think is better.", "A C programmer wrote it.", "A C++20 feature.",
                     "He got an A I got a B.", "Options A C and E are right.", "J K Rowling wrote it."):
            self.assertEqual(tidy(text), text)

    def test_columns_and_forgotten_spaces(self):
        self.assertEqual(tidy("An index on the created add column."), "An index on the created_at column.")
        self.assertEqual(tidy("Don't commit the.env file."), "Don't commit the .env file.")
        self.assertEqual(tidy("It's an old.NET app."), "It's an old .NET app.")
        for text in ("The room was created at field level.", "It was updated at columns of numbers.",
                     "The account was created at the bank.", "Load prod.env first.",
                     "It's an asp.NET site."):
            self.assertEqual(tidy(text), text)


class _Judge:
    """Stands in for _LocalRepairer.weigh: gives every other word the same gain."""

    def __init__(self, gain):
        self.gain, self.asked = gain, []

    def __call__(self, sentences):
        self.asked += [text[a:b] for text, places in sentences for a, b, _other in places]
        return [[self.gain] * len(places) for _text, places in sentences]


class AsMeantTests(unittest.TestCase):
    def test_the_sentence_decides(self):
        for heard, meant in (
                ("Please don't refract or anything else.", "Please don't refactor anything else."),
                ("The list is empty and it returns NAND.", "The list is empty and it returns NaN."),
                ("Put it into the end file.", "Put it into the env file."),
                ("Demons crash after a few hours.", "Daemons crash after a few hours."),
                ("The factor it to use hooks.", "Refactor it to use hooks."),
                ("We rather fix it properly.", "We'd rather fix it properly."),
                ("Commit that and push it to Maine.", "Commit that and push it to main."),
                ("Venues locked in for March.", "Venue's locked in for March."),
                ("The meetings moved to three o'clock.", "The meeting's moved to three o'clock."),
                ("It rained, and the printers broken again.", "It rained, and the printer's broken again.")):
            self.assertEqual(flow._as_meant(heard, _Judge(9.0)), meant)
            self.assertEqual(flow._as_meant(heard, _Judge(0.5)), heard)

    def test_words_that_come_close_need_more(self):
        for heard, gain in (("The endpoint is independent now.", 4.2), ("It's in C sharp today.", 5.9),
                            ("Take the 101 to work.", 4.9), ("Look at the log file again.", 1.9),
                            ("Pull up on Main and wait.", 3.5)):
            self.assertEqual(flow._as_meant(heard, _Judge(gain)), heard)
            self.assertNotEqual(flow._as_meant(heard, _Judge(gain + 0.2)), heard)

    def test_ordinary_text_is_not_asked_about(self):
        judge = _Judge(9.0)
        for text in ("Show me the end of that list.", "I like the store on Main Street.",
                     "Check the log for errors, please.", "The meetings are at three today.",
                     "Our stores close early on Sunday.", "Send the invoices to accounting, please.",
                     "This is in the way again.", "The boss in the office knows.",
                     "I met the lawyers at the bar.", "Quick heads up, we're late.", "Look at demon.py and /srv/demon first.", "Demons."):
            self.assertEqual(flow._as_meant(text, judge), text)
        self.assertEqual(judge.asked, [])

    def test_each_sentence_is_asked_about_with_the_one_before(self):
        asked = []

        def judge(sentences):
            asked.extend(text for text, _places in sentences)
            return [[0.0] * len(places) for _text, places in sentences]
        flow._as_meant("It broke. We restarted it. The demon is back. All fine.", judge)
        self.assertEqual(asked, ["We restarted it. The demon is back."])

    def test_every_pattern_compiles_and_has_no_group_of_its_own(self):
        self.assertEqual(flow._CODE_ALIKES_RE.groups, len(flow._CODE_ALIKES) + 1)
        for other in flow._CODE_GAINS:
            self.assertIn(other, flow._CODE_ALIKES.values())

    def test_a_judge_that_fails_costs_nothing(self):
        text = "The demon is back again."
        before = flow._LOCAL_REPAIRER
        try:
            class Broken:
                repo_id = CFG["local_repair_model"]

                def weigh(self, _sentences):
                    raise RuntimeError("no")
            flow._LOCAL_REPAIRER = Broken()
            self.assertEqual(flow._settle_doubts(text, {**CFG, "language": "en"}, None), text)
            self.assertEqual(flow._settle_doubts(text, {**CFG, "language": "de"}, None), text)
        finally:
            flow._LOCAL_REPAIRER = before


class YourCommaTests(unittest.TestCase):
    def test_a_small_letter_behind_a_new_period(self):
        # The model wanted a new sentence and left "and" as it was.
        said = "It's on a Saturday morning, and if it goes well we'll keep it."
        text = "It's on a Saturday morning. and if it goes well, we'll keep it."
        self.assertEqual(flow._your_comma(said, text),
                         "It's on a Saturday morning, and if it goes well, we'll keep it.")
        for text in ("At 9 a.m. on Monday, then.", "It was late. And I left."):
            self.assertEqual(flow._your_comma(text, text), text)


class SameSoundTests(unittest.TestCase):
    """"Hi John" in the chat with Jon Smith."""

    def _typed(self, text, field="", title=""):
        return tidy(text, names=flow.names_in_sight(field, title))

    def test_the_spelling_on_the_screen(self):
        for text, title, typed in (
                ("Hi John, thanks for that.", "Jon Smith (DM) - Slack", "Hi Jon, thanks for that."),
                ("Sarah's flight is late.", "Chat | Sara Kim", "Sara's flight is late."),
                ("Mark the date, and tell Mark.", "Marc Weber", "Mark the date, and tell Marc.")):
            self.assertEqual(self._typed(text, title=title), typed)
        self.assertEqual(self._typed("Steven said yes.", "It's done.\n\nBest,\nStephen"),
                         "Stephen said yes.")

    def test_only_what_sounds_the_same_and_is_the_only_one_there(self):
        for text, title in (("Ask Jane about it.", "Jon Smith"), ("John called.", "John and Jon"),
                            ("I met John today.", "Inbox"), ("Write to john@acme.com.", "Jon Smith"),
                            ("The cook is late.", "Tim Cooke"), ("I like John Lennon.", "Jon Smith"),
                            ("We're driving to St. Louis.", "Lewis Hill")):
            self.assertEqual(self._typed(text, title=title), text)
        # "Cook the rice" is no name in sight, and a spelling you taught stays.
        self.assertEqual(flow.names_in_sight("Cook the rice.\nMark all of it."), [])
        self.assertEqual(flow._as_they_spell_it("Hi John.", ["Jon"], {"john"}), "Hi John.")

    def test_no_name_is_in_two_groups(self):
        names = flow._SAME_NAMES_TEXT.replace("\n", "").replace("|", " ").split()
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual(flow._NAMES_AND_WORDS, set(names))

    def test_only_with_the_names_on_screen_switched_on(self):
        self.assertEqual(str(flow.clean("Hi John, see you soon.", {**CFG, "context_awareness": False},
                                        {"names": ["Jon"]})), "Hi John, see you soon.")


if __name__ == "__main__":
    unittest.main()

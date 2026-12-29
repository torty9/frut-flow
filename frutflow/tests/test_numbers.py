"""tidy_numbers: numbers the speech model left as words, dotted clock times, phone
numbers that ran into the address behind them, and everything that must stay."""
import os
import random
import re
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402
from flow import tidy_numbers  # noqa: E402

# (what the speech model wrote, what we want)
BRIEF = [
    ("The meeting is at 3.30 p.m. on January 5, 2027.", "The meeting is at 3:30 p.m. on January 5, 2027."),
    ("It starts at 9.15am and ends around 5pm", "It starts at 9:15am and ends around 5pm"),
    ("Meet me at 4.30, at the office.", "Meet me at 4:30, at the office."),
    ("We take the 7.30 train.", "We take the 7:30 train."),
    ("Let's do 8.30 tomorrow.", "Let's do 8:30 tomorrow."),
    ("The call is 8.30 on Monday.", "The call is 8:30 on Monday."),
    ("I need four copies by eight thirty tomorrow", "I need four copies by 8:30 tomorrow"),
    ("It's due at three forty-five tonight.", "It's due at 3:45 tonight."),
    ("Let's meet at three thirty.", "Let's meet at 3:30."),
    ("Move the call to 11.30.", "Move the call to 11:30."),
    ("two hundred fifty dollars each", "$250 each"),
    ("It costs twenty-five dollars and fifty cents.", "It costs $25.50."),
    ("ten percent of two K", "10% of 2K"),
    ("fifteen percent", "15%"),
    ("one hundred and eighty pounds", "180 pounds"),
    ("seventy five thousand users", "75,000 users"),
    ("version three point five", "version 3.5"),
    ("step three", "step 3"), ("page three", "page 3"), ("room twelve", "room 12"),
    ("version two", "version 2"), ("option two", "option 2"), ("exit one", "exit 1"),
    ("twelve chickens", "12 chickens"), ("twenty people", "20 people"),
]
MORE = [
    ("from 4.30 to 5.15", "from 4:30 to 5:15"), ("at 14.30 sharp", "at 14:30 sharp"),
    ("between 4.30 and 5.15 p.m.", "between 4:30 and 5:15 p.m."),
    ("We meet at 4.30 each day.", "We meet at 4:30 each day."),
    ("At 4.30, twelve people left.", "At 4:30, 12 people left."),
    ("from eight thirty to nine fifteen", "from 8:30 to 9:15"),
    ("from nine to five thirty", "from 9 to 5:30"), ("at three p.m.", "at 3 p.m."),
    ("the eight thirty train", "the 8:30 train"),
    ("finish twelve by eight thirty tomorrow", "finish 12 by 8:30 tomorrow"),
    ("five to ten percent", "5 to 10%"), ("ten to twenty dollars", "$10 to $20"),
    ("one dollar and fifty cents", "$1.50"), ("ten out of ten", "10 out of 10"),
    ("a hundred and fifty people", "150 people"), ("Two hundred people came.", "200 people came."),
    ("two hundred and five thousand people", "205,000 people"),
    ("one thousand two hundred thirty four", "1,234"), ("fifteen hundred seats", "1,500 seats"),
    ("ages twelve, thirteen, and fourteen", "ages 12, 13, and 14"),
    ("line twelve hundred", "line 1200"), ("Go to step two and page three.", "Go to step 2 and page 3."),
    ("step one or two", "step 1 or 2"), ("version two point one point four", "version 2.1.4"),
    ("Number twelve, call them.", "Number 12, call them."), ("in two thousand eight", "in 2008"),
    ("zero point five percent", "0.5%"),
    ("They moved it from 4.30 to 5.30.", "They moved it from 4:30 to 5:30."),
    ("ten past twelve", "10 past 12"), ("On page two the author says no.", "On page 2 the author says no."),
    ("Use `twelve at 4.30` and twelve pears.", "Use `twelve at 4.30` and 12 pears."),
    ("İzmir has twelve bridges.", "İzmir has 12 bridges."),
]
# Same facts, but _number_values reads the two sides differently: digits said one
# by one, years said in halves, ordinals (it skips them), a house number glued to a
# phone number, "3 hundred" (3 and 100 to it), "2.3 million" (2, 3 and 1000000), a
# spoken half and "oh five". The number each one must hold is checked by eye here.
OTHER_VALUES = [
    ("My number is 609-555-0184-89 Maple Lane, Springfield", "My number is 609-555-0184, 89 Maple Lane, Springfield"),
    ("609-555-018489 Maple Lane, Springfield", "609-555-0184, 89 Maple Lane, Springfield"),
    ("Call me at 6095550184.", "Call me at 609-555-0184."),
    ("Call me at six oh nine five five five oh one eight four.", "Call me at 609-555-0184."),
    ("It costs about 3 hundred dollars", "It costs about $300"),
    ("seven and a half percent", "7.5%"),
    ("two point three million", "2.3 million"), ("two million dollars", "$2 million"),
    ("nineteen eighty four", "1984"), ("twenty twenty six", "2026"), ("since nineteen oh five", "since 1905"),
    ("In twenty twenty we moved.", "In 2020 we moved."),
    ("January fifth", "January 5"), ("December twenty fifth twenty twenty six", "December 25, 2026"),
    ("issue 43 eight", "issue 438"), ("the code is oh four seven two", "the code is 0472"),
    ("room two oh four", "room 204"), ("at three oh five", "at 3:05"),
]
KEEP_BRIEF = [
    "No one came.", "Give me a second.", "One of the things I like", "Lunch was twelve fifty.",
    "I work nine to five.", "It cost a hundred dollars.", "a thousand total", "a couple hundred people",
    "Two thirds agreed.", "Just my two cents.", "That's the third time.", "I love Twenty One Pilots.",
    "At one point two people left.", "One, two, three, testing.", "a one-two punch",
    "He is in his twenties.", "twenty-something", "nine eleven", "Which one am I using?",
    "Take two, it's fine.", "the first two", "one by one", "Ten to one he's late",
    "We grew by 4.30 last year", "It's 5.10 miles", "version 3.30", "Python 3.12", "chapter 4.15", "$4.30",
    "at 4.30 percent", "at 3.50 a gallon", "192.168.1.10", "3.14", "a 4.30 average", "three thirty",
    "two dogs", "one of them", "one or two days", "Twelve people came.", "the fifth of March",
    "One, milk, two, eggs, three, bread.", "1. We fix it. 2. We ship it.",
    "Number one, check the logs. Number two, restart.", "First, .. Second, ..", "Step 1 Download",
    "See https://x.com/at/4.30 and twelve@x.com.", "Open twelve.pdf and file-twelve.txt.", "`at 4.30`",
]
KEEP_MORE = [
    "Upgrade to Python 3.12 tomorrow.", "We ship version 3.30 on Monday.", "at 10.15.20.30",
    "The rate fell from 4.30 to 3.80 last week.", "Interest rates are at 4.30 now.",
    "The stock closed at 4.30.", "Coffee was 3.50 today.", "We walked from 4.30 to 5.75 miles.",
    "Your order number is 6095550184.", "The tracking number is 6095550184.", "Total 6095550184 units.",
    "twenty-five-page reports", "the twenty first century", "a twenty second timeout",
    "ten and a half hours", "seven and a half hours", "nine out of ten doctors", "one in ten people",
    "nine or ten people", "between five and ten people", "an eight by ten photo", "It's fifty fifty.",
    "open twenty four seven", "a four oh four error", "We need to issue two refunds.",
    "We need to figure one out.", "The option one has is this.", "Hindsight is twenty twenty.",
    "It cost nineteen ninety nine.", "one dollar", "twelve fifty dollars", "half a million people",
    "one in a million", "He made one point two weeks ago.", "at four point three zero",
    "at three fifteen people arrived", "January first, second and third", "March second half",
    "two thousand and eight people", "Three thirty works.", "Ocean's Eleven",
    "One Hundred Years of Solitude", "ten, milk, eleven, eggs, twelve, bread", "Call me at nine.",
    "after nine eleven", "I bought it at seven eleven.", "hundred thousand people", "five o'clock",
    "Twenty five dollars is fine.", "my number one priority", "twenty odd people",
    "I have twenty fifteen minute calls.", "In room two people were waiting.", "On this page two are missing.",
    "At some stage one should stop.", "ten past nine", "call nine one one", "He is five ten.",
]


class Conversions(unittest.TestCase):
    def _check(self, cases):
        for src, want in cases:
            with self.subTest(src):
                self.assertEqual(tidy_numbers(src), want)
                self.assertEqual(tidy_numbers(want), want, "not idempotent")

    def test_from_the_brief(self):
        self._check(BRIEF)

    def test_more(self):
        self._check(MORE)

    def test_digits_said_one_by_one_and_other_shapes(self):
        self._check(OTHER_VALUES)


class LeftAlone(unittest.TestCase):
    def test_from_the_brief(self):
        for src in KEEP_BRIEF:
            with self.subTest(src):
                self.assertEqual(tidy_numbers(src), src)

    def test_more(self):
        self.assertGreaterEqual(len(KEEP_MORE), 25)
        for src in KEEP_MORE:
            with self.subTest(src):
                self.assertEqual(tidy_numbers(src), src)

    def test_line_breaks_and_empty(self):
        self.assertEqual(tidy_numbers(""), "")
        self.assertEqual(tidy_numbers("page one\n\ntwelve pears\n4.30\n\tat 4.30\n"),
                         "page 1\n\n12 pears\n4.30\n\tat 4:30\n")
        self.assertEqual(tidy_numbers("twenty\nfive pears"), "20\nfive pears")


class PhoneOnItsOwn(unittest.TestCase):
    def test_a_dictation_that_is_only_a_phone_number(self):
        for said, want in (("Six oh nine five five five oh one eight four", "609-555-0184"),
                           ("2125550184.", "212-555-0184.")):
            self.assertEqual(tidy_numbers(said), want)
        self.assertEqual(tidy_numbers("One two three four five six seven eight nine ten"),
                         "One two three four five six seven eight nine ten")


class Properties(unittest.TestCase):
    flow = flow

    def test_every_value_is_kept(self):
        values = self.flow._number_values
        for src, want in BRIEF + MORE:
            with self.subTest(src):
                self.assertEqual(values(src), values(tidy_numbers(src)))

    def test_every_quantity_reads_back(self):
        rng = random.Random(3)
        for n in [*range(10, 1200), *(rng.randrange(1200, 10**9) for _ in range(3000))]:
            said = _say(n)
            got = tidy_numbers(f"we saw {said} birds")
            if 2000 < n < 2100:                            # may be a year: left alone
                self.assertEqual(got, f"we saw {said} birds")
                continue
            num = re.fullmatch(r"we saw ([\d,]+)( million)? birds", got)
            self.assertTrue(num, got)
            self.assertEqual(int(num[1].replace(",", "")) * (10**6 if num[2] else 1), n, got)

    def test_every_clock_time(self):
        for h in range(1, 13):
            for m in range(1, 60):
                said = f"at {_say(h)} {'oh ' if m < 10 else ''}{_say(m)}"
                if (h, m) not in ((7, 11), (9, 11)):
                    self.assertEqual(tidy_numbers(said + " tonight"), f"at {h}:{m:02d} tonight")
                self.assertEqual(tidy_numbers(f"at {h}.{m:02d} tonight"), f"at {h}:{m:02d} tonight")

    def test_idempotent_on_word_salad(self):
        rng = random.Random(12)
        words = list(flow._EN_VAL) + (
            "point and and to or a in at by percent dollars dollar cents K people , . , p.m. am January "
            "March room step code number call is the version first fifth 5 10 3.30 4.15 43 2026 half tomorrow "
            "for i from between 6095550184 out of $5 - on monday miles").split()
        for _ in range(20_000):
            s = " ".join(rng.choices(words, k=rng.randint(2, 9)))
            s = s.replace(" ,", ",").replace(" .", ".").replace(" - ", "-")
            once = tidy_numbers(s)
            self.assertEqual(tidy_numbers(once), once, s)

    def test_speed(self):
        text = ("We had three calls and the meeting is at 4.30 tomorrow, so I need twelve copies by eight "
                "thirty and about two hundred fifty dollars. One of them said it went well, and nobody else "
                "had anything to add about the plan for January fifth. Please tell the others that we will "
                "be late again. ") * 10
        none = "We should walk about a big plan again as all is back, and a man had said how it went. " * 27
        self.assertGreater(len(text.split()), 500)
        self.assertGreater(len(none.split()), 500)
        self.assertEqual(tidy_numbers(none), none)
        busy, idle = _best(text), _best(none)
        print(f"\n500 words: {busy * 1e6:.0f} us with 60 numbers, {idle * 1e6:.0f} us with none")
        self.assertLess(busy, 0.006)      # 0.8 ms alone, more than twice that beside 20 other suites
        self.assertLess(idle, 0.0004)

    def test_no_catastrophic_backtracking(self):
        rng = random.Random(1)
        hard = {
            "salad": " ".join(rng.choices([*flow._EN_VAL, "and", "point", "to", "or"], k=5000)),
            **{" ".join(p): " ".join(p * (5000 // len(p))) for p in (
                ["hundred", "and"], ["six"], ["one", "to"], ["at", "4.30"], ["1"], ["1", "1", "1", "1", "one"],
                ["two", "hundred", "and", "five", "hundred"], ["five", "dollars", "and", "six"])},
            "hyphens": "twelve-" * 5000, "digits": "1" * 30_000, "spaces": "five" + " " * 30_000 + "x",
            "ticks": "`" * 5001 + "one",
        }
        for name, text in hard.items():
            with self.subTest(name):
                self.assertLess(_best(text, 2), 0.5)        # (0.03 s alone)


def _best(text: str, n: int = 30) -> float:
    best = 9.0
    for _ in range(n):
        t = time.perf_counter()
        tidy_numbers(text)
        best = min(best, time.perf_counter() - t)
    return best


def _say(n: int) -> str:
    """12345 -> "twelve thousand three hundred forty five"."""
    small = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen " \
            "fifteen sixteen seventeen eighteen nineteen".split()
    tens = "twenty thirty forty fifty sixty seventy eighty ninety".split()
    for size, word in ((10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{_say(n // size)} {word}" + (f" {_say(n % size)}" if n % size else "")
    return small[n] if n < 20 else tens[n // 10 - 2] + (f" {small[n % 10]}" if n % 10 else "")


if __name__ == "__main__":
    unittest.main()

"""A mail in any app: a greeting at the start and the name of the one who wrote it at the end. And where a
long dictation may be cut into paragraphs. Only the text rules, no model."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

CFG = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "learn_vocab": False}
CHROME = {"app": "Google Chrome", "bundle_id": "com.google.Chrome"}
MAIL = {"app": "Mail", "bundle_id": "com.apple.mail"}


def typed(said: str, context: dict = CHROME, you: tuple = ("", "")) -> str:
    with mock.patch.object(flow, "_your_own_name", lambda: you):
        return str(flow.clean(said, CFG, dict(context)))


class WhoSignsTests(unittest.TestCase):
    def test_a_name_behind_the_sign_off_makes_a_mail(self):
        body = "That works for me. I'll bring the contracts."
        for bye, end in (("Best, Paul.", "Best,\nPaul"), ("With best regards, Paul Miller.", "With best regards,\nPaul Miller"),
                         ("Thanks for your help. Paul.", "Thanks for your help,\nPaul"),
                         ("Have a great weekend. Paul.", "Have a great weekend,\nPaul"),
                         ("See you on Thursday, Paul.", "See you on Thursday,\nPaul"),
                         ("Thanks and best regards, Paul.", "Thanks and best regards,\nPaul"),
                         ("Love, Paul and the kids.", "Love,\nPaul and the kids")):
            with self.subTest(bye=bye):
                self.assertEqual(typed(f"Hi Rachel, {body[0].lower() + body[1:]} {bye}"), f"Hi Rachel,\n\n{body}\n\n{end}")
        self.assertEqual(typed("Hi Rachel, that works. Best, Paul."), "Hi Rachel,\n\nThat works.\n\nBest,\nPaul")

    def test_it_may_hang_on_the_last_sentence(self):
        for said, last, bye in (("I mean that best. Paul.", "I mean that.", "Best"),
                                ("I'll send the invite this afternoon best Paul.", "I'll send the invite this afternoon.", "Best"),
                                ("Let me know if you have any questions, thanks, Paul.",
                                 "Let me know if you have any questions.", "Thanks"),
                                ("Can you send it by Friday thank you. Paul.", "Can you send it by Friday?", "Thank you"),
                                ("Let me know if that works best regards. Paul.", "Let me know if that works.", "Best regards")):
            with self.subTest(said=said):
                self.assertEqual(typed("Hi everyone, the office is closed. " + said),
                                 f"Hi everyone,\n\nThe office is closed. {last}\n\n{bye},\nPaul")

    def test_best_without_its_t(self):
        # Only in front of your own name: Bess is somebody, too.
        said = "Hi Rachel, Thursday works. I'll send an invite. Bess Torsten."
        self.assertEqual(typed(said, you=("Thorsten", "")), "Hi Rachel,\n\nThursday works. I'll send an invite.\n\nBest,\nThorsten")
        self.assertEqual(typed("Hi Rachel, Thursday works. Best, Bess Miller."),
                         "Hi Rachel,\n\nThursday works.\n\nBest,\nBess Miller")
        for said in ("My favorite aunt is Bess. Bess Miller.", "Hi Rachel, one more guest for Friday. Bess Miller.",
                     "Hi Rachel, I finally met your aunt. Bess Truman."):
            with self.subTest(said=said):
                self.assertEqual(typed(said, you=("Thorsten", "Lindqvist")), said)

    def test_what_looks_like_a_name_and_is_none(self):
        for said in ("Hi Anna, we'll be there around noon. Looking forward to the game. Go Eagles.",
                     "Hi Anna, the kids loved it. Thank you so much. Merry Christmas.",
                     "Hi Anna, we went to the beach today. Best Day Ever!", "Hi Anna, the tickets are booked. See you Friday. Cheers.",
                     "Hi Anna, I booked the hotel. See you in Austin, Texas.",
                     "Hi Anna, we moved the dinner. See you in the fall. October.",
                     "Hi Anna, enjoy the trip. Have a great time in Portland, Oregon."):
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)
        self.assertEqual(typed("Hi Anna, the bags are in the car. Have a great weekend. Dad."),
                         "Hi Anna,\n\nThe bags are in the car.\n\nHave a great weekend,\nDad")
        self.assertEqual(typed("Hi Mr. Patel the water is still brown. Can somebody come by?"),
                         "Hi Mr. Patel the water is still brown. Can somebody come by?")

    def test_words_that_belong_to_the_sentence_stay_there(self):
        for said in ("Hi Rachel, do whatever you think is best. Paul can help you with it.",
                     "Hi Rachel, the blue one is nice. I like that best. Paul.",
                     "Hi Rachel, let me know which day works best. Paul.",
                     "Hi Rachel, we had four teachers and she explains it best. Paul.",
                     "Hi Rachel, of all the brothers he cooks best. Paul.", "Hi Rachel, you said it best. Paul.",
                     "Hi Rachel, please give him my best regards, Paul.",
                     "Hi Rachel, if you see Anna, tell her thanks. Paul.",
                     "Hi Rachel, guess where I got the TV. Best Buy.",
                     "Write a mail to Rachel that I can't come. Sign it with best regards, Paul.",
                     "I wanted to say thanks, Paul."):
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)

    def test_a_greeting_without_a_name(self):
        said = ("Hello, I ordered a pair of boots in November, and what came yesterday was a pair of sandals. The order "
                "number is 88213. I'd like the right boots by the end of the week. I've attached a photo of the box.")
        for bye in ("Thank you. Paul.", "Thank you, Paul."):
            self.assertEqual(typed(f"{said} {bye}"), said.replace("Hello, ", "Hello,\n\n") + "\n\nThank you,\nPaul")
        self.assertEqual(typed("Hello, is there still room for six? Best regards, Paul."),
                         "Hello,\n\nIs there still room for six?\n\nBest regards,\nPaul")
        # Said TO somebody, or too little to tell.
        for said in ("Hey, can you get milk on the way home? We're all out. Thanks, Mom.",
                     "Hi, I'd like a large pizza with mushrooms. Can you deliver it? Thanks, Mark."):
            self.assertEqual(typed(said), said)

    def test_thanks_to_the_one_you_talk_about(self):
        said = "Hi everyone, Tom fixed the server last night. It's all back up now. Thanks, Tom."
        self.assertEqual(typed(said), said)
        self.assertEqual(typed(said, MAIL), "Hi everyone,\n\nTom fixed the server last night. It's all back up now.\n\n"
                                            "Thanks, Tom.")
        self.assertEqual(typed("Hi everyone, this is Tom from IT. The server is back up. Thanks, Tom."),
                         "Hi everyone,\n\nThis is Tom from IT. The server is back up.\n\nThanks,\nTom")

    def test_no_greeting(self):
        self.assertEqual(typed("Sounds good, I'll be there at three. Best, Paul."),
                         "Sounds good, I'll be there at three.\n\nBest,\nPaul")
        for said in ("That was a great talk. Thanks, Bob.", "I'll see you tomorrow. Take care, Anna.",
                     "We watched the awards last night. Best Director.", "He signed it like this. Sincerely, Paul.",
                     "What should I write at the end? Best, Paul.", "My favorite movie is an easy one. Love, Simon.",
                     "Good, Anna. Better, Tom. Best, Paul.",
                     "Rank the players. Worst, Kyle. Second best, Marcus. Best, Jordan."):
            self.assertEqual(typed(said), said)

    def test_to_whom_it_may_concern_and_a_ps(self):
        self.assertEqual(typed("To whom it may concern, Anna worked for us from May to October. She was always on time. "
                               "Sincerely, Paul Miller. P.S. Call me if you have questions."),
                         "To whom it may concern,\n\nAnna worked for us from May to October. She was always on time.\n\n"
                         "Sincerely,\nPaul Miller\n\nP.S. Call me if you have questions.")


class ParagraphTests(unittest.TestCase):
    def starts(self, text, *pauses):
        return [" ".join(p.split()[:3]) for p in flow._paragraphs(text, pauses)]

    def test_a_short_sentence_is_not_cut_off_from_what_explains_it(self):
        self.assertEqual(self.starts(
            "I want you to go over how we handle support because right now it's a mess and it's mostly my fault. Messages "
            "come in from four different places. We have email, we have the shop, and we have the little chat bubble on the "
            "site. For some reason people also text my personal number. Nobody knows who's answering what. So some "
            "customers get three replies and some get none.", ((["places"], ["we", "have"]))), ["I want you"])

    def test_nor_what_takes_the_last_sentence_back(self):
        text = ("I just wanted to reach out and see what you're doing this weekend. I would love to go and play golf, or "
                "maybe go and get lunch somewhere in the city. And then I was thinking we could drive out to the lake. "
                "{} I was thinking we could go to the club and play a nice round over there. And I can invite some "
                "friends too, if you'd be down for that.")
        for word in ("Actually,", "However,", "Instead,"):
            self.assertEqual(self.starts(text.format(word), ((["lake"], [word[:-1].lower(), "i"]))), ["I just wanted"])

    def test_a_new_point_opens_a_paragraph(self):
        text = ("We made the same mistake with two different suppliers, one in March and one in August, because nobody "
                "remembered why the first one went wrong. Now we keep a list of what happened, what it cost us, and what "
                "we'll do next time. I read it before every big decision. {} Every book says it, and every podcast says "
                "it, and I heard all of it before I started. But there's a difference between knowing something and "
                "having it cost you four thousand dollars and a summer. I had to pay for it before I believed it, and "
                "I wouldn't be surprised if you have to pay for it as well.")
        for new in ("The funny part is that none of this is new.", "The real problem is that none of this is new."):
            self.assertEqual(self.starts(text.format(new))[1:], [" ".join(new.split()[:3])])


class ThingsToDoTests(unittest.TestCase):
    def test_things_to_do_is_a_title(self):
        for when in ("this weekend", "before the trip", "on Monday"):
            self.assertEqual(typed(f"Things to do {when}. Clean the garage, fix the bike, and call Grandma."),
                             f"Things to do {when}:\n- Clean the garage\n- Fix the bike\n- Call Grandma")
        for said in ("Things to do in Austin. We went kayaking, ate barbecue, and saw the bats.",
                     "I don't know what to do. Call him, text him, or wait."):
            self.assertEqual(typed(said), said)


if __name__ == "__main__":
    unittest.main()

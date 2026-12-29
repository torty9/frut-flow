"""Your own name where it must stand, titles in front of a name, and what you taught in other
spellings. The inputs are what the speech model writes for 100 first names under a mail, read by
ten voices, and what it wrote in 120 texts read aloud by a user."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "learn_vocab": False}
MAIL = {"app": "Mail", "bundle_id": "com.apple.mail"}


def typed(text, you=("Thorsten", "Lindqvist"), context=None, taught=None, words=(), **cfg):
    with mock.patch.object(flow, "_your_own_name", lambda: you), \
            mock.patch.object(flow, "load_corrections", lambda: dict(taught or {})), \
            mock.patch.object(flow, "distinctive_terms", lambda *_a, **_k: list(words)):
        return str(flow.clean(text, {**BASIC, **cfg}, context or {}, undo=True))


LETTER = "Hi Rachel, the report is ready and I will send it tomorrow. Please look at page two first. "


class SignOffTests(unittest.TestCase):
    def signs(self, heard, you, last="", bye="Best,"):
        self.assertTrue(typed(f"{LETTER}{bye} {heard}.", (you, last)).endswith(f"\n{you}"),
                        typed(f"{LETTER}{bye} {heard}.", (you, last)))

    def test_it_is_you(self):
        for heard, you in (
                ("Torsten", "Thorsten"), ("Dorsten", "Thorsten"), ("Torsen", "Thorsten"), ("Eric", "Erik"),
                ("John", "Jon"), ("Sarah", "Sara"), ("Caitlin", "Kaitlyn"), ("Krista", "Krysta"),
                ("Annika", "Anika"), ("Mateo", "Matteo"), ("Zophia", "Zofia"), ("Niam", "Niamh"),
                ("Agnieshka", "Agnieszka"), ("Dimitri", "Dmitri"), ("Stefan", "Stephan"),
                ("Kwam", "Kwame"), ("Jaden", "Jayden"), ("Syabhan", "Siobhan"), ("Mehmed", "Mehmet"),
                ("Jose", "José"), ("Mackenzie", "MacKenzie")):
            for bye in ("Best,", "Thanks,", "Kind regards,", "Cheers,"):
                with self.subTest(heard=heard, bye=bye):
                    self.signs(heard, you, bye=bye)

    def test_as_the_owner_said_it(self):
        self.assertTrue(typed("Hi everyone, the office is closed on Friday. Thank you all for an incredible year. "
                              "I mean that best. Dorsten.").rstrip(".").endswith("Thorsten"))
        self.assertTrue(typed("Hey Jeff, the site is done. I'll send you those changes soon. Thanks. Torsten."
                              ).endswith("Thanks,\nThorsten"))
        self.assertTrue(typed("Let me know which one works. Dorsten.", context=MAIL).rstrip(".").endswith("Thorsten"))
        self.assertTrue(typed("Hi Anna, the invoice is attached. See you tomorrow. Torsten.").rstrip(".").endswith("Thorsten"))

    def test_the_end_of_best_is_lost(self):
        self.assertTrue(typed(LETTER + "Bess Torsten.").endswith("\n\nBest,\nThorsten"))
        self.assertTrue(typed(LETTER + "Bess Tom.", ("Tom", "Lee")).endswith("\n\nBest,\nTom"))
        self.assertTrue(typed(LETTER + "Bess Miller.").endswith("Bess Miller."))

    def test_with_your_last_name(self):
        self.assertEqual(typed("It was made by Torsten lindqvist, the maker of the app."),
                         "It was made by Thorsten Lindqvist, the maker of the app.")
        self.assertEqual(typed("My name is Torsten Lindkvist and I live here."),
                         "My name is Thorsten Lindqvist and I live here.")
        self.assertTrue(typed(LETTER + "Best regards, Torsten Lindkvist.").endswith("\nThorsten Lindqvist"))
        self.assertEqual(typed("My name is Eric and I have a question.", ("Erik", "Smith")),
                         "My name is Erik and I have a question.")

    def test_somebody_else(self):
        for heard, you in (("Kirsten", "Karsten"), ("Steve", "Steven"), ("Alex", "Alexa"), ("Anna", "Anne-Marie"),
                           ("Mike", "Michael"), ("Riya", "Priya"), ("Bill", "Will"), ("Maria", "Mario"),
                           ("Martin", "Marvin"), ("Elena", "Olena"), ("Christina", "Christian"), ("Lena", "Lina"),
                           ("Carsten", "Thorsten"), ("Kirsten", "Thorsten"), ("Danny", "Daniel"), ("Tim", "Tom")):
            with self.subTest(heard=heard, you=you):
                self.assertTrue(typed(f"{LETTER}Best, {heard}.", (you, "")).endswith(f"\n{heard}"))

    def test_a_name_that_only_looks_alike(self):
        # In a family they share the last name, too: Michael and Michelle Brown, John and Joan Smith.
        for heard, you in (("Michelle", "Michael"), ("Danielle", "Daniel"), ("Joan", "John"), ("Jake", "Jack"), ("Jan", "Jane"),
                           ("Cathy", "Katie"), ("Justine", "Justin"), ("Simone", "Simon"), ("Gabrielle", "Gabriel"),
                           ("Kat", "Kate"), ("Dane", "Dan"), ("Don", "Dawn"), ("Marie", "Mary"), ("Louis", "Luis"),
                           ("Eileen", "Allen"), ("Lauren", "Laurel")):
            with self.subTest(heard=heard, you=you):
                self.assertTrue(typed(f"{LETTER}Best, {heard}.", (you, "Brown")).endswith(f"\n{heard}"))
                for said in (f"I booked the table for {heard} Brown.", f"My name is {heard} and I have a question."):
                    self.assertEqual(typed(said, (you, "Brown")), said)
        for said, you in (("Robyn Hayes is my cousin.", ("Robin", "Hayes")), ("This is my wife, Toni Marsh.", ("Tony", "Marsh")),
                          ("The tickets are for Jon Smith and John Smith.", ("John", "Smith"))):
            with self.subTest(said=said):
                self.assertEqual(typed(said, you), said)

    def test_the_one_who_is_thanked(self):
        for said in ("Hi team, Jon fixed the server last night. It is all back up now. Thanks, Jon.",
                     "Hi all, big thanks to Jon for staying late. Thank you, Jon.",
                     "Hey Jon, can you send me the file? Thanks, Jon."):
            with self.subTest(said=said):
                self.assertEqual(typed(said, ("John", "Baker")), said)
        self.assertTrue(typed("Hi Dana, I asked Erik to help you with the couch. Thanks, Erik.", ("Eric", "")).endswith("Erik"))

    def test_a_name_alone_may_be_the_answer(self):
        for said in ("Hi Anna, only one person signed up for Saturday. Erik.", "Hi team, we have a winner. Erik."):
            with self.subTest(said=said):
                self.assertEqual(typed(said, ("Eric", "Miller")), said)

    def test_my_name_is_somebody_elses_line(self):
        for said in ("She said, my name is Sara without an H.", "Hi Nina, she said, my name is Sara.", "My name is Sara without the H.",
                     "The song starts with my name is Sara and I live in a tree."):
            with self.subTest(said=said):
                self.assertEqual(typed(said, ("Sarah", "Chen")), said)

    def test_only_where_your_name_must_stand(self):
        for said in ("I talked to Torsten about it.", "Torsten called and wants his money back.",
                     "Can you send me that file? Thanks, Torsten.", "You will love Torsten.",
                     "Hey, are you coming tonight? Thanks, Torsten.", "I met Torsten Peters at the fair.",
                     "The best one was Torsten.", "Torsten's plan is better than mine."):
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)
        for said, end in (("Hi Torsten, I read your notes. They are great. Thanks, Torsten.", "Torsten."),
                          ("Hi Mom, you are going to love Torsten.", "Torsten."),
                          ("Hi all, guess who called me today. Torsten.", "Torsten."),
                          ("Hi all, who should I ask about it? Torsten.", "Torsten."),
                          ("Hi all, the new guy starts today. He is named Torsten.", "Torsten.")):
            with self.subTest(said=said):
                self.assertTrue(typed(said).endswith(end), typed(said))

    def test_a_mail_to_your_namesake(self):
        said = "Hi Torsten, thanks for the numbers. I will look at them tomorrow. Best, Torsten."
        want = "Hi Torsten,\n\nThanks for the numbers. I will look at them tomorrow.\n\nBest,\nThorsten"
        self.assertEqual(typed(said), want)
        self.assertEqual(typed(said, context={**MAIL, "names": ["Torsten"]}), want)
        # ... and John's mail to Jon still greets Jon.
        got = typed("Hi John, thanks for the numbers. I will look at them tomorrow. Best, John.",
                    ("John", "Smith"), {**MAIL, "names": ["Jon"]})
        self.assertTrue(got.startswith("Hi Jon,") and got.rstrip(".").endswith("John"), got)

    def test_a_word_is_no_name(self):
        for said, you in (("Mark brown the onions first.", ("Mark", "Brown")),
                          ("Hi team, please finish the slides and mark them as done.", ("Marc", "Page")),
                          ("Hi Tom, take care of the dog.", ("Doug", "")), ("I will do my best. Will", ("Bill", "")),
                          ("Dear all, thank you. Dawn is at six.", ("Don", ""))):
            with self.subTest(said=said):
                self.assertEqual(typed(said, you).replace("\n\n", " ").replace("all, T", "all, t"), said)

    def test_learned_under_a_mail_it_stays_there(self):
        # "Kaitlyn" is learned after two mails. Your colleague Caitlin keeps her name.
        self.assertEqual(typed("I asked Caitlin about it.", ("Kaitlyn", "Fox"), words=["Kaitlyn"]),
                         "I asked Caitlin about it.")
        self.assertEqual(typed("I asked Jaden about it.", ("Jayden", "Fox"), words=["Jayden"]), "I asked Jaden about it.")
        self.assertEqual(typed("I asked Dorsten about it.", words=["Thorsten"]), "I asked Thorsten about it.")

    def test_what_you_taught_wins(self):
        self.assertTrue(typed(LETTER + "Best, Torsten.", taught={"Torsten": "T. P."}).endswith("T. P."))

    def test_switched_off(self):
        said = LETTER + "Best, Torsten."
        self.assertTrue(typed(said, fuzzy_correct=False).endswith("Torsten"))
        self.assertTrue(typed(said, ("", "")).endswith("Torsten"))

    def test_the_account(self):
        for name, want in (("Thorsten Lindqvist", ("Thorsten", "Lindqvist")), ("Lindqvist, Thorsten", ("Thorsten", "Lindqvist")),
                           ("Dr. Anna Lena Berg", ("Anna", "Berg")), ("thorsten", ("Thorsten", "")),
                           ("SARA COOK", ("Sara", "Cook")), ("Anne-Marie O'Brien", ("Anne-Marie", "O'Brien")),
                           ("Mac User", ("", "")), ("Administrator", ("", "")), ("The Smiths", ("", "")),
                           ("", ("", "")), ("José Núñez", ("José", "Núñez")), ("x", ("", "")), ("123", ("", ""))):
            with self.subTest(name=name):
                self.assertEqual(flow._name_parts(name), want)
        flow._your_own_name()                # never raises


class DoctorTests(unittest.TestCase):
    def test_in_front_of_a_name(self):
        for said, want in (
                ("Tell Joaquin that Annika's flight got moved and ask Doctor Nguyen if Thursday still works.",
                 "Tell Joaquin that Annika's flight got moved and ask Dr. Nguyen if Thursday still works."),
                ("Doctor Kim called about the results.", "Dr. Kim called about the results."),
                ("Did Doctor Martin's office call back?", "Did Dr. Martin's office call back?"),
                ("Send it to Doctor Ramirez and Doctor Lee.", "Send it to Dr. Ramirez and Dr. Lee."),
                ("Could you book Doctor O'Brien for the kids?", "Could you book Dr. O'Brien for the kids?"),
                ("Is Doctor Joaquin Reyes free on Monday?", "Is Dr. Joaquin Reyes free on Monday?"),
                ("Hello, Doctor Patel, how are you?", "Hello, Dr. Patel, how are you?")):
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)

    def test_not_without_one(self):
        for said in ("Doctor Who is on tonight.", "Doctor Strange is my favorite movie.", "The doctor said it was fine.",
                     "My doctor Nguyen said I should rest.", "I need a Doctor.", "Call the Doctor Monday morning.",
                     "She wants to be a doctor and he wants to be a professor.", "The Witch Doctor Records label is new.",
                     "Professor Miller moved the exam.", "Doctors Without Borders is hiring.", "Yes, Doctor, I will.",
                     "I have a Doctor Appointment at three.", "The Doctor Shortage is getting worse.",
                     "She got her Doctor Degree in May.", "I called the Doctor Twice."):
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)


class TitleOrderTests(unittest.TestCase):
    def test_what_you_taught_wins(self):
        self.assertEqual(typed("Ask Doctor Win about it.", taught={"Doctor Win": "Doctor Nguyen"}), "Ask Doctor Nguyen about it.")
        self.assertEqual(typed("Ask Doctor Kim about it.", fuzzy_correct=False), "Ask Doctor Kim about it.")
        self.assertEqual(typed("Ask Doctor Kim about it.", cleanup="none"), "Ask Doctor Kim about it.")


class WordListTests(unittest.TestCase):
    """What the app learned from your dictations must not write over other people's names."""
    def test_another_name_stays(self):
        for heard, yours in (("Mateo", "Mayte"), ("Matteo", "Mayte"), ("Maddie", "Mayte"), ("Math", "Mayte"), ("Made", "Mateo"), ("Source", "Saoirse"),
                             ("Kristina", "Krista"), ("Kristine", "Krista"), ("Krystal", "Krista"), ("Kirsten", "Karsten"),
                             ("Hayden", "Jayden"), ("Riya", "Priya"), ("Teresa", "Tyrese"), ("Sophia", "Zofia")):
            with self.subTest(heard=heard, yours=yours):
                said = f"I had lunch with {heard} and Bob."
                self.assertEqual(typed(said, words=[yours]), said)
                self.assertEqual(typed(said, context={"terms": [yours]}), said)

    def test_yours_misheard_is_put_right(self):
        for heard, yours in (("Versal", "Vercel"), ("Superbase", "Supabase"), ("Syabhan", "Siobhan"), ("Zophia", "Zofia"),
                             ("Kwam", "Kwame"), ("Agnieska", "Agnieszka"), ("Dimitri", "Dmitri"), ("Mehmed", "Mehmet"),
                             ("Caitlin", "Kaitlyn"), ("Jaden", "Jayden"), ("Mateo", "Matteo")):
            with self.subTest(heard=heard, yours=yours):
                self.assertEqual(typed(f"I had lunch with {heard} and Bob.", words=[yours]),
                                 f"I had lunch with {yours} and Bob.")


class PresidentTests(unittest.TestCase):
    def test_one_of_many(self):
        self.assertEqual(typed("They argued about how to choose a President, and most of them left."),
                         "They argued about how to choose a president, and most of them left.")
        for said in ("I read a President Lincoln biography.", "There is a President's Day sale.",
                     "The President spoke at noon.", "President Lincoln was tall."):
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)


class TaughtTests(unittest.TestCase):
    TAUGHT = {"snow text": "SnowTex", "Jobot": "JoeBot", "Jo": "Joe", "fruit energy": "früt energy", "UTE": "UT",
              "Frasley": "phrasely", "cloud code": "Claude Code", "post gress": "Postgres"}

    def test_in_other_spellings(self):
        for said, want in (
                ("Look at the Sno-text brand.", "Look at the SnowTex brand."),
                ("Open the Snowtex folder.", "Open the SnowTex folder."),
                ("The sno text logo is on it.", "The SnowTex logo is on it."),
                ("Our Sno-Tex automations are fine.", "Our SnowTex automations are fine."),
                ("The Snow Tex update is late.", "The SnowTex update is late."),
                ("Put it in the snow-text sheet.", "Put it in the SnowTex sheet."),
                ("SnowText's page is live.", "SnowTex's page is live."),
                ("Ask the Joebot.", "Ask the JoeBot.")):
            with self.subTest(said=said):
                self.assertEqual(typed(said, taught=self.TAUGHT), want)

    def test_other_words_stay(self):
        for said in ("The snow tax is high.", "The snow test failed.", "Go to snowtex.com and check.",
                     "It is a low text on the snow.", "A cup of joe at the ball.", "He fought fiercely.",
                     "Fruit and energy bars.", "Our fruit is fresh.", "We post grass seed.", "The cloud coat is grey."):
            with self.subTest(said=said):
                self.assertEqual(typed(said, taught=self.TAUGHT), said)

    def test_only_with_names_on(self):
        self.assertEqual(typed("The sno text logo.", taught=self.TAUGHT, fuzzy_correct=False), "The sno text logo.")


if __name__ == "__main__":
    unittest.main()

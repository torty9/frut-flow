"""What somebody dictates to an AI assistant all day: tools and products the speech model has never
heard of ("eleven labs", "clawed", "the GB ten"), letters said one by one, a grade, "the kitchen
slash dining room", and slips that were left standing. The inputs are what the engine writes for them."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("FRUTFLOW_TEST", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

BASIC = {**flow.DEFAULT_CONFIG, "cleanup": "basic", "learn_vocab": False}


def typed(text, cfg=BASIC):
    with mock.patch.object(flow, "apply_corrections", side_effect=lambda s: s):
        return str(flow.clean(text, cfg, {}, undo=True))


class _Cases(unittest.TestCase):
    def becomes(self, *cases):
        for said, want in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said), want)

    def stays(self, *cases):
        for said in cases:
            with self.subTest(said=said):
                self.assertEqual(typed(said), said)


class ToolTests(_Cases):
    def test_elevenlabs(self):
        self.becomes(("I made the voice with eleven labs.", "I made the voice with ElevenLabs."),
                     ("The 11 Labs app crashed twice today.", "The ElevenLabs app crashed twice today."),
                     ("Can 11 labs whisper in that voice?", "Can ElevenLabs whisper in that voice?"),
                     ("Eleven Labs is expensive.", "ElevenLabs is expensive."),
                     ("Use the eleven labs API.", "Use the ElevenLabs API."))
        self.stays("We sent the samples to 11 labs.",
                   "There are 11 labs in the building.",
                   "Eleven labs were closed for safety reasons.",
                   "The study was run in 11 labs across Europe.",
                   "I toured the 11 labs on campus.",
                   "All 11 labs have to close by May.",
                   "I have to finish 11 labs by Friday.",
                   "Eleven labs account for most of the tests.")

    def test_claude(self):
        self.becomes(("Use the clawed app and my clawed account.", "Use the Claude app and my Claude account."),
                     ("She writes her letters through Clawed.", "She writes her letters through Claude."),
                     ("I gave it to clawed and it worked.", "I gave it to Claude and it worked."),
                     ("Did you ever try clawed in chrome?", "Did you ever try Claude in Chrome?"),
                     ("How does clogged code work?", "How does Claude Code work?"),
                     ("Ask clawed or ChatGPT for a recipe.", "Ask Claude or ChatGPT for a recipe."))
        self.stays("The cat clawed the couch again.",
                   "He clawed his way back into the game.",
                   "She got clawed by the kitten.",
                   "They have clawed back most of the money.",
                   "The bathtub stands on clawed feet.",
                   "Clawed by a bear, he still finished the race.",
                   "The drain is clogged again.",
                   "There was a cloud in Chrome yellow.")

    def test_models(self):
        self.becomes(("One haiku agent is enough for two opus agents.", "One Haiku agent is enough for two Opus agents."),
                     ("Switch to sonnet five point six.", "Switch to Sonnet 5.6."),
                     ("Go back to haiku for the easy ones, the opus agent is too slow.",
                      "Go back to Haiku for the easy ones, the Opus agent is too slow."),
                     ("Their mini max H three is new.", "Their MiniMax H3 is new."),
                     ("Let's use Quen three-point-five.", "Let's use Qwen 3.5."))
        self.stays("He wrote a sonnet about the sea.", "It was his magnum opus.",
                   "She told me a fable about a fox.", "I wrote a haiku for my mom.",
                   "The model read a sonnet at the show.",
                   "We used the minimax algorithm for the game.")

    def test_hardware(self):
        self.becomes(("Is the GB ten loud?", "Is the GB10 loud?"),
                     ("We got a GB 10 for the office.", "We got a GB10 for the office."),
                     ("Would you notice it on an M five Ultra?", "Would you notice it on an M5 Ultra?"),
                     ("My M four Max is slower than your M five.", "My M4 Max is slower than your M5."),
                     ("I want a three D printer.", "I want a 3D printer."),
                     ("Can you three-d print the box?", "Can you 3D print the box?"),
                     ("Show me the floor plan in three D.", "Show me the floor plan in 3D."))
        self.stays("I need three D batteries for the flashlight.",
                   "He got three D's on his report card.",
                   "Table three D is free.",
                   "The file is 20 GB, 10 times bigger than before.",
                   "Take the M four to London.")

    def test_dictation_apps(self):
        self.becomes(("Compare it with whisper flow.", "Compare it with Wispr Flow."),
                     ("The Fruit Flow window is too small.", "The früt Flow window is too small."),
                     ("Open fruit flow and look at the log.", "Open früt Flow and look at the log."),
                     ("Fruit Flow runs in the menu bar.", "früt Flow runs in the menu bar."))
        self.stays("A whisper flows through the room.",
                   "The whisper flow through the hall was eerie.",
                   "The fruit flow from the farm to the store takes 2 days.",
                   "Let the fruit flow down the belt.",
                   "Fruit flows into the bin.")

    def test_others(self):
        self.becomes(("Can it run Aceto Corsa?", "Can it run Assetto Corsa?"),
                     ("Host it on Cloudfair or Vercel.", "Host it on Cloudflare or Vercel."),
                     ("Put it through GPT zero.", "Put it through GPTZero."),
                     ("Does it work with the Aura Ring?", "Does it work with the Oura Ring?"),
                     ("Upload it to Webinar Geek.", "Upload it to WebinarGeek."),
                     ("Print both P Dfs before noon.", "Print both PDFs before noon."),
                     ("Make the globe with 3JS.", "Make the globe with Three.js."))
        self.stays("She has a calm aura around her.", "He's such a webinar geek.",
                   "The cloud flared up behind the mountain.",
                   "There are 3 JS files in the folder.", "My next JS project is small.",
                   "Buy me an aura ring light.")


class LetterTests(_Cases):
    def test_letters_said_one_by_one(self):
        self.becomes(("I fly with K L M on Sunday.", "I fly with KLM on Sunday."),
                     ("Look at the N A S A site.", "Look at the NASA site."),
                     ("The P D F I sent is old.", "The PDF I sent is old."),
                     ("On the T V I saw a show.", "On the TV I saw a show."))
        self.stays("Options B C D are wrong.", "The answer is B C D and E.",
                   "It's spelled T H O M.", "The letters K L M are on the wall.",
                   "The progression is G C D.")

    def test_a_cut_off_first_letter_goes(self):
        self.becomes(("I want a cup of c coffee.", "I want a cup of coffee."),
                     ("We have a g garden behind the house.",
                      "We have a garden behind the house."),
                     ("They began m moving the boxes.", "They began moving the boxes."),
                     ("The dog jumped o over the fence.", "The dog jumped over the fence."))
        self.stays("Let's go with plan b because it's cheaper.",
                   "She has a vitamin d deficiency.",
                   "Get the hepatitis b booster.",
                   "Run a t test on the data.",
                   "It has an s shape.",
                   "We tried it n number of times.",
                   "Write it in c code.",
                   "Play a c chord.",
                   "Option c could work.",
                   "It is a graph of n nodes.")

    def test_grades(self):
        self.becomes(("Does a C plus and an A minus give me a B plus?", "Does a C+ and an A- give me a B+?"),
                     ("She got a B plus in chemistry.", "She got a B+ in chemistry."))
        self.stays("A plus B equals C.", "We need plan A plus plan B.", "He wrote a C plus plus program.",
                   "Vitamin A plus vitamin D is fine.", "It has a plus side.",
                   "Knowing Spanish is a plus.", "The view is a plus and the price is a minus.",
                   "That was a plus for us.")

    def test_slash_between_two_names_of_a_thing(self):
        self.becomes(("Paint the kitchen slash dining room.", "Paint the kitchen/dining room."),
                     ("She is the owner slash manager.", "She is the owner/manager."),
                     ("Send me any questions slash comments by Friday.",
                      "Send me any questions/comments by Friday."))
        self.stays("The bank will slash jobs next year.",
                   "The new law could slash emissions in half.",
                   "The company plans to slash the budget.",
                   "The government slash taxes every four years.",
                   "The boss wants to slash my hours.",
                   "Watch the knife slash through the paper.",
                   "He had a slash on his arm.")


class SlipTests(_Cases):
    def test_no_comma_in_front_of_everything(self):
        self.becomes((", open the window so we get some air.", "Open the window so we get some air."),
                     (", did you feed the cat?", "Did you feed the cat?"))

    def test_a_quotation_mark_that_is_never_closed_goes(self):
        self.becomes(('The sign says "Stop and nobody does.',
                      "The sign says Stop and nobody does."))
        self.stays('It says "Next" and then it goes on.', 'The screen is 27" wide.')

    def test_what_to_do_in_front_of_its_number_is_no_list(self):
        self.stays("Keep one remove two keep three keep four keep five.",
                   "Keep 1 remove 2 keep 3 keep 4 keep 5.",
                   "Keep 1 delete 2 keep 3 rename 4.")
        self.becomes(("One fix the button two make it bigger three push it.",
                      "1. Fix the button\n2. Make it bigger\n3. Push it"),
                     ("Do one fix the header two change the color three push it.",
                      "Do:\n1. Fix the header\n2. Change the color\n3. Push it"))

    def test_an_everyday_word_it_once_learned_is_no_name(self):
        """"Pauses" and "Wells" were learned with a capital off the screen; "both Pages" became
        "both Pauses"."""
        with tempfile.TemporaryDirectory() as home:
            vocab = Path(home) / "vocab.json"
            vocab.write_text(json.dumps({w.lower(): {"count": 9, "form": w, "seen": int(time.time())}
                                         for w in ("Pauses", "Images", "Wells", "Skis", "Vercel", "HubSpot", "früt")}))
            with mock.patch.object(flow, "VOCAB_PATH", vocab), \
                    mock.patch.object(flow, "load_corrections", return_value={}):
                terms = flow.distinctive_terms()
                if flow.FUZZY_AVAILABLE:
                    for said in ("Please read both Pages.", "I saw the Wheels on the bus."):
                        self.assertEqual(flow.fuzzy_correct_text(said, terms), said)
                    self.assertEqual(flow.fuzzy_correct_text("Deploy it to Versal.", terms), "Deploy it to Vercel.")


if __name__ == "__main__":
    unittest.main()

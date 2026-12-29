""" "I want it to be blue" sounds nearly like "I wanted to be blue": the ear is asked once more."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class _Judge:
    """Finds "want it" and "need it" so much better or worse, everything else much worse."""
    answers = None

    def __init__(self, gain):
        self.gain = gain

    def weigh(self, questions):
        return [[self.gain if other.lower() in ("want it", "need it") else -20.0 for _a, _b, other in places]
                for _text, places in questions]


class WantItTests(unittest.TestCase):
    def asked(self, text, sound=-3.0, more=()):
        """What may be there instead, when the ear is asked about every word of `text`."""
        rivals = [(k, w, None, lambda _it: sound) for k, w in enumerate(text.split())] + list(more)
        return [r[1:] for r in flow._want_it(text, rivals) if r[2] is not None]

    def typed(self, text, sound, gain):
        rivals = [(k, w, None, lambda _it: sound) for k, w in enumerate(text.split())]
        rivals = [r for r in flow._want_it(text, rivals) if r[2] is not None]
        return flow._settle_rivals(text, rivals, _Judge(gain)) if rivals else text

    def test_only_in_front_of_to(self):
        self.assertEqual(self.asked("I wanted to sound calm."), [("wanted", "want it", 6.5)])
        self.assertEqual(self.asked("We needed to run on old phones."), [("needed", "need it", 6.5)])
        for text in ("I wanted a coffee.", "What I wanted, to be honest, is a coffee.", "All I needed.",
                     "I want it to sound calm.", "We added to the list."):
            self.assertEqual(self.asked(text), [], text)

    def test_what_sounds_nothing_like_it_is_no_question(self):
        self.assertEqual(self.asked("I wanted to say thank you.", -12.0), [])
        self.assertEqual(self.asked("I wanted to say thank you.", None), [])

    def test_never_the_other_way_round(self):
        more = [(1, "want it", "wanted", 0.5), (1, "want it", "wound it", 0.2)]
        self.assertEqual(self.asked("I want it to sound calm.", more=more), [("want it", "wound it", 0.2)])

    def test_the_ear_decides(self):
        for sound, gain in ((-0.1, 12.6), (-1.1, -4.0), (-3.3, 4.3), (-4.3, -4.5), (-6.0, 3.7)):
            self.assertEqual(self.typed("I wanted to sound calm.", sound, gain), "I want it to sound calm.")
        for sound, gain in ((-6.9, -3.3), (-7.8, -11.9), (-8.6, 0.0), (-3.0, -15.0)):
            self.assertEqual(self.typed("I wanted to sound calm.", sound, gain), "I wanted to sound calm.")


if __name__ == "__main__":
    unittest.main()

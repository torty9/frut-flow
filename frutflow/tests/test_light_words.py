"""Light keeps every word that is no grammar and no sound-alike: what the ear may have misheard is for Full."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

os.environ.setdefault("HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flow  # noqa: E402


class LightTests(unittest.TestCase):
    """Light keeps every word that is no grammar and no sound-alike (Settings: "keeps your wording")."""

    def _typed(self, said, strength, **likes):
        def weigh(questions):
            worth = lambda t: sum(v for k, v in likes.items() if k in t.lower())  # noqa: E731
            return [[worth(t[:a] + other + t[b:]) - worth(t) for a, b, other in places] for t, places in questions]
        rep = types.SimpleNamespace(answers=None, weigh=weigh, takes_draft=True,
                                    generate_chat=lambda _messages, draft=None, **_k: draft)
        with (mock.patch.object(flow, "_get_local_repairer", lambda _repo: rep),
              mock.patch.object(flow, "_LOCAL_REPAIRER", rep), redirect_stdout(io.StringIO())):
            return str(flow.clean(said, {**flow.DEFAULT_CONFIG, "cleanup": "local", "learn_vocab": False,
                                         "local_repair_strength": strength}, {}))

    def test_the_second_choice_of_the_ear_is_for_full(self):
        heard = flow.Transcript("If you have a store idea, tell me.")
        heard.look = flow._Later(lambda: ((4, "store", "story", -0.5),))
        self.assertIn("a story idea", self._typed(heard, "full", story=12))
        heard.look = flow._Later(lambda: ((4, "store", "story", -0.5),))
        self.assertIn("a store idea", self._typed(heard, "light", story=12))

    def test_so_are_code_words(self):
        self.assertIn("idempotent", self._typed("The call has to be independent.", "full", idempotent=12))
        self.assertIn("independent", self._typed("The call has to be independent.", "light", idempotent=12))

    def test_words_that_sound_the_same_are_for_both(self):
        for strength in ("full", "light"):
            self.assertIn("my doc today", self._typed("Please review my dock today.", strength, doc=0, dock=-12))


if __name__ == "__main__":
    unittest.main()

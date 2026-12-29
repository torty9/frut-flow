"""A mail that begins with "Hi Owen," is tidied up in pieces like any other text, and most of them while
you talk. No model is loaded."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402


class MailTests(unittest.TestCase):
    """A mail is not one long question, asked again as a whole for every word that is added."""

    BODY = ("The pump we ordered in the spring has not come yet and there office does not answer. "
            "Could you call them before the end of the week and ask for a new date? "
            "I will be in the workshop until five and can take the call there if they want.")

    def _repair(self, text, answer=lambda s: s, settled=None):
        asked = []

        class Engine:
            def generate_chat(self, messages, **_kw):
                asked.append((messages[-1]["content"], len(messages)))
                if settled is not None:
                    settled.append(flow._AHEAD.settled)
                return answer(messages[-1]["content"])
        with mock.patch.object(flow, "_get_local_repairer", return_value=Engine()), \
                mock.patch.object(flow, "distinctive_terms", return_value=[]), \
                mock.patch.object(flow, "load_correction_examples", return_value={}):
            return flow.local_repair(text, dict(flow.DEFAULT_CONFIG), {}), asked

    def test_the_greeting_is_not_part_of_the_question(self):
        mail, settled = "Hi Owen,\n\n" + self.BODY + "\n\nThanks,\nPaul", []
        out, asked = self._repair(mail, lambda s: s.replace("there office", "their office"), settled)
        self.assertEqual(out, mail.replace("there office", "their office"))
        self.assertEqual([q for q, _n in asked], flow._in_pieces(self.BODY))
        plain = self._repair("Call there office.")[1][0][1]
        self.assertEqual({n for _q, n in asked}, {plain})        # nor are the examples for lists
        self.assertTrue(all(settled))            # (the signature is behind it: worth finishing)
        del settled[:]
        self._repair("Hi Owen,\n\n" + self.BODY, settled=settled)
        self.assertEqual(settled, [True] * (len(settled) - 1) + [False])         # still growing

    def test_a_text_with_a_list_is_asked_as_a_whole(self):
        text = "We need three things:\n1. Call there office\n2. Send it\n3. Book a table\n\n" + self.BODY
        out, asked = self._repair(text)
        self.assertEqual((out, [q for q, _n in asked]), (text, [text]))

    def test_a_short_paragraph_that_is_a_sentence_is_looked_at(self):
        out, asked = self._repair("Is that you?\n\nI was not sure if it was.")
        self.assertEqual([q for q, _n in asked], ["Is that you?", "I was not sure if it was."])
        self.assertEqual(out, "Is that you?\n\nI was not sure if it was.")


if __name__ == "__main__":
    unittest.main()

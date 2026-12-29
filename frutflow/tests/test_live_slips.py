"""Small slips where the second hearing puts words right. No model, microphone or file is touched."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402


class SecondHearingTests(unittest.TestCase):
    def test_a_name_that_begins_small_stays_small(self):
        for first in ("iPhone", "iOS", "eBay", "github.com"):
            was = [f"{first} sales went up.".split(), "And then we slept.".split()]
            self.assertEqual(flow._put_right(was, was)[0][0], first)
        was = ["so it went up.".split()]
        self.assertEqual(flow._put_right(was, was)[0][0], "So")

    def test_wanna_it(self):
        for said, typed in (("I basically wanna it to look good.", "I basically want it to look good."),
                            ("Wanna them to call you?", "Want them to call you?"),
                            ("I wanna you to see it.", "I want you to see it.")):
            self.assertEqual(flow.basic_cleanup(said), typed)
        for said in ("I wanna go home.", "I wanna you know, go home.", "Do you wanna item two?", "Tell Hanna it broke."):
            self.assertEqual(flow.basic_cleanup(said), said)


if __name__ == "__main__":
    unittest.main()

import copy
import unittest

import compare as c

ACC = dict.fromkeys(c.ACCURACY, 0.1)
RUN = {"meta": {"mode": "full", "repeats": 3}, "fingerprints": {"synthetic": "x"},
       "speed": {"synthetic": {"short": {"total": {"p50": 0.3, "p95": 0.4}, "n": 24}}},
       "cold": {"n": 3, "ready_total": 1.5}, "memory": {"footprint_idle_mb": 2000.0},
       "paste": {"p50": 0.001},
       "accuracy": {"synthetic": {"overall": ACC, "by_variant": {}}}}


class Compare(unittest.TestCase):
    def verdicts(self, after):
        return {r[0]: r[3] for r in c.compare(RUN, after, {})[0]}

    def test_identical_and_noise(self):
        after = copy.deepcopy(RUN)
        after["speed"]["synthetic"]["short"]["total"]["p50"] = 0.31
        self.assertEqual(self.verdicts(after), {})

    def test_directions(self):
        after = copy.deepcopy(RUN)
        after["speed"]["synthetic"]["short"]["total"]["p50"] = 0.5
        acc = after["accuracy"]["synthetic"]["overall"]
        acc["wer_final"] = 0.11
        acc["name_recall_final"] = 0.2
        got = self.verdicts(after)
        self.assertEqual(got["speed.synthetic.short.total.p50"], "REGRESSION")
        self.assertEqual(got["accuracy.synthetic.overall.wer_final"], "REGRESSION")
        self.assertEqual(got["accuracy.synthetic.overall.name_recall_final"], "better")

    def test_different_clips_are_not_compared(self):
        after = copy.deepcopy(RUN)
        after["fingerprints"]["synthetic"] = "y"
        after["accuracy"]["synthetic"]["overall"] = dict(ACC, wer_final=0.9)
        self.assertEqual(self.verdicts(after), {})


if __name__ == "__main__":
    unittest.main()

"""The Teach a Word panel, and forgetting a saved correction.

Every learning file is pointed at a temp dir; the panel is built offscreen and
nothing is ordered onto the screen or takes focus (the activation calls are
patched out).
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402

try:
    from Cocoa import NSApplication, NSMakeRange
    HAVE_COCOA = True
except Exception:  # noqa: BLE001
    HAVE_COCOA = False


class _TempLearningDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = self.dir = Path(tmp.name)
        for p in (mock.patch.multiple(
                      flow, CONFIG_DIR=d, VOCAB_PATH=d / "vocab.json",
                      CORRECTIONS_PATH=d / "corrections.json",
                      CORRECTION_EXAMPLES_PATH=d / "correction_examples.json"),
                  mock.patch.object(flow, "_CORRUPT_JSON_NOTED", set())):
            p.start()
            self.addCleanup(p.stop)
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)


class DeleteCorrectionTests(_TempLearningDir):
    def test_removes_the_row_and_its_example_only(self):
        flow.add_correction("versal", "Vercel")
        flow.add_correction("pria", "Priya")
        self.assertTrue(flow.delete_correction("versal"))
        self.assertEqual(flow.load_corrections(), {"pria": "Priya"})
        self.assertEqual(list(flow.load_correction_examples()), ["pria"])
        self.assertFalse(flow.delete_correction("versal"))

    def test_a_damaged_file_is_left_alone(self):
        flow.CORRECTIONS_PATH.write_text("{broken")
        with self.assertRaises(flow.PersonalizationFileError):
            flow.delete_correction("versal")
        self.assertEqual(flow.CORRECTIONS_PATH.read_text(), "{broken")


class WordSnappingTests(unittest.TestCase):
    def _pick(self, text, part):
        i = text.index(part)
        a, b = flow._snap_to_words(text, i, i + len(part))
        return text[a:b]

    def test_grows_to_whole_words_without_punctuation(self):
        text = "Ask (pria), then deploy to vercel.com—today. Don't wait."
        self.assertEqual(self._pick(text, "ri"), "pria")
        self.assertEqual(self._pick(text, "cel.c"), "vercel.com")
        self.assertEqual(self._pick(text, "on'"), "Don't")
        self.assertEqual(self._pick(text, "loy to ver"), "deploy to vercel.com")
        self.assertEqual(self._pick(text, "oday. "), "today")

    def test_blank_selection_picks_nothing(self):
        self.assertEqual(flow._snap_to_words("a  b", 1, 3), (1, 1))

    def test_the_example_is_the_sentence_holding_the_word(self):
        text = "First one here. " * 30 + "Then call pria today. And more."
        self.assertEqual(flow._example_around(text, "pria"),
                         "Then call pria today.")
        long = "word " * 200 + "pria " + "word " * 200
        cut = flow._example_around(long, "pria")
        self.assertIn("pria", cut)
        self.assertLessEqual(len(cut), 300)


@unittest.skipUnless(HAVE_COCOA, "needs AppKit")
class TeachPanelTests(_TempLearningDir):
    @classmethod
    def setUpClass(cls):
        NSApplication.sharedApplication().setActivationPolicy_(2)  # no Dock icon

    def setUp(self):
        super().setUp()
        self.ctrl = flow._teach_controller_class().alloc().initWithApp_(None)
        self.ctrl._bring_forward = lambda: None     # never on screen or in front
        self.addCleanup(self.ctrl._win.close)

    def _type(self, heard, correct):
        self.ctrl._heard.setStringValue_(heard)
        self.ctrl._correct.setStringValue_(correct)
        self.ctrl.controlTextDidChange_(None)

    def test_save_needs_two_different_words(self):
        c = self.ctrl
        c.show()
        for heard, correct in (("", ""), ("versal", ""), ("Vercel", "Vercel")):
            self._type(heard, correct)
            self.assertFalse(c._save.isEnabled(), (heard, correct))
        self.assertFalse(c._problem.isHidden())          # says why
        self._type("vercel", "Vercel")                   # a capital is a fix
        self.assertTrue(c._save.isEnabled())
        self.assertTrue(c._problem.isHidden())

    def test_save_stores_the_word_and_tells_the_caller_once(self):
        c, done = self.ctrl, []
        c.show(on_done=lambda: done.append(1))
        self._type("versal", "Vercel")
        c.save_(None)
        c.save_(None)
        self.assertEqual(flow.load_corrections(), {"versal": "Vercel"})
        self.assertEqual(done, [1])
        self.assertTrue(c._form.isHidden())
        self.assertIn("“Vercel”", str(c._done_text.stringValue()))

    def test_nothing_is_remembered_between_uses(self):
        c = self.ctrl
        c.show()
        c.toggleExample_(None)
        c._example.setStringValue_("deploy it")
        self._type("versal", "Vercel")
        c.show()
        self.assertEqual(str(c._heard.stringValue()), "")
        self.assertEqual(str(c._example.stringValue()), "")
        self.assertTrue(c._example.isHidden())
        self.assertFalse(c._save.isEnabled())

    def test_selecting_in_a_dictation_fills_the_word_and_the_example(self):
        c = self.ctrl
        text = "Fine. Ship 🚀 to versal, please."     # emoji: UTF-16 offsets
        c.show(sentence=text, app="Mail")
        at = len(text[:text.index("versal")].encode("utf-16-le")) // 2
        c._tv.setSelectedRange_(NSMakeRange(at + 1, 2))
        c._take_selection(True)
        self.assertEqual(str(c._heard.stringValue()), "versal")
        c._correct.setStringValue_("Vercel")
        c.controlTextDidChange_(None)
        c.save_(None)
        saved = flow.load_correction_examples()["versal"]
        self.assertEqual(saved["context"], "Ship 🚀 to versal, please.")
        self.assertEqual(saved["app"], "Mail")

    def test_replacing_another_rule_is_shown_first(self):
        flow.add_correction("versal", "Vercel")
        flow.add_correction("pria", "Priya")
        c = self.ctrl
        c.show(edit="pria")
        self._type("Versal", "Priya")
        self.assertEqual(str(c._save.title()), "Replace")
        self.assertIn("Vercel", str(c._message.stringValue()))
        c.save_(None)
        self.assertEqual(flow.load_corrections(), {"Versal": "Priya"})

    def test_a_rule_saved_meanwhile_is_not_replaced_unseen(self):
        c = self.ctrl
        c.show()
        self._type("versal", "Vercel")
        flow.add_correction("versal", "Versailles")      # learned from an edit
        c.save_(None)
        self.assertEqual(flow.load_corrections(), {"versal": "Versailles"})
        self.assertEqual(str(c._save.title()), "Replace")
        c.save_(None)
        self.assertEqual(flow.load_corrections(), {"versal": "Vercel"})

    def test_edit_prefills_and_delete_forgets(self):
        flow.add_correction("pria", "Priya", context="teammate", app="Mail")
        c, done = self.ctrl, []
        c.show(edit="pria", on_done=lambda: done.append(1))
        self.assertEqual(str(c._win.title()), "Edit Word")
        self.assertEqual(str(c._correct.stringValue()), "Priya")
        self.assertEqual(str(c._example.stringValue()), "teammate")
        self.assertEqual(str(c._more.title()).strip(), "Example sentence")
        self.assertEqual(c._apps.selectedItem().representedObject(), "Mail")
        self.assertFalse(c._delete.isHidden())
        c.deleteWord_(None)
        self.assertEqual(flow.load_corrections(), {})
        self.assertEqual(done, [1])

    def test_a_damaged_file_is_reported_inline_and_kept(self):
        flow.CORRECTIONS_PATH.write_text("{broken")
        c = self.ctrl
        c.show()
        self._type("versal", "Vercel")
        c.save_(None)
        self.assertFalse(c._form.isHidden())
        self.assertEqual(str(c._message.stringValue()),
                         "Your saved words can’t be read, so nothing was changed.")
        self.assertEqual(flow.CORRECTIONS_PATH.read_text(), "{broken")
        self.assertFalse(c._reveal.isHidden())
        with mock.patch.object(flow.subprocess, "Popen") as popen:  # no Finder
            c.showInFinder_(None)
        self.assertEqual(popen.call_args[0][0],
                         [flow.OPEN, "-R", str(flow.CORRECTIONS_PATH)])
        c.show()
        self.assertTrue(c._problem.isHidden())


if __name__ == "__main__":
    unittest.main()

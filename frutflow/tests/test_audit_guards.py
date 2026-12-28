"""Tests for the audited guards: the shared fact guard (Full, Light, styles),
the Light word rules, and the paste path (clipboard tagging and restore, the
Cmd-V keycode, a refused paste, an app switch, and voice undo's caret check).

No model is loaded, no key event is posted, and the real general pasteboard is
never touched: clipboard tests run on a private NSPasteboard.
"""

from __future__ import annotations

import io
import sys
import threading
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402  imported after adding the repository root

merge = flow._light_merge


# ---------------------------------------------------------------------------
# The fact guard
# ---------------------------------------------------------------------------

class FactGuardTests(unittest.TestCase):
    def test_numbers_compare_as_a_multiset_of_digit_runs(self):
        nv = flow._number_values
        self.assertEqual(nv("at 5"), nv("at five"))
        self.assertEqual(nv("twenty five people"), nv("25 people"))
        self.assertEqual(nv("two hundred and five"), ["205"])
        self.assertEqual(nv("50,000"), nv("50000"))
        self.assertNotEqual(nv("4 4 7 1"), nv("4 7 1"))
        self.assertNotEqual(nv("3.5"), nv("35"))
        self.assertNotEqual(nv("10:30"), nv("1030"))
        self.assertEqual(nv("lands at 6 45"), nv("lands at 6:45"))
        self.assertEqual(nv("at two thirty"), nv("at 2:30"))
        self.assertNotEqual(nv("500"), nv("5000"))
        self.assertNotEqual(nv("meet at two"), nv("meet at three"))

    def test_negations_count_contractions_once(self):
        nc = flow._negation_count
        self.assertEqual(nc("I can't"), nc("I cannot"))
        self.assertEqual(nc("I cant"), nc("I can not"))
        self.assertEqual(nc("dont"), nc("don't"))
        self.assertEqual(nc("No, no, no, it's fine"), 1)
        self.assertEqual(nc("I can make it"), 0)
        self.assertEqual(nc("nobody, nothing, never"), 3)

    def test_names_must_survive_unless_repaired_to_a_known_spelling(self):
        self.assertFalse(flow._facts_ok("Call Tom", "Call Mom")[0])
        self.assertFalse(flow._facts_ok("Tom is late again", "Mom is late again")[0])
        self.assertTrue(flow._facts_ok("ping Versal now", "ping Vercel now",
                                       ["Vercel"])[0])
        self.assertFalse(flow._facts_ok("ping Versal now", "ping Vercel now")[0])


class FullRepairGuardTests(unittest.TestCase):
    MEANING_CHANGES = [
        ("yes", "no"),
        ("Call Tom", "Call Mom"),
        ("Send it", "Don't send it"),
        ("I can make it", "I can't make it"),
        ("Let's meet at 5 tomorrow", "Let's meet at 6 tomorrow"),
        ("We need 500 units by Friday", "We need 5000 units by Friday"),
        ("I can make it tonight", "I cannot make it tonight"),
    ]

    def test_meaning_changes_are_refused(self):
        for src, out in self.MEANING_CHANGES:
            with self.subTest(src=src):
                self.assertFalse(flow._repair_output_ok(src, out))

    def test_ordinary_repairs_still_pass(self):
        for src, out in [
            ("So I was thinking that we could maybe go to the store later.",
             "So I was thinking that we could go to the store later."),
            ("I cant make it tonight but I can do tomorrow at 6",
             "I can't make it tonight but I can do tomorrow at 6"),
            ("their going to send it by Friday", "they're going to send it by Friday"),
            ("Meet me at five tomorrow", "Meet me at 5 tomorrow"),
            ("yes", "Yes."),
            ("their here", "they're here"),
        ]:
            with self.subTest(src=src):
                self.assertTrue(flow._repair_output_ok(src, out))

    def test_local_repair_types_your_words_when_the_guard_refuses(self):
        class Fake:
            def generate_chat(self, messages, *, max_tokens, temp, cache_key="repair"):
                return "Don't send it"
        cfg = {**flow.DEFAULT_CONFIG, "cleanup": "local"}
        with mock.patch.object(flow, "_get_local_repairer", return_value=Fake()), \
                mock.patch.object(flow, "distinctive_terms", return_value=[]), \
                mock.patch.object(flow, "load_correction_examples", return_value={}):
            self.assertEqual(flow.local_repair("Send it", cfg), "Send it")


class StyleGuardTests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(flow, "distinctive_terms", return_value=[])
        p.start()
        self.addCleanup(p.stop)

    def test_an_added_negation_is_refused(self):
        ok, reason = flow._style_output_ok(
            "We can make the meeting with the design team on Friday.",
            "We can't make the meeting with the design team on Friday.", "polish")
        self.assertEqual((ok, reason), (False, "changed a negation"))

    def test_a_changed_number_word_is_refused(self):
        ok, reason = flow._style_output_ok(
            "let's meet at two with the whole design team tomorrow",
            "Let's meet at three with the whole design team tomorrow.", "polish")
        self.assertEqual((ok, reason), (False, "changed a number"))

    def test_a_dropped_repeated_digit_is_refused(self):
        ok, reason = flow._style_output_ok(
            "the door code is 4 4 7 1 and the box is on the left",
            "The door code is 4 7 1, and the box is on the left.", "polish")
        self.assertEqual((ok, reason), (False, "changed a number"))


# ---------------------------------------------------------------------------
# Light correction rules
# ---------------------------------------------------------------------------

class LightInflectionTests(unittest.TestCase):
    def test_different_words_are_not_inflections(self):
        for a, b in [("car", "card"), ("fun", "fund"), ("fee", "feed"),
                     ("ten", "tend"), ("win", "wind"), ("not", "noted"),
                     ("app", "apply"), ("new", "news")]:
            with self.subTest(a=a, b=b):
                self.assertFalse(flow._light_word_ok(a, b))
        self.assertFalse(flow._light_word_ok("they", "theyd", "they", "they'd"))

    def test_real_inflections_still_pass(self):
        for a, b in [("want", "wants"), ("stop", "stopped"), ("try", "tried"),
                     ("make", "making"), ("use", "used"), ("box", "boxes"),
                     ("plan", "planned")]:
            with self.subTest(a=a, b=b):
                self.assertTrue(flow._light_word_ok(a, b))

    def test_no_and_know_are_not_swapped(self):
        self.assertFalse(flow._light_word_ok("no", "know"))            # no context
        self.assertFalse(flow._light_word_ok("no", "know", prev="said"))
        self.assertEqual(merge("no I am fine", "know I am fine"), "no I am fine")

    def test_number_words_are_never_swapped_in_by_a_sound_alike(self):
        self.assertFalse(flow._light_word_ok("to", "two"))
        self.assertFalse(flow._light_word_ok("for", "four"))
        self.assertTrue(flow._light_word_ok("to", "too"))

    def test_tense_is_kept_but_agreement_is_fixed(self):
        self.assertEqual(merge("it is done", "it was done"), "it is done")
        self.assertEqual(merge("I see it", "I saw it"), "I see it")
        self.assertEqual(merge("I seen it", "I saw it"), "I saw it")
        self.assertEqual(merge("the results was good", "the results were good"),
                         "the results were good")


class LightExactTokenTests(unittest.TestCase):
    def test_number_punctuation_and_symbols_are_kept(self):
        for src, out in [("it is 3.5 million", "it is $3.5 million"),
                         ("about 5% so far", "about 5 so far"),
                         ("pay 20 now", "pay $20 now"),
                         ("at 10:30 today", "at 1030 today")]:
            with self.subTest(src=src):
                self.assertEqual(merge(src, out), src)

    def test_meaning_changing_joins_are_refused(self):
        for src, out in [("press 1 2 now", "press 12 now"),
                         ("take a part home", "take apart home"),
                         ("it may be fine", "it maybe fine"),
                         ("mail john@example.com now", "mail john example.com now")]:
            with self.subTest(src=src):
                self.assertEqual(merge(src, out), src)

    def test_a_joined_word_keeps_your_question_or_exclamation_mark(self):
        self.assertEqual(merge("Is it alot?", "Is it a lot."), "Is it a lot?")
        self.assertEqual(merge("wow thats alot!", "Wow, that's a lot."),
                         "Wow, that's a lot!")


class LightStutterTests(unittest.TestCase):
    def test_repeated_digits_and_names_are_not_stutters(self):
        self.assertEqual(merge("the code is 4 4 7 1", "the code is 4 7 1"),
                         "the code is 4 4 7 1")
        self.assertEqual(merge("we went to Bora Bora last year",
                               "we went to Bora last year"),
                         "we went to Bora Bora last year")

    def test_ordinary_stutters_still_go(self):
        self.assertEqual(merge("I I think so", "I think so"), "I think so")
        self.assertEqual(merge("The the meeting moved.", "The meeting moved."),
                         "The meeting moved.")


# ---------------------------------------------------------------------------
# Clipboard (private pasteboard only)
# ---------------------------------------------------------------------------

class PrivatePasteboardTests(unittest.TestCase):
    def setUp(self):
        from AppKit import NSPasteboard
        self.pb = NSPasteboard.pasteboardWithUniqueName()
        self.addCleanup(self.pb.releaseGlobally)
        p = mock.patch.object(flow, "_NSPB", self.pb)
        p.start()
        self.addCleanup(p.stop)

    def types(self):
        return {str(t) for item in (self.pb.pasteboardItems() or [])
                for t in (item.types() or [])}

    def test_paste_writes_are_tagged_for_clipboard_history_apps(self):
        flow._clip_set_for_paste("dictated words")
        self.assertIn("org.nspasteboard.TransientType", self.types())
        self.assertIn("org.nspasteboard.AutoGeneratedType", self.types())
        from AppKit import NSPasteboardTypeString
        self.assertEqual(str(self.pb.stringForType_(NSPasteboardTypeString)),
                         "dictated words")

    def test_text_left_for_you_is_not_tagged(self):
        flow._clip_set("copy me")
        self.assertNotIn("org.nspasteboard.TransientType", self.types())

    def test_a_concealed_copy_is_not_restored_but_cleared(self):
        from AppKit import NSPasteboardItem, NSPasteboardTypeString
        from Foundation import NSData
        item = NSPasteboardItem.alloc().init()
        item.setString_forType_("hunter2", NSPasteboardTypeString)
        item.setData_forType_(NSData.data(), "org.nspasteboard.ConcealedType")
        self.pb.clearContents()
        self.pb.writeObjects_([item])
        snap = flow._clip_snapshot()
        self.assertEqual(snap, ("clear", None))
        flow._clip_set_for_paste("dictated words")
        flow._clip_restore(snap)
        self.assertEqual(self.types(), set())

    def test_an_ordinary_copy_is_restored(self):
        flow._clip_set("ORIGINAL")
        snap = flow._clip_snapshot()
        flow._clip_set_for_paste("dictated words")
        flow._clip_restore(snap)
        from AppKit import NSPasteboardTypeString
        self.assertEqual(str(self.pb.stringForType_(NSPasteboardTypeString)), "ORIGINAL")


class InsertTextTests(unittest.TestCase):
    CFG = {"insert_method": "paste", "restore_clipboard": True}

    def setUp(self):
        self.timers = []
        flow._CLIP_PENDING = None
        self.addCleanup(setattr, flow, "_CLIP_PENDING", None)
        test = self

        class FakeTimer:
            def __init__(self, delay, fn):
                self.fn, self.daemon = fn, True
                test.timers.append(self)

            def start(self):
                pass

            def cancel(self):
                pass

        self.count = [1]
        for name, kw in (("_ax_trusted", {"return_value": True}),
                         ("_secure_input_active", {"return_value": False}),
                         ("_clip_snapshot", {"return_value": ("text", "ORIGINAL")}),
                         ("_clip_change_count", {"side_effect": lambda: self.count[0]}),
                         ("_clip_restore", {}), ("_pbcopy", {})):
            p = mock.patch.object(flow, name, **kw)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(flow.threading, "Timer", FakeTimer)
        p.start()
        self.addCleanup(p.stop)

    def _set(self, text):
        self.count[0] += 1
        return self.count[0]

    def test_a_refused_paste_leaves_the_dictation_on_the_clipboard(self):
        with mock.patch.object(flow, "_clip_set", side_effect=self._set), \
                mock.patch.object(flow, "_send_paste", return_value=False), \
                redirect_stdout(io.StringIO()):
            self.assertFalse(flow.insert_text(" hello", self.CFG))
        self.assertEqual(self.timers, [])        # no restore scheduled
        self.assertIsNone(flow._CLIP_PENDING)

    def test_a_posted_paste_still_schedules_the_restore(self):
        with mock.patch.object(flow, "_clip_set", side_effect=self._set), \
                mock.patch.object(flow, "_send_paste", return_value=True):
            self.assertTrue(flow.insert_text(" hello", self.CFG))
        self.assertEqual(len(self.timers), 1)

    def test_the_clipboard_write_happens_under_the_restore_lock(self):
        seen = []

        def _set(text):
            got = []
            t = threading.Thread(
                target=lambda: got.append(flow._CLIP_RESTORE_LOCK.acquire(blocking=False)))
            t.start()
            t.join()
            if got[0]:
                flow._CLIP_RESTORE_LOCK.release()
            seen.append(got[0])
            return self._set(text)

        with mock.patch.object(flow, "_clip_set", side_effect=_set), \
                mock.patch.object(flow, "_send_paste", return_value=True):
            flow.insert_text(" hello", self.CFG)
        self.assertEqual(seen, [False])          # another thread could not get in

    def test_the_restore_checks_and_restores_under_the_lock(self):
        seen = []

        def _restore(snap):
            got = []
            t = threading.Thread(
                target=lambda: got.append(flow._CLIP_RESTORE_LOCK.acquire(blocking=False)))
            t.start()
            t.join()
            if got[0]:
                flow._CLIP_RESTORE_LOCK.release()
            seen.append(got[0])

        with mock.patch.object(flow, "_clip_set", side_effect=self._set), \
                mock.patch.object(flow, "_send_paste", return_value=True), \
                mock.patch.object(flow, "_clip_restore", side_effect=_restore):
            flow.insert_text(" hello", self.CFG)
            self.timers[0].fn()
        self.assertEqual(seen, [False])


# ---------------------------------------------------------------------------
# Cmd-V keycode and synthetic keys (Quartz faked: nothing is posted)
# ---------------------------------------------------------------------------

class KeycodeTests(unittest.TestCase):
    def test_the_key_that_types_v_is_found_in_another_layout(self):
        dvorak = {47: "v", 9: "k", 40: "t"}
        self.assertEqual(flow._keycode_for_char(lambda kc: dvorak.get(kc, ""), "v"), 47)
        us = {9: "v", 8: "c"}
        self.assertEqual(flow._keycode_for_char(lambda kc: us.get(kc, ""), "v"), 9)
        self.assertIsNone(flow._keycode_for_char(lambda kc: "", "v"))

    def test_the_current_layout_answers_on_the_main_thread(self):
        kc = flow._paste_keycode()
        self.assertIsInstance(kc, int)
        self.assertTrue(0 <= kc < 128)

    def test_a_worker_never_reads_input_sources_itself(self):
        got = []
        with mock.patch.object(flow, "_layout_v_keycode",
                               side_effect=AssertionError("off the main thread")), \
                mock.patch.object(flow, "_PASTE_KEYCODE_LAST", 47):
            t = threading.Thread(target=lambda: got.append(flow._paste_keycode()))
            t.start()
            t.join(5)
        self.assertEqual(got, [47])              # main thread busy: last answer

    def fake_quartz(self):
        q = types.SimpleNamespace(posted=[], flags=[])
        q.kCGEventSourceStateHIDSystemState = 1
        q.kCGEventFlagMaskCommand = 1 << 20
        q.kCGHIDEventTap = 0
        q.CGEventSourceCreate = lambda state: "src"
        q.user_data = []
        q.CGEventSourceSetUserData = lambda src, tag: q.user_data.append(tag)
        q.CGEventCreateKeyboardEvent = lambda src, kc, down: {"kc": kc, "down": down}
        q.CGEventSetFlags = lambda ev, fl: ev.__setitem__("flags", fl)
        q.CGEventPost = lambda tap, ev: q.posted.append(dict(ev))
        return q

    def test_paste_uses_the_layout_keycode_and_reports_success(self):
        q = self.fake_quartz()
        with mock.patch.dict(sys.modules, {"Quartz": q}), \
                mock.patch.object(flow, "_paste_keycode", return_value=47):
            self.assertIs(flow._send_paste(), True)
        self.assertEqual([e["kc"] for e in q.posted], [47, 47])
        self.assertTrue(all(e["flags"] == q.kCGEventFlagMaskCommand for e in q.posted))
        self.assertEqual(q.user_data, [flow.FLOW_SYNTHETIC_TAG])  # the hotkey tap skips it

    def test_undo_backspaces_carry_no_held_modifier(self):
        q = self.fake_quartz()
        with mock.patch.dict(sys.modules, {"Quartz": q}), \
                mock.patch.object(flow.time, "sleep"):
            flow._send_backspaces(3)
        self.assertEqual(len(q.posted), 6)
        self.assertTrue(all(e.get("flags") == 0 for e in q.posted))


# ---------------------------------------------------------------------------
# FlowApp: an app switch before the paste, and voice undo's caret check
# ---------------------------------------------------------------------------

class AppSwitchTests(unittest.TestCase):
    def test_text_stays_on_the_clipboard_when_the_frontmost_app_changed(self):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = flow._normalize_config({**flow.DEFAULT_CONFIG, "cleanup": "none",
                                          "learn_vocab": False})
        app._state_lock = threading.RLock()
        app._transcribe_lock = threading.Lock()
        app.recorder = mock.Mock(recording=False)
        app.transcriber = mock.Mock()
        app.transcriber.transcribe.return_value = "hello there"
        app._set_status = lambda *a, **k: None
        app._record_usage_stats = mock.Mock()
        fronts = iter([("Mail", "com.apple.mail", 4242),
                       ("Slack", "com.tinyspeck.slackmacgap", 777)])
        recorded, copied = [], []
        patches = [
            mock.patch.object(flow, "_focused_app_info", side_effect=lambda: next(fronts)),
            mock.patch.object(flow, "_focused_app_name", return_value="Slack"),
            mock.patch.object(flow, "capture_dictation_context",
                              return_value={"field": "", "title": ""}),
            mock.patch.object(flow, "insert_text",
                              side_effect=AssertionError("pasted into the wrong app")),
            mock.patch.object(flow, "_pbcopy", side_effect=copied.append),
            mock.patch.object(flow, "record_history",
                              side_effect=lambda *a, **k: recorded.append((a, k))),
            mock.patch.object(flow, "play"),
            mock.patch.object(flow, "_clear_mlx_cache", return_value=0),
            mock.patch.object(flow, "distinctive_terms", return_value=[]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        import numpy as np
        with redirect_stdout(io.StringIO()):
            app._process(np.zeros(flow.SAMPLE_RATE, dtype="float32"))
        self.assertEqual(copied, [" hello there"])
        (args, kwargs), = recorded
        self.assertEqual(kwargs["app"], "Mail")
        self.assertFalse(kwargs["delivered"])
        flow.play.assert_called_with("Basso", app.cfg)

    def test_a_dictation_that_failed_to_insert_still_counts_as_time_saved(self):
        # The error path leaves the words on the clipboard and in History; it
        # used to leave them out of the lifetime totals.
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = flow._normalize_config({**flow.DEFAULT_CONFIG, "cleanup": "none",
                                          "learn_vocab": False})
        app._state_lock = threading.RLock()
        app._transcribe_lock = threading.Lock()
        app.recorder = mock.Mock(recording=False)
        app.transcriber = mock.Mock()
        app.transcriber.transcribe.return_value = "hello there"
        app._set_status = lambda *a, **k: None
        app._record_usage_stats = mock.Mock()
        recorded, clipped = [], []
        patches = [
            mock.patch.object(flow, "_focused_app_info",
                              return_value=("Mail", "com.apple.mail", 4242)),
            mock.patch.object(flow, "_focused_app_name", return_value="Mail"),
            mock.patch.object(flow, "capture_dictation_context",
                              return_value={"field": "", "title": ""}),
            mock.patch.object(flow, "insert_text",
                              side_effect=RuntimeError("paste blew up")),
            mock.patch.object(flow, "_clip_set", side_effect=clipped.append),
            mock.patch.object(flow, "record_history",
                              side_effect=lambda *a, **k: recorded.append((a, k))),
            mock.patch.object(flow, "play"),
            mock.patch.object(flow, "_clear_mlx_cache", return_value=0),
            mock.patch.object(flow, "distinctive_terms", return_value=[]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        import numpy as np
        with redirect_stdout(io.StringIO()):
            app._process(np.zeros(flow.SAMPLE_RATE * 2, dtype="float32"))
        self.assertEqual(clipped, ["hello there"])
        self.assertEqual(len(recorded), 1)
        app._record_usage_stats.assert_called_once_with("hello there", 2.0)


class UndoCaretTests(unittest.TestCase):
    def run_undo(self, selected, value="Earlier text hello there"):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg = dict(flow.DEFAULT_CONFIG)
        app._state_lock = threading.RLock()
        app._undo_stack = [(" hello there", "Notes", "EL")]
        app._pending_learn = None
        app._learn_timer = None
        sent = []
        patches = [
            mock.patch.object(flow, "_focused_app_name", return_value="Notes"),
            mock.patch.object(flow, "_ax_trusted", return_value=True),
            mock.patch.object(flow, "_secure_input_active", return_value=False),
            mock.patch.object(flow, "_ax_focused_element", return_value="EL"),
            mock.patch.object(flow, "_ax_read_value", return_value=value),
            mock.patch.object(flow, "_ax_read_selected_range", return_value=selected),
            mock.patch.object(flow, "_send_backspaces", side_effect=sent.append),
            mock.patch.object(flow, "pop_history_matching"),
            mock.patch.object(flow, "play"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with redirect_stdout(io.StringIO()):
            ok = app._undo_last_insertion()
        return ok, sent

    def test_deletes_when_the_caret_sits_at_the_end(self):
        value = "Earlier text hello there"
        self.assertEqual(self.run_undo((len(value), 0)), (True, [len(" hello there")]))

    def test_refuses_with_a_moved_caret_or_a_selection(self):
        self.assertEqual(self.run_undo((3, 0)), (False, []))
        self.assertEqual(self.run_undo((10, 5)), (False, []))

    def test_counts_the_end_in_utf16_units(self):
        value = "😀 hello there"           # the emoji is 2 UTF-16 units
        self.assertEqual(self.run_undo((len(value) + 1, 0), value)[0], True)
        self.assertEqual(self.run_undo((len(value), 0), value)[0], False)

    def test_a_field_that_reports_no_selection_keeps_the_tail_check(self):
        self.assertEqual(self.run_undo(None)[0], True)


class ChosenAppsOnlyTests(unittest.TestCase):
    """macOS 27.3 can trust früt Flow with chosen apps only. It then reads as trusted,
    but the keys it sends are dropped: the dictation must stay on the clipboard."""

    def _trusted(self, version, *, some=True, every=True):
        import ApplicationServices
        with mock.patch.object(flow, "_macos_version", return_value=version), \
                mock.patch.object(ApplicationServices, "AXIsProcessTrusted", return_value=some), \
                mock.patch.object(ApplicationServices, "AXIsProcessTrustedWithOptions",
                                  return_value=every) as asked:
            answer = flow._ax_trusted()
            return answer, flow._trusted_with_some_apps(), asked.call_args

    def test_from_27_3_on_all_apps_have_to_be_allowed(self):
        all_apps = mock.call({"AXTrustedCheckOptionTargetBundleIdentifier": "*"})
        for version in ((27, 3), (27, 4), (28, 0)):
            self.assertEqual(self._trusted(version, every=False), (False, True, all_apps))
            self.assertEqual(self._trusted(version), (True, False, all_apps))
            self.assertEqual(self._trusted(version, some=False, every=False),
                             (False, False, all_apps))

    def test_nothing_changes_before(self):
        for version in ((14, 6), (26, 4), (27, 2)):
            self.assertEqual(self._trusted(version, every=False), (True, False, None))
            self.assertEqual(self._trusted(version, some=False), (False, False, None))

    def test_if_macos_cannot_say_it_tries(self):
        import ApplicationServices
        for version, name in (((26, 4), "AXIsProcessTrusted"),
                              ((27, 3), "AXIsProcessTrustedWithOptions")):
            with mock.patch.object(flow, "_macos_version", return_value=version), \
                    mock.patch.object(ApplicationServices, name, side_effect=ValueError):
                self.assertTrue(flow._ax_trusted())

    def test_a_corrected_choice_counts_without_a_restart(self):
        import ApplicationServices
        with mock.patch.object(flow, "_macos_version", return_value=(27, 3)), \
                mock.patch.object(ApplicationServices, "AXIsProcessTrustedWithOptions",
                                  side_effect=[False, False, True]):
            self.assertEqual([flow._ax_trusted() for _ in range(3)], [False, False, True])

    def test_a_dropped_paste_leaves_the_words_on_the_clipboard(self):
        import ApplicationServices
        copied = []
        with mock.patch.object(flow, "_macos_version", return_value=(27, 3)), \
                mock.patch.object(ApplicationServices, "AXIsProcessTrusted", return_value=True), \
                mock.patch.object(ApplicationServices, "AXIsProcessTrustedWithOptions",
                                  return_value=False), \
                mock.patch.object(flow, "_pbcopy", copied.append), \
                mock.patch.object(flow, "_send_paste") as sent, \
                redirect_stdout(io.StringIO()) as log:
            self.assertFalse(flow.insert_text("The north rows are in.", dict(flow.DEFAULT_CONFIG)))
        self.assertIn("System & App Protection Override is NOT granted for all apps, only for "
                      "chosen ones", log.getvalue())
        self.assertEqual(copied, ["The north rows are in."])
        sent.assert_not_called()

    def test_asking_puts_the_app_into_the_list_of_27_3(self):
        import ApplicationServices
        import Quartz
        for version, listed in (((26, 4), 0), ((27, 2), 0), ((27, 3), 1)):
            with mock.patch.object(flow, "_macos_version", return_value=version), \
                    mock.patch.object(ApplicationServices, "AXIsProcessTrustedWithOptions") as ax, \
                    mock.patch.object(Quartz, "CGRequestPostEventAccess") as post:
                flow._prompt_permission("ax")
            self.assertEqual((ax.call_count, post.call_count), (1, listed), version)

    def test_the_name_macos_uses(self):
        for version, name in (((0, 0), "Accessibility"), ((14, 0), "Accessibility"),
                              ((26, 9), "Accessibility"),
                              ((27, 0), "Device Control and Data Access"),
                              ((27, 2), "Device Control and Data Access"),
                              ((27, 3), "System & App Protection Override"),
                              ((28, 1), "System & App Protection Override")):
            with mock.patch.object(flow, "_macos_version", return_value=version):
                self.assertEqual(flow._typing_permission(), name)

    def test_version_numbers(self):
        for shown, want in (("27.3", (27, 3)), ("27.3.1", (27, 3)), ("27", (27, 0)),
                            ("16.4", (26, 4)), ("15.7.2", (15, 7)), ("", (0, 0))):
            with mock.patch("platform.mac_ver", return_value=(shown, ("", "", ""), "arm64")):
                self.assertEqual(flow._macos_version(), want)


if __name__ == "__main__":
    unittest.main()


class NoBecameKnowTests(unittest.TestCase):
    """The negation rule must not block the homophone fix "I no that" -> "I know
    that", while "know" -> "no" (a negation added) stays refused."""

    def test_full_accepts_no_to_know(self):
        self.assertTrue(flow._facts_ok("i no that you said friday",
                                       "I know that you said Friday.")[0])

    def test_full_still_refuses_know_to_no(self):
        self.assertFalse(flow._facts_ok("I know we can go", "I no we can go")[0])

    def test_full_still_refuses_a_dropped_no(self):
        self.assertFalse(flow._facts_ok("no I can go", "I can go.")[0])

    def test_full_refuses_a_sentence_opening_no_to_know(self):
        self.assertFalse(flow._facts_ok("no I am fine", "Know I am fine.")[0])

    def test_light_allows_only_the_one_direction_after_a_subject(self):
        self.assertTrue(flow._light_word_ok("no", "know", prev="i"))
        self.assertTrue(flow._light_word_ok("no", "know", prev="dont"))
        self.assertFalse(flow._light_word_ok("know", "no", prev="i"))

    def test_light_merge_fixes_i_no_that(self):
        self.assertEqual(flow._light_merge("i no that you said friday",
                                           "I know that you said Friday."),
                         "I know that you said Friday")  # final period comes later


class NumberMarkTests(unittest.TestCase):
    def test_light_writes_a_spoken_time_with_a_colon(self):
        self.assertEqual(flow._light_merge("meet at 3 30 today", "Meet at 3:30 today."),
                         "Meet at 3:30 today")

    def test_light_refuses_other_digit_joins(self):
        self.assertEqual(flow._light_merge("the code is 1 2 3", "The code is 12 3."),
                         "The code is 1 2 3")
        self.assertEqual(flow._light_merge("meet at 3 75", "Meet at 3:75."), "Meet at 3 75")

    def test_light_drops_a_quote_the_model_put_on_a_number(self):
        self.assertEqual(flow._light_merge("the room is 4 b", "The room is 4' b."),
                         "The room is 4 b")

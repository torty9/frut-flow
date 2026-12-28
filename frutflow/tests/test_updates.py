"""Looking for a newer version: when it asks, what it says, when it installs one by itself
and what a restart waits for; and that a script install does none of it. Installing one is
tested with real disk images in mac/tests/test_mac_app.py, the settings in
test_ui_settings.py."""
from __future__ import annotations

import http.server
import io
import json
import os
import queue
import ssl
import sys
import tempfile
import threading
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow  # noqa: E402

try:
    import Foundation
    from Cocoa import NSApplication, NSMakeSize
except ImportError:
    NSApplication = None
DAY = 24 * 3600.0


class _Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.now, self.answers, self.told, self.asked = 1_800_000_000.0, [], 0, 0
        self.app = types.SimpleNamespace(
            cfg=dict(flow.DEFAULT_CONFIG), _capture_requested=False, _last_glyph="🎙️",
            recorder=types.SimpleNamespace(recording=False),
            hotkey_name="alt_r", _locked=False, _tap_ok=True)
        clock = mock.Mock(wraps=flow.time)
        clock.time.side_effect = clock.monotonic.side_effect = lambda: self.now
        for patch in (mock.patch.object(flow, "UPDATE_PATH", self.home / "update.json"),
                      mock.patch.object(flow, "CONFIG_PATH", self.home / "config.json"),
                      mock.patch.object(flow, "STATS_PATH", self.home / "stats.json"),
                      mock.patch.object(flow, "_this_version", lambda: "1.3.1"),
                      mock.patch.object(flow, "_newest_release", self._newest),
                      mock.patch.object(flow, "time", clock)):
            patch.start()
            self.addCleanup(patch.stop)

    def _newest(self):
        self.asked += 1
        answer = self.answers.pop(0) if self.answers else "1.3.1"
        if isinstance(answer, Exception):
            raise answer
        return answer

    def _updates(self, can_install=False, network="good"):
        def tell():
            self.told += 1
        with redirect_stdout(io.StringIO()):
            up = flow._Updates(self.app, tell)
        up.can_install, up._network = lambda: can_install, lambda: network
        up.install = mock.Mock()
        return up

    def _tick(self, up, seconds=0.0):
        self.now += seconds
        with redirect_stdout(io.StringIO()):
            up._tick()
        return up

    def _dictated(self, seconds_ago):
        flow.STATS_PATH.write_text("{}")
        os.utime(flow.STATS_PATH, (self.now - seconds_ago,) * 2)


class LooksOnceADay(_Case):
    def test_once_a_day_also_after_a_restart(self):
        up = self._updates()
        self._tick(up)
        self._tick(up, 60)
        self._tick(self._updates(), DAY - 3600)              # started again
        self.assertEqual(self.asked, 1)
        self._tick(up, 3600)
        self.assertEqual(self.asked, 2)

    def test_not_when_switched_off(self):
        self.app.cfg["check_for_updates"] = False
        self._tick(self._updates())
        self.assertEqual(self.asked, 0)

    def test_without_an_answer_it_asks_again_in_an_hour(self):
        up, self.answers = self._updates(), [OSError("offline"), "1.4.0"]
        self._tick(up)
        self.assertTrue(up.unanswered)
        self._tick(up, 1800)
        self.assertEqual((self.asked, up.newest), (1, ""))
        self._tick(up, 1801)
        self.assertEqual((self.asked, up.newest, up.unanswered), (2, "1.4.0", False))

    def test_a_clock_that_was_wrong_does_not_silence_it(self):
        up = self._updates()
        self._tick(up)
        self._tick(up, -400 * DAY)
        self.assertEqual(self.asked, 2)

    def test_only_a_higher_number_is_newer(self):
        for newest, want in (("1.3.2", "1.3.2"), ("1.10.0", "1.10.0"), ("2.0.0", "2.0.0"),
                             ("1.3.1", ""), ("1.3.0", ""), ("1.2.9", ""), ("0.9.0", "")):
            up, self.answers = self._updates(), [newest]
            with redirect_stdout(io.StringIO()):
                up.look()
            self.assertEqual(up.newest, want)

    def test_a_damaged_note_is_no_problem(self):
        for text in ("", "[1]", '{"looked": "x", "newest": 5, "told": null, "ran": []}', "{",
                     "\x00", '{"failures": NaN, "looked": Infinity}'):
            flow.UPDATE_PATH.write_text(text)
            up = self._updates()
            self.assertEqual((up.looked, up.newest, up.failures, up.ran), (0.0, "", 0, "1.3.1"))

    def test_nothing_changes_under_an_update_that_is_going_in(self):
        for state in ("fetching", "ready", "installed"):
            up = self._updates(can_install=True)
            up.newest, up.state, self.asked, self.answers = "1.3.2", state, 0, ["1.3.3"]
            self._tick(up, 2 * DAY)
            self.assertEqual(self.asked, 0)
            with redirect_stdout(io.StringIO()):
                up.look()                                    # someone presses Check Now
            self.assertEqual((up.newest, up.state), ("1.3.2", state))

    def test_it_notes_the_version_clears_up_and_outlives_an_error(self):
        up, done = self._updates(), []
        up._over = mock.Mock(wait=mock.Mock(side_effect=[False, False, False, True]))
        up._tidy_up = lambda: done.append(json.loads(flow.UPDATE_PATH.read_text())["ran"])
        up._tick = mock.Mock(side_effect=[RuntimeError("once"), None, None])
        with redirect_stdout(io.StringIO()):
            up._run()
        self.assertEqual((done, up._tick.call_count), (["1.3.1"], 3))
        up._over.wait.assert_called_with(60.0)

    def test_quitting_in_the_first_minute(self):
        up = self._updates()
        up._tick = up._tidy_up = mock.Mock()
        up.stop()
        up._run()
        up._tick.assert_not_called()

    def test_a_full_disk_does_not_stop_it(self):
        up, self.answers = self._updates(), ["1.4.0"]
        with mock.patch.object(flow, "_write_private_json", side_effect=OSError(28, "full")):
            self._tick(up)
        self.assertEqual(up.newest, "1.4.0")


class SaysSo(_Case):
    def setUp(self):
        super().setUp()
        self.answers = ["1.3.2"]
        self.up = self._tick(self._updates())

    def test_once_per_version_and_again_after_a_week(self):
        self.assertTrue(self.up.notice_due())
        self.up.was_told()
        self.assertFalse(self.up.notice_due())
        self.now += 6 * DAY
        self.assertFalse(self._updates().notice_due())       # also after a restart
        self.now += 2 * DAY
        self.assertTrue(self._updates().notice_due())

    def test_never_in_the_middle_of_a_dictation(self):
        for name, value in (("_capture_requested", True), ("_last_glyph", "🔴"),
                            ("_last_glyph", "⏳")):
            with mock.patch.object(self.app, name, value):
                self.assertFalse(self.up.notice_due())
        self._dictated(20)
        self.assertFalse(self.up.notice_due())
        self._dictated(90)
        self.assertTrue(self.up.notice_due())

    def test_not_when_switched_off(self):
        self.app.cfg["check_for_updates"] = False
        self.assertFalse(self.up.notice_due())

    def test_it_calls_for_the_notice_but_not_while_it_installs(self):
        self.app._last_glyph, before = "⚠️", self.told       # no dictation key: still said
        self._tick(self.up)
        self.assertEqual(self.told, before + 1)
        for self.up.state in flow._Updates.BUSY:
            self._tick(self.up)
        self.assertEqual(self.told, before + 1)

    def test_every_answer_is_told(self):
        before, self.answers = self.told, ["1.3.2"]          # nothing new: Settings waits
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.up.look())
        self.assertEqual(self.told, before + 1)

    def _says(self, **state):
        self.up.__dict__.update(state)
        return flow._update_menu_title(self.up), *flow._update_words(self.up)

    def test_what_it_says(self):
        self.assertEqual(flow._update_menu_title(None), "")
        menu, head, text, _ = self._says()
        self.assertEqual((menu, head), ("Update to früt Flow 1.3.2…", "früt Flow 1.3.2 is here"))
        self.assertIn("drag the new one onto Applications", text)
        self.assertIn("You have 1.3.1", self._says(can_install=lambda: True)[2])
        menu, head, text, status = self._says(state="fetching", asked=True)
        self.assertEqual((menu, head, status), ("Installing früt Flow 1.3.2…",
                                                "früt Flow 1.3.2 is on its way", "Connecting…"))
        self.assertIn("restarts by itself when it’s done", text)
        self.assertEqual(self._says(done=100_000_000, total=400_000_000)[3], "100 of 400 MB")
        self.assertEqual(self._says(done=400_000_000)[3], "Checking the new version…")
        for state in ("ready", "installed"):
            menu, _head, text, _ = self._says(state=state)
            self.assertEqual((menu, text), ("Installing früt Flow 1.3.2…",
                                            "früt Flow restarts in a moment."))
        self.assertEqual(self._says(waiting="First this.")[2], "First this.")
        text, status = self._says(state="failed", problem="No space.", advice="Do this.")[2:]
        self.assertEqual(status, "No space.")
        self.assertTrue(text.startswith("You still have 1.3.1") and text.endswith("Do this."))

    def test_by_itself_it_does_not_promise_to_restart_in_a_moment(self):
        self.assertIn("haven’t dictated for ten minutes", self._says(state="fetching")[2])
        for chosen, want in ((True, "haven’t dictated for ten minutes"),
                             (False, "when you click Restart Now")):     # switched off meanwhile
            self.app.cfg["install_updates"] = chosen
            for state in ("ready", "installed"):
                menu, head, text, status = self._says(state=state, waiting="")
                self.assertEqual((menu, head, status), (
                    "Restart to Update to früt Flow 1.3.2…", "früt Flow 1.3.2 is ready", ""))
                self.assertIn(want, text)


class InstallsByItself(_Case):
    def _run(self, network="good", **cfg):
        self.app.cfg.update(cfg)
        self.answers = ["1.3.2"]
        return self._tick(self._updates(can_install=True, network=network))

    def test_only_if_chosen_and_then_without_a_notice(self):
        up = self._run()
        up.install.assert_not_called()
        self.assertTrue(up.notice_due())
        up = self._run(install_updates=True)
        up.install.assert_called_once_with(asked=False)
        self.assertFalse(up.notice_due())

    def test_only_after_ten_quiet_minutes(self):
        self._dictated(500)
        up = self._run(install_updates=True)
        self.assertEqual((up.install.called, up.notice_due()), (False, False))
        self._tick(up, 101)
        up.install.assert_called_once_with(asked=False)

    def test_not_where_it_cannot(self):
        self.app.cfg["install_updates"], self.answers = True, ["1.3.2"]
        up = self._tick(self._updates(can_install=False))
        up.install.assert_not_called()
        self.assertTrue(up.notice_due())                     # so it says so instead

    def test_not_when_looking_is_switched_off(self):
        up = self._run(install_updates=True)
        self.app.cfg["check_for_updates"] = False
        self._tick(up, 3 * DAY)
        self.assertEqual(up.install.call_count, 1)

    def test_not_through_a_phone_without_asking(self):
        up = self._run("metered", install_updates=True)
        self.assertEqual((up.install.called, up.notice_due()), (False, True))
        up._network = lambda: "good"
        self._tick(up, 60)
        up.install.assert_called_once_with(asked=False)
        self.assertFalse(up.notice_due())

    def test_a_switch_turned_off_while_it_asks_for_the_network_counts(self):
        self.app.cfg["install_updates"], self.answers = True, ["1.3.2"]
        up = self._updates(can_install=True)
        up._network = lambda: self.app.cfg.update(install_updates=False) or "good"
        self._tick(up)
        up.install.assert_not_called()

    def test_offline_it_just_waits(self):
        up = self._run("none", install_updates=True)
        self.assertEqual((up.install.called, up.notice_due(), up.failures), (False, False, 0))

    def test_a_failure_is_tried_again_on_three_days_and_then_it_says_so(self):
        up = self._run(install_updates=True)
        for day in range(1, 4):
            self.assertEqual(up.install.call_count, day)
            up.state, up.failures = "failed", up.failures + 1
            up._save()
            self._tick(up, 60)                               # not every minute
            self.assertEqual(up.install.call_count, day)
            self.assertEqual(up.notice_due(), day == 3)
            self.answers = ["1.3.2"]
            self._tick(up, DAY)
        self.assertEqual(up.install.call_count, 3)
        self.assertFalse(self._updates(can_install=True).by_itself())     # nor after a restart
        self.answers = ["1.3.3"]                             # another version, another chance
        self._tick(up, DAY)
        self.assertEqual(up.install.call_count, 4)

    def test_not_a_version_someone_went_back_from(self):
        with mock.patch.object(flow, "_this_version", lambda: "1.3.2"):
            up = self._updates(can_install=True)             # 1.3.2 ran here
            with mock.patch.object(up._over, "wait", return_value=True):
                up._run()
        up = self._run(install_updates=True)                 # and now it is 1.3.1 again
        self.assertEqual((up.newest, up.install.called, up.notice_due()), ("1.3.2", False, True))
        self.answers = ["1.3.10"]
        self._tick(up, DAY)
        up.install.assert_called_once_with(asked=False)


class AsksGitHub(unittest.TestCase):
    """Against a small server of our own that answers as GitHub does."""

    def setUp(self):
        self.location, self.seen, case = "", [], self

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                case.seen.append((self.path, {k: v for k, v in self.headers.items()}))
                self.send_response(302 if case.location else 200)
                if case.location:
                    self.send_header("Location", case.location)
                self.end_headers()

            def log_message(self, *_args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
        self.base = f"http://127.0.0.1:{server.server_port}/torty9/frut-flow/releases"
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        for undo in (server.server_close, server.shutdown):
            self.addCleanup(undo)
        for patch in (mock.patch.object(flow, "_RELEASES", self.base),
                      mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"})):
            patch.start()                                    # whatever proxy this Mac uses
            self.addCleanup(patch.stop)

    def test_one_small_request_that_says_nothing_about_you(self):
        self.location = self.base + "/tag/v1.4.0"
        self.assertEqual(flow._newest_release(), "1.4.0")
        (path, headers), = self.seen                         # the answer isn't followed
        self.assertEqual(path, "/torty9/frut-flow/releases/latest")
        self.assertEqual(headers.pop("User-Agent"), "frut-flow")
        self.assertLessEqual(set(headers), {"Host", "Connection", "Accept-Encoding"})

    def test_any_other_answer_is_no_answer(self):
        for location in ("", self.base, "https://example.com/torty9/frut-flow/releases/tag/v9.0.0",
                         self.base + "/tag/v9", self.base + "/tag/v1.4.0-beta",
                         self.base + "/tag/v1..4"):
            self.location = location
            with self.assertRaises(OSError):
                flow._newest_release()

    def test_nobody_there(self):
        with mock.patch.object(flow, "_RELEASES", "http://127.0.0.1:9/x"), \
                self.assertRaises(OSError):
            flow._newest_release()

    def test_it_goes_through_the_proxy_of_this_computer(self):
        proxy, there = self.base.split("/torty9")[0], "http://github.invalid/releases"
        self.location = there + "/tag/v1.4.0"
        with mock.patch.dict(os.environ, {"http_proxy": proxy}), \
                mock.patch.object(flow, "_RELEASES", there):
            self.assertEqual(flow._newest_release(), "1.4.0")
        self.assertEqual(self.seen[0][0], there + "/latest")

    def test_it_makes_sure_who_answers_and_does_not_wait_forever(self):
        try:
            import certifi
        except ImportError:
            certifi = None
        system = ssl.create_default_context()
        system.verify_flags |= ssl.VERIFY_X509_STRICT            # as from Python 3.13 on
        with mock.patch.object(ssl, "create_default_context", return_value=system), \
                mock.patch.object(ssl.SSLContext, "load_verify_locations") as roots:
            opener = flow._web_opener()
        context, = [h._context for h in opener.handlers if hasattr(h, "_context")]
        self.assertIs(context, system)
        self.assertEqual((context.verify_mode, context.check_hostname), (ssl.CERT_REQUIRED, True))
        self.assertFalse(context.verify_flags & ssl.VERIFY_X509_STRICT)      # company networks
        if certifi is not None:
            roots.assert_called_once_with(certifi.where())       # and these, too
        opener = mock.Mock()
        opener.open.side_effect = OSError("asked")
        with mock.patch.object(flow, "_web_opener", return_value=opener), \
                self.assertRaisesRegex(OSError, "asked"):
            flow._newest_release()
        self.assertLessEqual(opener.open.call_args.kwargs["timeout"], 60)

    @unittest.skipUnless(NSApplication, "needs AppKit")
    def test_what_kind_of_network_it_is(self):
        key = Foundation.NSURLErrorNetworkUnavailableReasonKey
        for info, want in ((None, "good"), ({key: 1}, "metered"), ({}, "none")):
            error = info if info is None else mock.Mock(userInfo=lambda info=info: info)
            session = mock.Mock()
            session.dataTaskWithRequest_completionHandler_.side_effect = (
                lambda _ask, answer, error=error: answer(None, None, error) or mock.Mock())
            with mock.patch.object(Foundation, "NSURLSession", mock.Mock(
                    sessionWithConfiguration_=mock.Mock(return_value=session))):
                self.assertEqual(flow._network_now(), want)
        ask = session.dataTaskWithRequest_completionHandler_.call_args.args[0]
        self.assertFalse(ask.allowsExpensiveNetworkAccess() or ask.allowsConstrainedNetworkAccess())
        for broken, want in ((queue.Empty, "none"), (ValueError, "good")):
            with mock.patch.object(Foundation, "NSURLSession", mock.Mock(
                    sessionWithConfiguration_=mock.Mock(side_effect=broken))), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(flow._network_now(), want)
        self.assertEqual((str(ask.HTTPMethod()), dict(ask.allHTTPHeaderFields())),
                         ("HEAD", {"User-Agent": "frut-flow", "Accept-Language": "en"}))


class ScriptInstall(unittest.TestCase):
    """Whoever installed it from the source updates it: no request, no window, no setting."""

    def test_it_has_no_version_and_looks_for_none(self):
        self.assertIsNone(flow.SELF_CONTAINED_APP)
        self.assertEqual(flow._this_version(), "")

    def test_even_a_version_in_its_info_does_not_count(self):
        with mock.patch.object(flow, "_APP_INFO", {"CFBundleShortVersionString": "1.3.1"}):
            self.assertEqual(flow._this_version(), "")

    def test_a_test_build_does_not_look_either(self):
        for shown, want in (("0.0.0", ""), ("1.3.1", "1.3.1")):
            with mock.patch.object(flow, "SELF_CONTAINED_APP", Path("/x/frutflow.app")), \
                    mock.patch.object(flow, "_APP_INFO", {"CFBundleShortVersionString": shown}):
                self.assertEqual(flow._this_version(), want)


class InstallsOnAMac(_Case):
    """_MacUpdates around the download itself: who asked, what is written down, what is
    cleared away."""

    def setUp(self):
        super().setUp()
        self.apps = self.home / "Apps"
        self.running = self.apps / "frutflow.app"
        self.running.mkdir(parents=True)
        out = redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)
        patch = mock.patch.object(flow, "SELF_CONTAINED_APP", self.running)
        patch.start()
        self.addCleanup(patch.stop)

    def _mac(self, **now):
        def tell():
            self.told += 1
        up = flow._MacUpdates(self.app, tell)
        up.newest = "1.3.2"
        up.__dict__.update(now)
        return up

    def _wait(self):
        for _ in range(3):                       # one may start the next
            for t in threading.enumerate():
                if t.name == "frutflow-update":
                    t.join(5)

    def _waiting_copy(self, **now):
        work = self.apps / (flow._UPDATE_FOLDER + "x")
        (work / "new").mkdir(parents=True)
        return self._mac(state="ready", _work=work, _new=work / "new", **now)

    def test_once_off_the_main_thread_and_it_remembers_who_asked(self):
        up, ran = self._mac(problem="Before."), []
        up._install = lambda version: ran.append(
            (version, threading.current_thread() is threading.main_thread()))
        up.install(asked=False)
        self._wait()
        self.assertEqual((ran, up.state, up.asked), ([("1.3.2", False)], "fetching", False))
        self.assertEqual((up.problem, self.told), ("", 1))
        for up.state in up.BUSY:                 # clicked meanwhile: no second download,
            up.asked, self.told = False, 0
            up.install()                         # but no long wait any more, and at once
            self.assertEqual((up.asked, self.told), (True, 1))
            up.install(asked=False)
            self.assertTrue(up.asked)
        up.state = "failed"
        up.install(asked=False)                  # another day, by itself
        self._wait()
        self.assertEqual((len(ran), up.asked), (2, False))
        up.state = up.newest = ""
        up.install()
        self._wait()
        self.assertEqual((len(ran), up.state), (2, ""))

    def test_only_where_the_app_can_be_replaced(self):
        may, image = {self.apps: True, self.running: True}, False
        with mock.patch.object(flow.os, "access", lambda path, _how: may[path]), \
                mock.patch.object(flow, "_opened_from_the_download", lambda: image):
            self.assertTrue(self._mac().can_install())
            for place in may:                    # another user put it there
                may[place] = False
                self.assertFalse(self._mac().can_install())
                may[place] = True
            image = True                         # it runs off the disk image
            self.assertFalse(self._mac().can_install())
        with mock.patch.object(flow, "SELF_CONTAINED_APP", None):
            self.assertFalse(self._mac().can_install())
        with mock.patch.object(flow, "_network_now", return_value="metered"):
            self.assertEqual(self._mac()._network(), "metered")

    def test_what_a_failure_counts_for(self):
        problem = flow._UpdateProblem
        for asked, why, failures, advice in (
                (False, problem("Offline."), 1, problem.TRY),
                (True, problem("Offline."), 0, problem.TRY),
                (True, problem("Never.", "Do this.", lasting=True), 3, "Do this.")):
            up, self.told = self._waiting_copy(asked=asked, failures=0), 0
            up._failed(why)
            self._wait()
            self.assertEqual((up.state, up.problem, up.failures, up.advice, self.told),
                             ("failed", str(why), failures, advice, 1))
            self.assertEqual([p.name for p in self.apps.iterdir()], ["frutflow.app"])
            self.assertEqual(json.loads(flow.UPDATE_PATH.read_text())["failures"], failures)
        up = self._mac()
        up._failed(KeyError("CFBundle"))         # nothing for the window
        self.assertEqual((up.problem, up.advice),
                         ("Something went wrong. früt Flow is unchanged.", problem.TRY))

    def test_one_you_asked_for_is_offered_again_after_quitting(self):
        for asked, state, again in ((True, "fetching", True), (True, "ready", True),
                                    (True, "installed", False), (False, "ready", False)):
            up = self._mac()
            up.was_told()
            up.state, up.asked = state, asked
            up.stop()
            self.assertIs(self._mac().notice_due(), again, (asked, state))

    def test_quitting_is_no_failure(self):
        up = self._mac(state="fetching", _child=mock.Mock())
        up.stop()
        up._child.kill.assert_called_once_with()
        up._failed(OSError("killed"))
        self.assertEqual((up.state, up.failures, self.told), ("fetching", 0, 0))
        with mock.patch.object(flow.subprocess, "Popen") as started:
            with self.assertRaises(flow._UpdateProblem):
                up._run_tool(flow._UpdateProblem("Stopped."), "/usr/bin/true")
            with self.assertRaises(flow._UpdateProblem):
                up._download("https://example.com/x", self.home / "x", most=1)
        started.assert_not_called()

    def test_a_tool_that_starts_while_it_quits_is_stopped_too(self):
        up, tool = self._mac(), mock.MagicMock(returncode=-9)
        tool.__enter__.return_value = tool
        tool.communicate.return_value = ("", "")
        tool.stderr.read.return_value = b""
        for run in (lambda: up._run_tool(flow._UpdateProblem("Stopped."), "/usr/bin/true"),
                    lambda: up._download("https://github.com/x", self.home / "x", most=9)):
            up._over.clear()
            tool.kill.reset_mock()
            with mock.patch.object(flow.subprocess, "Popen",
                                   side_effect=lambda *_a, **_k: up.stop() or tool), \
                    self.assertRaises(flow._UpdateProblem):
                run()
            tool.kill.assert_called_once_with()

    def test_the_download_goes_through_the_proxy_of_this_mac(self):
        curl = mock.MagicMock(returncode=0)
        curl.__enter__.return_value = curl
        curl.stderr.read.return_value = b""
        for spared, used in (("example.com", True), ("github.com", False)):
            with mock.patch.dict(os.environ, {"https_proxy": "http://127.0.0.1:9",
                                              "no_proxy": spared}), \
                    mock.patch.object(flow.subprocess, "Popen", return_value=curl) as started:
                self._mac()._download("https://github.com/x", self.home / "x", most=9)
            command = started.call_args.args[0]
            self.assertEqual(command[1], "-q")               # not your own ~/.curlrc
            self.assertEqual("--proxy http://127.0.0.1:9 " in " ".join(command), used)

    def test_the_waiting_copy_is_looked_at_once_more(self):
        up, looks, go = self._waiting_copy(), [], threading.Event()
        up._our_signature = lambda: "rule"
        up._check_copy = lambda *what: looks.append(
            (what, threading.current_thread() is threading.main_thread())) or go.wait(5)
        up.check_again()
        up.check_again()                         # the next turn of the main thread
        go.set()
        self._wait()
        self.assertEqual(looks, [((up._new, "rule", "1.3.2"), False)])
        self.assertEqual((up.checked, up.state, self.told), (True, "ready", 1))
        up.checked, up._check_copy = False, mock.Mock(
            side_effect=flow._UpdateProblem("Changed."))
        up.check_again()                         # it can be asked for again, and says no
        self._wait()
        self.assertEqual((up.checked, up.state, up.problem), (False, "failed", "Changed."))
        self.assertFalse(up._new.exists())
        up.state, up._check_copy = "ready", mock.Mock()          # Try Again fetched another
        up.check_again()
        self._wait()
        self.assertTrue(up.checked)

    def test_the_swap_and_a_swap_macos_refuses(self):
        up = self._waiting_copy()
        with mock.patch.object(flow, "_swap_folders") as swap:
            self.assertTrue(up.finish())
            swap.assert_called_once_with(up._new, self.running)
            self.assertEqual((up.state, up._new.exists()), ("installed", True))
            up.state, swap.side_effect = "ready", PermissionError(1, "no")
            self.assertFalse(up.finish())
        self._wait()
        self.assertEqual((up.state, up.failures), ("failed", 3))         # it won't tomorrow
        self.assertIn("replace itself", up.problem)
        self.assertFalse(up._work)
        self.assertEqual([p.name for p in self.apps.iterdir()], ["frutflow.app"])

    def test_only_what_an_earlier_run_left_is_cleared_away(self):
        old, other = self.apps / (flow._UPDATE_FOLDER + "old"), self.apps / "Other.app"
        (old / "disk").mkdir(parents=True)
        other.mkdir()
        up = self._mac()
        now = self.apps / (flow._UPDATE_FOLDER + "now")
        now.mkdir()                              # someone clicks Update in the first minute
        with mock.patch.object(flow.os.path, "ismount", lambda path: path == old / "disk"), \
                mock.patch.object(flow, "_eject") as eject:
            up._tidy_up()
        eject.assert_called_once_with(old / "disk")
        self.assertEqual([p.exists() for p in (old, now, other, self.running)],
                         [False, True, True, True])
        with mock.patch.object(flow.os, "getuid", return_value=-1):      # another user's
            self.assertEqual(flow._update_folders(), [])


@unittest.skipUnless(NSApplication, "needs AppKit")
class WindowAndMenu(_Case):
    def setUp(self):
        super().setUp()
        self.ns = NSApplication.sharedApplication()
        self.ns.setActivationPolicy_(2)                      # no Dock icon
        self.answers = ["1.3.2"]
        app = self.app
        app._updates = self._updates(True)
        app._update_ctrl = app._settings_ctrl = app._transcribe_ctrl = app._teach_ctrl = None
        app.shown = []

        def show(by_itself=False):
            app.shown.append(by_itself)
            app._updates.was_told()
        app._show_update_window = show
        with redirect_stdout(io.StringIO()):
            app._updates.look()
        self.target = flow._menu_actions_class().alloc().initWithApp_(app)

    def test_opening_it_counts_as_told(self):
        ctrl = mock.Mock()
        self.app._update_ctrl = ctrl
        self.assertTrue(self.app._updates.notice_due())
        flow.FlowApp._show_update_window(self.app)
        ctrl.show.assert_called_once_with(False)
        self.assertFalse(self.app._updates.notice_due())

    def test_the_notice_comes_by_itself_once_and_not_in_front(self):
        self.target.updateNews_(None)
        self.target.updateNews_(None)
        self.assertEqual(self.app.shown, [True])

    def test_a_failure_shows_once_if_you_had_asked(self):
        up = self.app._updates
        up.was_told()
        up.state, up.asked = "failed", True
        self.target.updateNews_(None)
        self.target.updateNews_(None)
        self.assertEqual(self.app.shown, [True])
        self.assertFalse(up.asked)                           # so tomorrow it waits again

    def test_the_week_begins_when_the_window_closes(self):
        up, ctrl = self.app._updates, self._ctrl()
        self.now += 8 * DAY                                  # it stood open that long
        self.assertTrue(up.notice_due())
        with mock.patch.object(flow, "_sync_activation_policy"):
            ctrl.windowWillClose_(None)
            self.assertFalse(up.notice_due())
            up.newest, up.told = "", "1.3.2"
            ctrl.windowWillClose_(None)
        self.assertEqual(up.told, "1.3.2")

    def test_nothing_comes_up_while_it_installs(self):
        up = self.app._updates
        up.check_again = mock.Mock()
        for up.state in ("fetching", "ready"):
            self.target.updateNews_(None)
        self.assertEqual(self.app.shown, [])

    def test_the_open_window_follows(self):
        up, ctrl = self.app._updates, self._ctrl()
        self.app._update_ctrl = ctrl
        ctrl._win = mock.Mock(wraps=ctrl._win, isVisible=lambda: True, close=mock.Mock())
        up.state, up.asked, up.done, up.total = "fetching", True, 100, 400
        self.target.updateNews_(None)
        self.assertFalse(ctrl._bar.isHidden())
        self.assertFalse(ctrl._bar.isIndeterminate())
        self.assertAlmostEqual(ctrl._bar.doubleValue(), 0.25)
        up.state, up.problem = "failed", "No space."
        self.target.updateNews_(None)
        self.assertEqual([str(x.stringValue()) for x in (ctrl._head, ctrl._status)],
                         ["früt Flow 1.3.2 wasn’t installed", "No space."])
        self.assertEqual(self.app.shown, [])                 # it says so already
        up.state = up.newest = ""                            # that release was withdrawn
        self.target.updateNews_(None)
        ctrl._win.close.assert_called_once_with()

    def test_a_finished_download_is_put_in_place(self):
        up = self.app._updates
        up.state, up.asked = "ready", True
        up.finish, up.check_again = mock.Mock(return_value=False), mock.Mock()
        self.app._last_glyph = "🔴"                          # not in the middle of a word
        self.target.updateNews_(None)
        up.check_again.assert_not_called()
        self.assertEqual(up.waiting, "")
        self.app._last_glyph = "🎙️"
        self.target.updateNews_(None)
        up.check_again.assert_called_once_with()
        up.checked = True                                    # and it is told again
        self.target.updateNews_(None)
        up.finish.assert_called_once_with()

    def _ctrl(self):
        ctrl = flow._update_controller_class().alloc().initWithApp_(self.app)
        self.addCleanup(ctrl._win.close)
        ctrl._announce = self.said = mock.Mock()
        ctrl._win = mock.Mock(wraps=ctrl._win, isVisible=lambda: False,
                              orderFrontRegardless=mock.Mock(),      # stays off screen
                              makeKeyAndOrderFront_=mock.Mock())
        ctrl.show(by_itself=True)
        ctrl._win.orderFrontRegardless.assert_called_once()
        ctrl._win.makeKeyAndOrderFront_.assert_not_called()
        return ctrl

    def test_update_now_installs_and_keeps_your_choice(self):
        for ticked in (True, False):
            with self.subTest(ticked):
                up = self.app._updates
                up.install, up.chosen = mock.Mock(), False
                ctrl = self._ctrl()
                self.assertEqual(ctrl._always.state(), 1)        # until you have decided
                ctrl._always.setState_(int(ticked))
                self.assertFalse(self.app.cfg["install_updates"])    # "Later" decides nothing
                ctrl.go_(None)
                up.install.assert_called_once_with()
                self.assertIs(self.app.cfg["install_updates"], ticked)
                self.assertIs(json.loads(flow.CONFIG_PATH.read_text())["install_updates"], ticked)
                self.assertTrue(self._updates().chosen)          # also after a restart
                self.assertEqual(self._ctrl()._always.state(), int(ticked))
                self.app.cfg["install_updates"] = False

    def test_where_it_cannot_install_it_leads_to_the_download(self):
        up = self.app._updates
        up.can_install = lambda: False
        ctrl = self._ctrl()
        with mock.patch.object(ctrl, "_open") as opened:
            ctrl.go_(None)
            ctrl.page_(None)
        self.assertEqual([c.args[0] for c in opened.call_args_list], [
            flow._DOWNLOAD_PAGE, "https://github.com/torty9/frut-flow/releases/tag/v1.3.2"])
        up.install.assert_not_called()

    def test_its_buttons(self):
        up, ctrl = self.app._updates, self._ctrl()

        def buttons(**state):
            up.__dict__.update(state)
            ctrl.refresh()
            return [str(b.title()) for b in (ctrl._later, ctrl._page, ctrl._go) if not b.isHidden()]
        self.assertEqual(buttons(), ["Later", "What’s New", "Update Now"])
        self.assertFalse(ctrl._always.isHidden())
        self.assertEqual(buttons(can_install=lambda: False), ["Later", "What’s New", "Download…"])
        self.assertTrue(ctrl._always.isHidden())
        up.can_install = lambda: True
        self.assertEqual(buttons(state="fetching", asked=True), ["Hide"])
        self.assertEqual(buttons(state="ready"), ["Hide"])
        self.assertEqual(buttons(asked=False), ["Later", "Restart Now"])
        self.assertTrue(ctrl._bar.isHidden() and ctrl._always.isHidden())
        self.app.cfg["install_updates"] = True
        ctrl._always.setState_(0)
        ctrl.go_(None)                                       # its hidden box decides nothing
        self.assertTrue(self.app.cfg["install_updates"])
        self.assertEqual(buttons(state="installed"), ["Later", "Restart Now"])
        why = flow._UpdateProblem                            # only what the words lead to
        self.assertEqual(buttons(state="failed", advice=why.TRY),
                         ["Later", "Download Page", "Try Again"])
        self.assertTrue(ctrl._always.isHidden())
        self.assertEqual(buttons(advice=why.LATER), ["Later", "Try Again"])
        self.assertEqual(buttons(advice=why.DONT), ["Close"])
        self.assertEqual(buttons(advice="Update macOS first."), ["Close"])
        self.assertEqual((str(ctrl._later.keyEquivalent()), str(ctrl._go.keyEquivalent())),
                         ("\x1b", "\r"))

    def test_voiceover_hears_each_change_once(self):
        up, ctrl = self.app._updates, self._ctrl()
        self.said.assert_called_once()                       # it came up by itself
        ctrl._win = mock.Mock(wraps=ctrl._win, isVisible=lambda: True)
        up.state, up.total = "fetching", 400
        for up.done in (0, 100, 200):
            ctrl.refresh()
        self.assertEqual(self.said.call_count, 2)            # not at every percent
        up.state, up.problem = "failed", "No space."
        ctrl.refresh()
        self.assertIn("No space.", self.said.call_args.args[0])

    def test_everything_it_says_fits(self):
        """The longest number there will be, and every problem there is."""
        up, ctrl = self.app._updates, self._ctrl()
        up.newest = "10.12.34"
        source = Path(flow.__file__).read_text(encoding="utf-8")
        source = source[source.index("class _MacUpdates"):source.index("def _swap_folders")]
        problems = [getattr(flow._MacUpdates, n) for n in ("NO_SPACE", "BROKEN", "NO_UPDATES")]
        for call in source.split("_UpdateProblem(")[1:]:
            words = call.replace('"\n', '"').split('"')
            if not call.lstrip().startswith(("self.", "Exc")):
                problems.append("".join(words[1::2][:2 if words[2].isspace() else 1]))
        problems += ["It needs macOS 27.3 or later."]
        why = flow._UpdateProblem
        advice = [why.TRY, why.LATER, why.DONT, source.split('or later.",')[1].split('"')[1]]
        self.assertTrue(all(a.endswith(".") for a in advice), advice)
        self.assertGreater(len(problems), 10)
        self.assertTrue(all(p.endswith(".") for p in problems), problems)
        source = Path(flow.__file__).read_text(encoding="utf-8")
        waits = [line.split('"')[1] for line in source.splitlines()
                 if line.strip().startswith('return "früt Flow restarts once')]
        self.assertEqual(len(waits), 4)
        states = [dict(state="", can_install=lambda: False), dict(state="", can_install=lambda: True),
                  dict(state="fetching", asked=True), dict(state="fetching", asked=False),
                  dict(state="ready", asked=False)]
        states += [dict(state="ready", asked=True, waiting=w) for w in waits]
        states += [dict(state="failed", problem=p, advice=a) for p in problems for a in advice]
        for state in states:
            up.__dict__.update(state)
            ctrl.refresh()
            for label in (ctrl._head, ctrl._text, ctrl._status):
                box = label.frame().size
                need = label.cell().cellSizeForBounds_(((0, 0), NSMakeSize(box.width, 1000))).height
                self.assertLessEqual(need, box.height, str(label.stringValue()))

    def test_the_menu_line(self):
        up = self.app._updates
        with mock.patch.object(flow, "load_history", return_value=[]), \
                mock.patch.object(flow, "_setup_problem", return_value=None):
            def titles():
                menu = flow._build_status_menu(self.app)
                return [str(i.title()) for i in menu.itemArray()]
            self.assertEqual(titles()[1], "Update to früt Flow 1.3.2…")
            item = flow._build_status_menu(self.app).itemArray()[1]
            self.target.performSelector_withObject_(item.action(), item)
            self.assertEqual(self.app.shown, [False])        # clicked: in front
            up.newest = ""
            self.assertFalse([t for t in titles() if "Update" in t])
            self.app._updates = None                         # a script install
            self.assertFalse([t for t in titles() if "Update" in t])


def _window(**kw):
    """A stand-in for an NSWindow: by default an open one with a title bar."""
    said = dict(isVisible=True, isMiniaturized=False, styleMask=1, attachedSheet=None)
    said.update(kw)
    return types.SimpleNamespace(**{k: (lambda v=v: v) for k, v in said.items()})


@unittest.skipUnless(NSApplication, "needs AppKit")
class WaitsForAQuietMoment(_Case):
    """The new version lies beside the app: what a restart may cut off, and what not."""

    def setUp(self):
        super().setUp()
        up = self.up = self.app._updates = self._updates(True)
        up.newest, up.state, up.checked, up.asked = "1.3.2", "ready", True, True
        up.finish, up.check_again = mock.Mock(side_effect=self._finish), mock.Mock()
        self.app._update_ctrl = self.app._transcribe_ctrl = self.app._teach_ctrl = None
        self.windows, self.modal, self.hidden = [], None, False
        self.later, self.restarted = [], 0

    def _finish(self):
        self.up.state = "installed"
        return True

    def _step(self):
        """One turn of the main thread: what it waits for, or what it did."""
        ns = types.SimpleNamespace(windows=lambda: self.windows, isHidden=lambda: self.hidden,
                                   modalWindow=lambda: self.modal)

        def restart(_sender):
            self.restarted += 1
        me = types.SimpleNamespace(
            _app=self.app, restart_=restart,
            performSelector_withObject_afterDelay_=lambda *a: self.later.append(a))
        self.up.waiting = flow._what_a_restart_cuts_off(self.app, ns)
        before = self.restarted
        flow._menu_actions_class()._finish_update(me, self.up)
        return self.up.waiting if self.up.waiting is not None else (
            "restarts" if self.restarted > before else "looks again")

    def test_asked_for_it_goes_in_as_soon_as_you_have_stopped_speaking(self):
        self.app._last_glyph = "🔴"
        self.assertEqual(self._step(), "")
        self.assertEqual(self.later, [("updateNews:", None, 2.0)])       # looks again soon
        self.app._last_glyph = "🎙️"
        self._dictated(1)
        self.assertEqual(self._step(), "")
        self._dictated(3)
        self.assertEqual(self._step(), "looks again")        # it lay there meanwhile
        self.up.check_again.assert_called_once_with()
        self.up.finish.assert_not_called()
        self.up.checked = True
        self.assertEqual(self._step(), "restarts")

    def test_it_is_swapped_once_even_if_macos_refuses_to_quit(self):
        self.assertEqual((self._step(), self._step()), ("restarts", "restarts"))
        self.assertEqual(self.up.finish.call_count, 1)
        # Once it is in place, it no longer waits for ten minutes, a window or a switch.
        self.up.asked, self.windows = False, [_window()]
        self._dictated(300)
        self.assertEqual(self._step(), "restarts")

    def test_it_cuts_off_no_file_transcript_or_word(self):
        self.app.cfg["install_updates"] = True
        file = self.app._transcribe_ctrl = types.SimpleNamespace(
            _busy=True, _open=False, _state="loading", _win=_window(isVisible=False))
        for asked in (True, False):
            self.up.asked = asked
            self.assertIn("audio file is transcribed", self._step())
        self.up.asked = True
        file._busy, file._open, file._state = False, True, "done"
        file._win = _window(isVisible=False, isMiniaturized=True)
        self.assertIn("close the transcript", self._step())
        file._state, file._win = "idle", _window()
        self.assertEqual(self._step(), "looks again")        # nothing in it to lose
        file._state, file._win = "done", _window(isVisible=False)
        self.hidden = True                                   # früt Flow was hidden with it
        self.assertIn("close the transcript", self._step())
        file._open = False                                   # it was closed: seen
        self.app._teach_ctrl = types.SimpleNamespace(_open=True, _win=_window())
        self.assertIn("close Teach a Word", self._step())
        self.app._teach_ctrl._open = False
        self.up.checked = True
        self.assertEqual(self._step(), "restarts")

    def test_the_two_windows_know_that_they_are_open(self):
        """The real ones. Hidden with früt Flow, an open window looks closed."""
        teach = flow._teach_controller_class().alloc().initWithApp_(self.app)
        file = flow._transcribe_controller_class().alloc().initWithApp_(self.app)
        for ctrl in (teach, file):
            self.addCleanup(ctrl._win.close)
            ctrl._win = mock.Mock(wraps=ctrl._win, isVisible=lambda: False,      # stays off
                                  makeKeyAndOrderFront_=mock.Mock())             # the screen
        teach._bring_forward = lambda: None
        show = type(file).__dict__["show"]
        show = getattr(show, "callable", show)
        cell = dict(zip(show.__code__.co_freevars, show.__closure__))["NSApplication"]
        self.addCleanup(setattr, cell, "cell_contents", cell.cell_contents)
        cell.cell_contents = mock.Mock()
        self.hidden = True
        with mock.patch.object(flow, "_sync_activation_policy"):
            for ctrl, name, words in ((teach, "_teach_ctrl", "close Teach a Word"),
                                      (file, "_transcribe_ctrl", "close the transcript")):
                setattr(self.app, name, ctrl)
                ctrl.show()
                file._state = "done"
                self.assertIn(words, self._step())
                ctrl.windowWillClose_(None)
                file._state = "done"
                self.up.checked = False
                self.assertEqual(self._step(), "looks again")

    def test_switched_off_meanwhile_it_waits_for_restart_now(self):
        self._dictated(3600)
        self.up.asked = False
        for looks, installs in ((True, False), (False, True)):
            self.app.cfg.update(check_for_updates=looks, install_updates=installs)
            self.assertEqual(self._step(), "")
        self.up.asked = self.up.checked = True
        self.assertEqual(self._step(), "restarts")

    def test_not_under_a_dialog(self):
        self.windows = [_window(attachedSheet=object())]
        self.assertIn("close the open dialog", self._step())
        self.windows, self.modal = [], object()
        self.assertIn("close the open dialog", self._step())
        self.up.finish.assert_not_called()

    def test_by_itself_after_ten_minutes_and_under_no_open_window(self):
        self.up.asked, self.app.cfg["install_updates"] = False, True
        self._dictated(300)
        self.assertEqual(self._step(), "")
        self._dictated(601)
        self.app._update_ctrl = types.SimpleNamespace(_win=_window())
        pill = _window(styleMask=0)
        self.windows = [self.app._update_ctrl._win, pill, _window(isVisible=False), _window()]
        self.assertEqual(self._step(), "")                   # Settings, say
        self.windows[-1] = _window(isVisible=False, isMiniaturized=True)
        self.assertEqual(self._step(), "")
        self.windows.pop()
        self.up.checked = True
        self.assertEqual(self._step(), "restarts")

    def test_restart_now_ends_the_wait(self):
        self.up.asked, self.windows, self.app.cfg["install_updates"] = False, [_window()], True
        self.assertEqual(self._step(), "")
        self.up.asked = self.up.checked = True
        self.assertEqual(self._step(), "restarts")

    def test_a_swap_that_fails_restarts_nothing(self):
        self.up.finish = mock.Mock(return_value=False)
        self._step()
        self.assertEqual((self.restarted, self.later), (0, []))


if __name__ == "__main__":
    unittest.main()

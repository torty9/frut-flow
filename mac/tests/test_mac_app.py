"""The downloadable Mac app: what it does by itself on first launch, and the
one-line installer. Run from the repo root with any Python that has flow.py's
packages, e.g. the built app's own:

    build/mac/dmg/frutflow.app/Contents/Resources/python/bin/python3 -m unittest discover -s mac/tests
"""
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frutflow"))
import flow  # noqa: E402

DONT = flow._UpdateProblem.DONT


def _fake_app(folder: Path, bundle_id="com.example.test", marker="new") -> Path:
    """A frutflow.app with the real one's layout and nothing in it."""
    app = folder / "frutflow.app"
    (app / "Contents/Resources/app").mkdir(parents=True)
    (app / "Contents/Resources/python").mkdir()
    (app / "Contents/MacOS").mkdir()
    (app / "Contents/Resources/marker").write_text(marker)
    with open(app / "Contents/Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": bundle_id, "CFBundleVersion": "7"}, f)
    return app


def _sign_image(dmg: Path, name="frut-Flow-macOS") -> None:
    """An ad hoc signature: it names the image, and nobody as its maker."""
    subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", name, str(dmg)],
                   check=True, capture_output=True)


def _make_image(payload: Path, dmg: Path) -> None:
    for last in (False, False, True):    # "Resource busy", now and then
        done = subprocess.run(
            ["hdiutil", "create", "-quiet", "-ov", "-volname", "frut Flow test", "-srcfolder",
             str(payload), "-format", "UDZO", str(dmg)], check=last)
        if done.returncode == 0:
            return
        time.sleep(3)


def _write_sums(folder: Path) -> None:
    with open(folder / "SHA256SUMS", "wb") as f:
        subprocess.run(["shasum", "-a", "256", "frut-Flow-macOS.dmg"], cwd=folder, stdout=f,
                       check=True)


class KnowsWhichAppItIs(unittest.TestCase):
    def test_a_source_or_script_install_is_not_self_contained(self):
        self.assertIsNone(flow.SELF_CONTAINED_APP)
        self.assertEqual(flow.APP_BUNDLE_ID, "com.frutflow.dictation")
        self.assertTrue(flow.APP_BUNDLE_PATH.endswith("/Applications/frutflow.app"))

    def test_inside_the_bundle_it_finds_the_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = _fake_app(Path(tmp).resolve())
            with mock.patch.object(flow, "__file__",
                                   str(app / "Contents/Resources/app/flow.py")):
                found, info = flow._self_contained_app()
            self.assertEqual(found, app)
            self.assertEqual(info["CFBundleIdentifier"], "com.example.test")

    def test_it_never_starts_the_macos_27_child_process(self):
        env = {"__CFBundleIdentifier": flow.APP_BUNDLE_ID}
        with mock.patch.object(flow, "SELF_CONTAINED_APP", Path("/x/frutflow.app")), \
                mock.patch.object(flow, "_macos_major", return_value=27), \
                mock.patch.dict(os.environ, env), \
                mock.patch.object(flow.subprocess, "Popen") as popen:
            flow._run_app_in_child_if_needed()
        popen.assert_not_called()


class FirstLaunch(unittest.TestCase):
    def test_the_download_window_builds_with_its_buttons_wired(self):
        # It runs before anything else on a new Mac: a missing helper here is an
        # app that never opens.
        try:
            from Cocoa import NSApplication
        except ImportError:
            self.skipTest("needs AppKit")
        NSApplication.sharedApplication().setActivationPolicy_(2)
        actions = flow._setup_actions_class().alloc().init()
        win, bar, status, retry = flow._build_setup_window(actions)
        self.addCleanup(win.close)
        self.assertFalse(win.isVisible())
        self.assertTrue(retry.isHidden())
        self.assertEqual(status.stringValue(), "Connecting…")
        retry.setHidden_(False)
        retry.performClick_(None)
        self.assertEqual(actions.clicked, "retry")

    def test_a_fresh_config_needs_both_models_and_a_cached_one_is_skipped(self):
        cfg = {**flow.DEFAULT_CONFIG, "cleanup": "local"}
        speech, cleanup = cfg["parakeet_model"], cfg["local_repair_model"]
        for cached, expected in ((set(), [speech, cleanup]), ({speech}, [cleanup]),
                                 ({speech, cleanup}, [])):
            with mock.patch.object(flow, "_hf_cached_snapshot",
                                   side_effect=lambda r, c=cached: r in c or None):
                self.assertEqual(flow._missing_models(cfg), expected)

    def test_basic_cleanup_needs_only_the_speech_model(self):
        with mock.patch.object(flow, "_hf_cached_snapshot", return_value=None):
            self.assertEqual(flow._missing_models(dict(flow.DEFAULT_CONFIG)),
                             [flow.DEFAULT_CONFIG["parakeet_model"]])

    def test_status_line(self):
        s = flow._download_status
        self.assertEqual(s(0, 0, 0), "Connecting…")
        self.assertEqual(s(0, 3_300_000_000, 0), "0.0 of 3.3 GB")
        self.assertEqual(s(1_300_000_000, 3_300_000_000, 20_000_000),
                         "1.3 of 3.3 GB · about 2 minutes left")
        self.assertEqual(s(3_290_000_000, 3_300_000_000, 20_000_000),
                         "3.3 of 3.3 GB · about 1 minute left")
        self.assertEqual(s(0, 3_300_000_000, 200_000),
                         "0.0 of 3.3 GB · about 5 hours left")

    def test_problems_are_said_plainly(self):
        self.assertIn("disk is full", flow._download_problem(
            OSError(28, "No space left on device")))
        self.assertIn("internet", flow._download_problem(ConnectionError("x")))

    def test_the_download_counts_partial_files_and_reports_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            blobs = Path(tmp) / "models--a--b" / "blobs"
            blobs.mkdir(parents=True)
            (blobs / "done").write_bytes(b"x" * 600)
            (blobs / "half.incomplete").write_bytes(b"x" * 150)
            d = flow._ModelDownload(["a/b"])
            with mock.patch("huggingface_hub.constants.HF_HUB_CACHE", tmp):
                self.assertEqual(d.fetched(), 750)
                d.total = 700
                self.assertEqual(d.fetched(), 700)
        api = mock.Mock()
        api.return_value.model_info.side_effect = ConnectionError("offline")
        with mock.patch("huggingface_hub.HfApi", api), mock.patch("builtins.print"):
            d = flow._ModelDownload(["a/b"]).start()
            self.assertTrue(d.finished.wait(10))
        self.assertIsInstance(d.error, ConnectionError)

    def _download(self, fetch, arrived, patience=120.0):
        """_ModelDownload whose _fetch and fetched() are played by the test."""
        d = flow._ModelDownload(["a/b"])
        d.total, d._PATIENCE = 100, patience
        with mock.patch.object(d, "_fetch", side_effect=fetch) as tries, \
                mock.patch.object(d, "fetched", side_effect=arrived), \
                mock.patch.object(flow.time, "sleep") as slept, mock.patch("builtins.print"):
            d.start()
            self.assertTrue(d.finished.wait(10))
        return d, tries.call_count, [c.args[0] for c in slept.call_args_list]

    def test_a_broken_connection_is_picked_up_without_a_click(self):
        gone = ConnectionError("Connection broken")
        d, tries, waits = self._download([gone, gone, gone, None], [10, 10, 40])
        self.assertIsNone(d.error)
        self.assertEqual((tries, waits), (4, [1, 2, 1]))      # 40: something arrived

    def test_it_asks_for_help_when_nothing_arrives_or_the_disk_is_full(self):
        d, tries, waits = self._download(ConnectionError("x"), lambda: 10, patience=-1)
        self.assertIsInstance(d.error, ConnectionError)
        self.assertEqual((tries, waits), (1, []))
        d, tries, waits = self._download(OSError(28, "No space left on device"), lambda: 10)
        self.assertEqual((tries, waits), (1, []))

    def test_the_weights_come_last_and_from_the_tested_revision(self):
        repo = "mlx-community/parakeet-tdt-0.6b-v2"
        files = [mock.Mock(rfilename=n, size=s) for n, s in (
            ("model.safetensors", 2_000), ("README.md", 5), ("config.json", 30), ("vocab.txt", 9))]
        api = mock.Mock()
        api.return_value.model_info.return_value.siblings = files
        with mock.patch("huggingface_hub.HfApi", api), mock.patch("builtins.print"), \
                mock.patch("huggingface_hub.hf_hub_download") as get:
            d = flow._ModelDownload([repo])
            d._fetch()
        self.assertEqual([c.args for c in get.call_args_list],
                         [(repo, "vocab.txt"), (repo, "config.json"), (repo, "model.safetensors")])
        self.assertEqual({c.kwargs["revision"] for c in get.call_args_list},
                         {flow._MODEL_REVISIONS[repo]})
        self.assertEqual({c.kwargs["token"] for c in get.call_args_list}, {False})
        self.assertEqual(d.total, 2_039)

    def _settle(self, seen, *, ax, tap):
        app = flow.FlowApp.__new__(flow.FlowApp)
        app.cfg, app._tap_ok = {"onboarding_done": True}, tap
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "app_build"
            if seen is not None:
                record.write_text(seen)
            with mock.patch.multiple(
                    flow, APP_BUILD_PATH=record, _APP_INFO={"CFBundleVersion": "7"},
                    CONFIG_DIR=Path(tmp), _ax_trusted=lambda: ax,
                    _login_item=mock.DEFAULT, _reset_permissions=mock.DEFAULT) as m:
                app._settle_in_after_install()
            return app, m, record.read_text().strip()

    def test_the_first_launch_turns_on_start_at_login(self):
        app, m, recorded = self._settle(None, ax=False, tap=False)
        m["_login_item"].assert_called_once_with(True)
        self.assertEqual(recorded, "7")
        self.assertFalse(app.cfg["onboarding_done"])     # Welcome may show

    def test_an_update_clears_only_lost_permissions_and_respects_login_off(self):
        app, m, recorded = self._settle("6", ax=False, tap=True)
        m["_login_item"].assert_not_called()
        services = m["_reset_permissions"].call_args.args[0]
        self.assertIn("Accessibility", services)
        self.assertNotIn("ListenEvent", services)
        self.assertEqual(recorded, "7")

    def test_the_same_build_changes_nothing(self):
        app, m, _ = self._settle("7", ax=False, tap=False)
        m["_login_item"].assert_not_called()
        m["_reset_permissions"].assert_not_called()
        self.assertTrue(app.cfg["onboarding_done"])


class TwoBuildsOfMlx(unittest.TestCase):
    """The app carries MLX for macOS 14 and, for the graphics cores of an M5 or later, for 26."""

    def _loaded(self, version, chip, core="build = 26", trial=0, said=None):
        with tempfile.TemporaryDirectory() as tmp:
            app = _fake_app(Path(tmp).resolve())
            for place, text in (("old", "build = 14"),
                                ("Contents/Resources/mlx-macos26", core)):
                (app / place / "mlx").mkdir(parents=True)
                (app / place / "mlx/__init__.py").write_text("")
                (app / place / "mlx/core.py").write_text(text)
            others = {k: v for k, v in sys.modules.items() if k.split(".")[0] != "mlx"}
            with mock.patch.object(flow, "SELF_CONTAINED_APP", app), \
                    mock.patch.object(flow, "_macos_version", return_value=version), \
                    mock.patch.object(flow.subprocess, "run", side_effect=[
                        mock.Mock(stdout=chip) if isinstance(chip, str) else chip,
                        mock.Mock(returncode=trial, stderr="") if isinstance(trial, int)
                        else trial]), \
                    mock.patch.object(sys, "path", [str(app / "old"), *sys.path]), \
                    mock.patch.dict(sys.modules, others, clear=True), \
                    mock.patch("builtins.print", side_effect=said):
                flow._use_newest_mlx()
                import mlx.core
                return mlx.core.build

    def test_every_newer_chip_takes_the_second_build_whatever_its_name(self):
        for chip in ("Apple M5", "Apple M5 Pro", "Apple M5 Max", "Apple M5 Ultra", "Apple M6",
                     "Apple M6 Pro", "Apple M7 Max", "Apple M10", "Apple M12 Ultra", "Apple M40",
                     "Apple A19 Pro", "Apple A20", "Apple X1 Max"):
            self.assertEqual(self._loaded((26, 2), chip + "\n"), 26, chip)
            self.assertEqual(self._loaded((27, 0), chip + "\n"), 26, chip)

    def test_older_chips_and_systems_keep_the_first(self):
        for chip in ("Apple M1", "Apple M1 Ultra", "Apple M2 Pro", "Apple M3 Max", "Apple M4",
                     "Apple M4 Max", "Apple M1 (Virtual)", "Apple A18 Pro", "Apple A9", ""):
            self.assertEqual(self._loaded((27, 0), chip + "\n"), 14, chip)
        for version in ((14, 0), (15, 7), (26, 0), (26, 1), (0, 0)):
            self.assertEqual(self._loaded(version, "Apple M5 Max\n"), 14, version)

    def test_a_build_that_does_not_load_leaves_the_other_one(self):
        self.assertEqual(self._loaded((27, 0), "Apple M5\n", "raise ImportError('x')"), 14)
        self.assertEqual(self._loaded((27, 0), OSError("no sysctl")), 14)

    def test_a_build_that_fails_its_trial_is_never_loaded(self):
        for trial in (1, -6, 134, subprocess.TimeoutExpired("python3", 30), OSError("no python")):
            self.assertEqual(self._loaded((27, 0), "Apple M9\n", "raise SystemExit", trial), 14)

    def test_a_full_disk_does_not_keep_the_app_from_starting(self):
        full = OSError(28, "No space left on device")
        self.assertEqual(self._loaded((27, 0), "Apple M5\n", said=full), 26)
        self.assertEqual(self._loaded((27, 0), "Apple M5\n", trial=1, said=full), 14)

    def _trial(self, folder):
        return subprocess.run([sys.executable, "-B", "-c", flow._MLX_TRIAL, str(folder)],
                              capture_output=True, text=True, timeout=60)

    @unittest.skipIf(subprocess.run(["/usr/sbin/sysctl", "-n", "kern.hv_vmm_present"],
                                    capture_output=True, text=True).stdout.strip() == "1",
                     "a virtual Mac has no real graphics chip")
    def test_the_trial_passes_with_the_real_mlx(self):
        import importlib.util
        mlx = Path(importlib.util.find_spec("mlx.core").origin).parents[1]
        r = self._trial(mlx)
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_the_trial_notices_a_build_that_does_not_load_or_is_not_the_one_asked_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotEqual(self._trial(tmp).returncode, 0)          # MLX from elsewhere
            (Path(tmp) / "mlx").mkdir()
            (Path(tmp) / "mlx/__init__.py").write_text("")
            for broken in ("raise ImportError('cut short')", "import os; os._exit(134)",
                           "def __getattr__(name): raise RuntimeError('no metallib')"):
                (Path(tmp) / "mlx/core.py").write_text(broken)
                self.assertNotEqual(self._trial(tmp).returncode, 0, broken)


class InstallsAnUpdate(unittest.TestCase):
    """The app replaces itself, with real disk images and signatures (ad hoc ones: Apple's
    verdict is played). Whatever is wrong with the download, the app in use stays."""

    ID = "com.example.test"
    # As in the real rule, the part after the first " and " is asked of the disk image, too.
    RULE = f'identifier "{ID}" and (identifier "{ID}" or identifier "frut-Flow-macOS")'
    OUR_REAL_RULE = (f'identifier "{ID}" and anchor apple generic and '
                     "certificate leaf[subject.OU] = J69SPGYZMU")

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.base = Path(cls._dir.name).resolve()
        cls.good = cls.release("good", "9.9.9")

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    @classmethod
    def release(cls, name, version, change=None):
        payload, out = cls.base / name / "payload", cls.base / name / "release"
        payload.mkdir(parents=True)
        out.mkdir()
        cls.bundle(payload, version, "new")
        if change is not None:
            change(payload / "frutflow.app")
        _make_image(payload, out / "frut-Flow-macOS.dmg")
        shutil.copy(out / "frut-Flow-macOS.dmg", out.parent / "unsigned.dmg")
        _sign_image(out / "frut-Flow-macOS.dmg")
        _write_sums(out)
        return out

    @classmethod
    def bundle(cls, folder, version, marker):
        app = _fake_app(folder, cls.ID, marker)
        shutil.copy("/usr/bin/true", app / "Contents/MacOS/frutflow")
        with open(app / "Contents/Info.plist", "wb") as f:
            plistlib.dump({"CFBundleIdentifier": cls.ID, "CFBundleExecutable": "frutflow",
                           "CFBundlePackageType": "APPL",
                           "CFBundleShortVersionString": version,
                           "LSMinimumSystemVersion": "14.0"}, f)
        subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True,
                       capture_output=True)
        return app

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "Apps").mkdir()
        self.app = self.bundle(self.home / "Apps", "1.3.1", "old")
        for patch in (mock.patch.object(flow, "SELF_CONTAINED_APP", self.app),
                      mock.patch.object(shutil, "disk_usage", return_value=mock.Mock(free=1e12)),
                      mock.patch.object(flow, "APP_BUNDLE_ID", self.ID),
                      mock.patch.object(flow, "UPDATE_PATH", self.home / "update.json"),
                      mock.patch.object(flow, "_this_version", lambda: "1.3.1"),
                      mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)

    def _updates(self, rule=RULE, apple=0, tell=lambda: None):
        """A _MacUpdates that keeps in `tools` what it has started."""
        up = flow._MacUpdates(mock.Mock(cfg={}), tell)
        up.newest, up.failures, up.tools = "9.9.9", 0, []
        real = up._run_tool

        def tool(problem, *cmd, **kw):
            up.tools.append(cmd)
            if cmd[0].endswith("spctl"):
                cmd = ("/usr/bin/true" if apple == 0 else "/usr/bin/false",)
            return real(problem, *cmd, **kw)
        up._run_tool = tool
        if rule is not None:
            up._our_signature = lambda: rule
        return up

    def _install(self, release, version="9.9.9", asked=False, **kw):
        """Run it to the end, as the thread does. Returns the _MacUpdates."""
        up = self._updates(**kw)
        up.newest, up.asked = version, asked
        with mock.patch.dict(os.environ, {"FRUTFLOW_RELEASE_URL": release.as_uri()}):
            up._install(version)
        return up

    @staticmethod
    def _wait_for_its_threads():
        while some := [t for t in threading.enumerate() if t.name == "frutflow-update"]:
            for thread in some:          # the last thing one does may be to start another
                thread.join(60)

    def _now(self):
        with open(self.app / "Contents/Info.plist", "rb") as f:
            return (plistlib.load(f)["CFBundleShortVersionString"],
                    (self.app / "Contents/Resources/marker").read_text())

    def _alone(self):
        """Nothing but the app is in its folder."""
        self.assertEqual([p.name for p in self.app.parent.iterdir()], ["frutflow.app"])

    def _refused(self, words, *args, advice=flow._UpdateProblem.TRY, lasting=False, **kw):
        up = self._install(*args, **kw)
        self._wait_for_its_threads()
        self.assertEqual(up.state, "failed")
        self.assertIn(words, up.problem)
        self.assertEqual(up.advice, advice)
        self.assertEqual(up.failures, up.GIVE_UP if lasting else 1)
        self.assertEqual(self._now(), ("1.3.1", "old"))
        self._alone()
        return up

    def test_the_new_version_takes_the_old_ones_place(self):
        up = self._install(self.good)
        self.assertEqual((up.state, up.problem), ("ready", ""))
        self.assertEqual(self._now(), ("1.3.1", "old"))          # nothing touched so far
        self.assertEqual(up.done, up.total)
        self.assertTrue(up.finish())
        self.assertEqual(self._now(), ("9.9.9", "new"))
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(self.app)], check=True)
        self.assertEqual(len(list(self.app.parent.iterdir())), 2)       # the old one, hidden
        self._updates()._tidy_up()                                      # at the next start
        self._alone()

    def test_what_it_asks_of_curl_and_of_the_copy(self):
        flushed = []
        with mock.patch.object(flow, "_to_disk", lambda new: flushed.append((new, up.state))):
            up = self._updates()
            with mock.patch.dict(os.environ, {"FRUTFLOW_RELEASE_URL": self.good.as_uri()}):
                up._install("9.9.9")
        curl = up.tools[0]
        self.assertEqual(curl[:7], ("/usr/bin/curl", "-q", "-fsSL", "--proto", "=https,file",
                                    "--proto-redir", "=https"))
        self.assertEqual(curl[curl.index("--max-filesize") + 1], str(2 * 10 ** 9))
        self.assertEqual(up.tools[-1], ("/usr/bin/codesign", "--verify", "--deep", "--strict",
                                        "-R", "=" + self.RULE, str(up._new)))
        self.assertEqual((flushed, up.state), ([(up._new, "")], "ready"))

    def test_where_a_version_is_fetched_from(self):
        up, asked = self._updates(), []

        def download(url, *_args, **_kw):
            asked.append(url)
            if len(asked) == 2:
                raise OSError("far enough")
        with mock.patch.object(up, "_download", download), \
                mock.patch.dict(os.environ), self.assertRaisesRegex(OSError, "far enough"):
            os.environ.pop("FRUTFLOW_RELEASE_URL", None)
            up._fetch("9.9.9", self.home)
        release = "https://github.com/torty9/frut-flow/releases/download/v9.9.9/"
        self.assertEqual(asked, [release + "SHA256SUMS", release + "frut-Flow-macOS.dmg"])

    def test_it_tells_the_window_the_end_and_keeps_no_disk_image(self):
        told = []
        up = self._install(self.good, tell=lambda: told.append(1))
        self.assertGreaterEqual(len(told), 2)                    # the download, and the end
        self.assertEqual([p.name for p in up._work.glob("*.dmg")], [])
        self.assertFalse(os.path.ismount(up._work / "disk"))

    def test_a_damaged_download_is_refused(self):
        broken = self.home / "release"
        shutil.copytree(self.good, broken)
        with open(broken / "frut-Flow-macOS.dmg", "r+b") as f:
            f.seek(5000)
            f.write(b"xxxx")
        self._refused("damaged", broken, advice=DONT)

    def test_checksums_for_another_file_are_refused(self):
        other = self.home / "release"
        shutil.copytree(self.good, other)
        sums = (other / "SHA256SUMS").read_text()
        (other / "SHA256SUMS").write_text(sums.replace("macOS.dmg", "Windows.exe"))
        self._refused("damaged", other, advice=DONT)

    def test_someone_elses_app_is_refused(self):
        self._refused("isn’t from früt Flow’s maker", self.good, advice=DONT, lasting=True,
                      rule='identifier "com.someone.else" and identifier "frut-Flow-macOS"')

    def test_a_disk_image_that_is_not_ours_is_never_opened(self):
        unsigned, other = self.home / "unsigned", self.home / "other"
        for folder in (unsigned, other):
            shutil.copytree(self.good, folder)
        shutil.copy(self.good.parent / "unsigned.dmg", unsigned / "frut-Flow-macOS.dmg")
        _sign_image(other / "frut-Flow-macOS.dmg", "someone-else")
        for release, rule in ((unsigned, self.RULE), (other, self.RULE),
                              (self.good, self.OUR_REAL_RULE)):
            _write_sums(release)
            up = self._refused("isn’t from früt Flow’s maker", release, rule=rule,
                               advice=DONT, lasting=True)
            self.assertEqual([Path(c[0]).name for c in up.tools], ["curl", "codesign"])
            self.assertEqual(up.tools[-1][-2], "=" + rule.partition(" and ")[2])
            self.assertTrue(up.tools[-1][-1].endswith("/frut-Flow-macOS.dmg"))

    def test_an_app_changed_after_signing_is_refused(self):
        def change(app):
            (app / "Contents/Resources/marker").write_text("evil")
        self._refused("isn’t from früt Flow’s maker", self.release("changed", "9.9.9", change),
                      advice=DONT, lasting=True)

    def test_an_app_apple_has_not_approved_is_refused(self):
        up = self._refused("Apple hasn’t approved", self.good, apple=1, advice=DONT, lasting=True)
        self.assertEqual(up.tools[-1][:4], ("/usr/sbin/spctl", "--assess", "--type", "execute"))
        self.assertTrue(up.tools[-1][-1].endswith("/disk/frutflow.app"))

    def test_another_version_or_app_than_promised_is_refused(self):
        self._refused("damaged", self.good, "9.9.10", advice=DONT)
        with mock.patch.object(flow, "APP_BUNDLE_ID", "com.example.other"):
            self._refused("damaged", self.good, advice=DONT)

    def test_an_app_that_needs_a_newer_macos_is_refused_for_good(self):
        with mock.patch.object(flow, "_macos_version", return_value=(13, 6)):
            up = self._refused("It needs macOS 14.0 or later", self.good, lasting=True,
                               advice="To get the new version, update macOS first.")
        up.app.cfg.update(check_for_updates=True, install_updates=True)
        self.assertFalse(up.by_itself())
        up.failures = 0
        self.assertTrue(up.by_itself())

    def test_a_copy_that_is_not_whole_is_refused(self):
        real = flow._eject

        def eject(disk):
            real(disk)
            (disk.parent / "new/frutflow.app/Contents/Resources/marker").write_text("cut short")
        with mock.patch.object(flow, "_eject", eject):
            self._refused("damaged", self.good, advice=DONT)

    def test_a_version_that_could_not_open_itself_again_is_refused(self):
        """The helper that opens the app again runs the Python of the version just put in."""
        python = self.app / "Contents/Resources/python/bin/python3"
        with mock.patch.object(sys, "executable", str(python)):
            self._refused("can’t update itself", self.good, lasting=True)

    def test_a_copy_changed_while_it_waited_is_refused(self):
        up = self._install(self.good)
        self.assertTrue(up.checked)
        up.checked = False
        up.check_again()
        self._wait_for_its_threads()
        self.assertEqual((up.state, up.checked), ("ready", True))
        up.checked = False
        (up._new / "Contents/Resources/marker").write_text("evil")
        up.check_again()
        self._wait_for_its_threads()
        self.assertEqual((up.state, up.checked), ("failed", False))
        self.assertIn("damaged", up.problem)
        self.assertEqual(self._now(), ("1.3.1", "old"))
        self._alone()

    def test_an_older_version_put_in_its_place_meanwhile_is_refused(self):
        up = self._install(self.good)
        shutil.rmtree(up._new)
        self.bundle(up._new.parent, "1.0.0", "older")            # ours as well, and whole
        up.checked = False
        up.check_again()
        self._wait_for_its_threads()
        self.assertEqual((up.state, up.checked, self._now()), ("failed", False, ("1.3.1", "old")))

    def test_a_copy_without_a_maker_cannot_update_itself(self):
        self._refused("can’t update itself", self.good, rule=None, lasting=True)  # signed ad hoc

    def test_only_a_rule_that_names_this_app_and_its_maker_will_do(self):
        up, cannot = self._updates(rule=None), flow._UpdateProblem
        for rule in ('identifier "com.other" and anchor apple generic and '
                     "certificate leaf[subject.OU] = J69SPGYZMU",
                     f'identifier "{self.ID}" and anchor apple generic',
                     f'identifier "{self.ID}" and certificate leaf[subject.OU] = J69SPGYZMU',
                     'cdhash H"00"', ""):
            with mock.patch.object(up, "_run_tool", return_value=f"designated => {rule}\n"), \
                    self.assertRaises(cannot):
                up._our_signature()
        with mock.patch.object(up, "_run_tool",
                               return_value=f"designated => {self.OUR_REAL_RULE}\n"):
            self.assertEqual(up._our_signature(), self.OUR_REAL_RULE)

    def test_no_release_no_space_no_right_to_write(self):
        self._refused("GitHub couldn’t deliver", self.home / "nowhere",
                      advice=flow._UpdateProblem.LATER)
        up = self._updates()
        with mock.patch.dict(os.environ, {"FRUTFLOW_RELEASE_URL": "https://127.0.0.1:9"}), \
                mock.patch.object(up._over, "wait", return_value=False) as pause:
            up._install("9.9.9")                                 # nobody answers there
        self._wait_for_its_threads()
        self.assertIn("Check your internet connection", up.problem)
        self.assertEqual([c.args for c in pause.call_args_list], [(2.0 ** n,) for n in range(5)])
        with mock.patch.object(shutil, "disk_usage", return_value=mock.Mock(free=2.9e9)):
            self._refused("enough free space", self.good)
        up = self._updates()
        for folder in (self.app.parent, self.app):
            self.assertTrue(up.can_install())
            folder.chmod(0o555)
            self.addCleanup(folder.chmod, 0o755)
            self.assertFalse(up.can_install(), folder.name)
            folder.chmod(0o755)

    def test_a_disk_that_cannot_swap_folders_is_noticed_before_anything_is_fetched(self):
        with mock.patch.object(flow, "_swap_folders", side_effect=OSError(45, "not supported")):
            up = self._refused("can’t replace itself on this disk", self.good, lasting=True)
        self.assertEqual((up.tools, up.total), ([], 0))

    def test_a_try_that_was_asked_for_is_not_counted(self):
        up = self._install(self.home / "nowhere", asked=True)
        self.assertEqual((up.state, up.failures), ("failed", 0))
        with mock.patch.object(flow._MacUpdates, "_fetch", side_effect=OSError("[Errno 5] x")):
            self._refused("Something went wrong", self.good)
        self.assertEqual(json.loads(flow.UPDATE_PATH.read_text())["failures"], 1)

    def test_a_swap_that_fails_leaves_the_app(self):
        up = self._install(self.good)
        with mock.patch.object(flow, "_swap_folders", side_effect=PermissionError(1, "no")):
            self.assertFalse(up.finish())
        self._wait_for_its_threads()
        self.assertEqual((up.state, up.failures, self._now()),
                         ("failed", up.GIVE_UP, ("1.3.1", "old")))
        self._alone()

    def test_quitting_stops_the_tool_that_runs_and_is_no_failure(self):
        up = self._updates()
        real, begun = up._run_tool, threading.Event()

        def tool(problem, *cmd, **kw):
            if cmd[0].endswith("codesign"):
                begun.set()
                cmd = ("/bin/sleep", "60")
            return real(problem, *cmd, **kw)
        up._run_tool = tool
        with mock.patch.dict(os.environ, {"FRUTFLOW_RELEASE_URL": self.good.as_uri()}):
            up.install(asked=False)
            self.assertTrue(begun.wait(30))
            for _ in range(1000):
                sleeping = up._child
                if sleeping is not None:
                    break
                flow.time.sleep(0.01)
            up.stop()
            self._wait_for_its_threads()
        self.assertEqual(sleeping.returncode, -9)
        self.assertEqual((up.state, up.failures, up.problem), ("fetching", 0, ""))
        self.assertFalse(flow.UPDATE_PATH.exists())
        self.assertNotIn("attach", [c[1] for c in up.tools])
        self._updates()._tidy_up()                                      # at the next start
        self._alone()

    def test_a_download_goes_on_where_it_stopped(self):
        up, whole = self._updates(), self.home / "whole"
        whole.write_bytes(b"n" * 300_000)
        part = self.home / "part"
        part.write_bytes(b"o" * 120_000)                        # told apart from a new start
        up._download(whole.as_uri(), part, most=10 ** 6, show=True)
        self.assertEqual(part.read_bytes(), b"o" * 120_000 + b"n" * 180_000)
        self.assertEqual((up.done, up.total), (300_000, 300_000))

    def test_your_own_curl_settings_change_nothing(self):
        (self.home / ".curlrc").write_text('range = "0-9"\nmax-filesize = 5\n')
        whole = self.home / "whole"
        whole.write_bytes(b"n" * 1000)
        for name in ("CURL_HOME", "XDG_CONFIG_HOME", "HOME"):
            with mock.patch.dict(os.environ, {name: str(self.home)}):
                self._updates()._download(whole.as_uri(), self.home / name, most=10 ** 6)
            self.assertEqual((self.home / name).read_bytes(), whole.read_bytes())

    def test_a_download_that_cannot_be_written_says_the_disk_is_full(self):
        with self.assertRaises(flow._UpdateProblem) as caught:      # curl's exit 23, too
            self._updates()._download((self.good / "SHA256SUMS").as_uri(),
                                      self.home / "gone/sums", most=10 ** 6)
        self.assertIn("enough free space", str(caught.exception))
        self.assertFalse(caught.exception.lasting)

    def test_only_our_own_leftovers_are_removed(self):
        ours, other = (self.app.parent / n for n in (".frutflow-update-abc", "Other.app"))
        ours.mkdir()
        other.mkdir()
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self._updates()._tidy_up()                              # another user's
        self.assertTrue(ours.exists())
        self._updates()._tidy_up()
        self.assertEqual((ours.exists(), other.exists(), self.app.exists()), (False, True, True))

    def test_the_first_minute_spares_an_update_that_began_in_it_and_ejects_an_old_one(self):
        old = self.app.parent / ".frutflow-update-old"              # it quit while checking
        (old / "disk").mkdir(parents=True)
        self.addCleanup(subprocess.run, ["hdiutil", "detach", "-quiet", "-force",
                                         str(old / "disk")], capture_output=True)
        subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-readonly", "-noautoopen",
                        "-mountpoint", str(old / "disk"), str(self.good / "frut-Flow-macOS.dmg")],
                       check=True)
        self.assertTrue(os.path.ismount(old / "disk"))
        up, minutes = self._updates(), []

        class Over(threading.Event):
            def wait(self, timeout=None):
                if timeout != 60.0:
                    return super().wait(timeout)
                minutes.append(old.exists())
                if len(minutes) == 1:                               # the first minute
                    up._install("9.9.9")
                    return False
                return True
        up._over = Over()
        with mock.patch.dict(os.environ, {"FRUTFLOW_RELEASE_URL": self.good.as_uri()}):
            up._run()
        self.assertEqual(minutes, [True, False])
        self.assertFalse(os.path.ismount(old / "disk"))
        self.assertEqual(up.state, "ready")
        self.assertTrue(up.finish())
        self.assertEqual(self._now(), ("9.9.9", "new"))


class OneLineInstaller(unittest.TestCase):
    """install.sh against a small local release, in a throwaway home folder."""

    RULE = "anchor apple generic and certificate leaf[subject.OU] = J69SPGYZMU"

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.release = Path(cls._dir.name).resolve() / "release"
        payload = Path(cls._dir.name).resolve() / "payload"
        cls.release.mkdir()
        payload.mkdir()
        _fake_app(payload)
        cls.dmg = cls.release / "frut-Flow-macOS.dmg"
        _make_image(payload, cls.dmg)
        cls.unsigned = cls.dmg.read_bytes()
        _sign_image(cls.dmg)
        cls.signed = cls.dmg.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self._home = tempfile.TemporaryDirectory()
        self.addCleanup(self._home.cleanup)
        self.home = Path(self._home.name).resolve()
        self.apps = self.home / "Apps"
        self.dmg.write_bytes(self.signed)
        _write_sums(self.release)

    def sums(self, text):
        (self.release / "SHA256SUMS").write_text(text)

    def script(self, rule='identifier "frut-Flow-macOS"'):
        """install.sh, asking for the test image's ad hoc signature instead of ours."""
        text = (ROOT / "install.sh").read_text()
        self.assertEqual(text.count(f"-R '={self.RULE}' "), 1)
        return text.replace(self.RULE, rule)

    def install(self, script=None, **env):
        # Piped into sh with no terminal, as `curl … | sh` in a script would be.
        # launchctl is a stub: the login agent's name is the same for every home.
        stubs = self.home / "stubs"
        stubs.mkdir(exist_ok=True)
        (stubs / "launchctl").write_text("#!/bin/sh\nexit 0\n")
        (stubs / "launchctl").chmod(0o755)
        return subprocess.run(
            ["/bin/sh"], input=script or self.script(), text=True,
            capture_output=True, start_new_session=True, timeout=60,
            env={"HOME": str(self.home), "PATH": f"{stubs}:/usr/bin:/bin:/usr/sbin:/sbin",
                 "FRUTFLOW_RELEASE_URL": self.release.as_uri(), "FRUTFLOW_NO_OPEN": "1",
                 "FRUTFLOW_INSTALL_DIR": str(self.apps), **env})

    def marker(self):
        return (self.apps / "frutflow.app/Contents/Resources/marker").read_text()

    def test_installs_then_updates_in_place(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.marker(), "new")
        (self.apps / "frutflow.app/Contents/Resources/marker").write_text("older")
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.marker(), "new")
        self.assertEqual([p.name for p in self.apps.iterdir()], ["frutflow.app"])

    def test_a_download_that_fails_the_check_changes_nothing(self):
        self.assertEqual(self.install().returncode, 0)
        (self.apps / "frutflow.app/Contents/Resources/marker").write_text("mine")
        for sums in ("0" * 64 + "  frut-Flow-macOS.dmg\n", "", "abc  other.dmg\n"):
            self.sums(sums)
            r = self.install()
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("nothing was installed", r.stderr)
            self.assertEqual(self.marker(), "mine")

    def test_an_image_from_someone_else_changes_nothing(self):
        self.assertEqual(self.install().returncode, 0)
        (self.apps / "frutflow.app/Contents/Resources/marker").write_text("mine")
        old, agent = self._old_install()
        stubs = self.home / "stubs"                     # nor is it opened
        for name in ("hdiutil", "codesign"):            # this codesign isn't macOS's
            (stubs / name).write_text(f"#!/bin/sh\necho {name} >>{self.home}/used\n")
            (stubs / name).chmod(0o755)

        def refused(script=None):
            _write_sums(self.release)
            r = self.install(script, FRUTFLOW_REPLACE_OLD="1")
            self.assertEqual(r.returncode, 1)
            self.assertIn("isn't signed by früt Flow's maker, so nothing was installed", r.stderr)
            self.assertEqual(self.marker(), "mine")
            self.assertEqual([p.name for p in self.apps.iterdir()], ["frutflow.app"])
            self.assertTrue(old.exists() and agent.exists())
        refused((ROOT / "install.sh").read_text())      # the real rule: this image isn't ours
        _sign_image(self.dmg, "someone-else")
        refused()
        self.dmg.write_bytes(self.unsigned)
        refused()
        # Only the clean-up at the end has used it.
        self.assertEqual(set((self.home / "used").read_text().split()), {"hdiutil"})

    def _stub(self, name, text):
        (self.home / "stubs").mkdir(exist_ok=True)
        (self.home / "stubs" / name).write_text("#!/bin/sh\n" + text)
        (self.home / "stubs" / name).chmod(0o755)

    def test_the_running_app_is_asked_to_quit_wherever_it_is(self):
        apps = self.home / "My (new) [apps]"
        self.assertEqual(self.install(FRUTFLOW_INSTALL_DIR=str(apps)).returncode, 0)
        program = str(apps / "frutflow.app/Contents/MacOS/frutflow")
        with subprocess.Popen([program, "60"], executable="/bin/sleep") as running:
            self.assertEqual(self.install(FRUTFLOW_INSTALL_DIR=str(apps)).returncode, 0)
            running.kill()
        self.assertEqual(running.returncode, -15)       # TERM came first

    def test_a_disk_image_that_is_still_busy_spoils_nothing(self):
        self._stub("hdiutil", 'case "$*" in *-force*) ;; detach*) exit 16 ;; esac\n'
                              'exec /usr/bin/hdiutil "$@"\n')
        (self.home / "tmp").mkdir()
        r = self.install(TMPDIR=str(self.home / "tmp"))
        self.assertEqual((r.returncode, r.stderr.count("rm:")), (0, 0), r.stderr[-500:])
        self.assertEqual(list((self.home / "tmp").iterdir()), [])

    def test_stopped_during_the_copy_it_leaves_no_half_of_one(self):
        self._stub("ditto", 'mkdir -p "$2/Contents"\nkill -INT $PPID\nexit 1\n')
        r = self.install()
        self.assertIn(r.returncode, (1, 130), r.stderr)          # whichever sh sees first
        self.assertEqual(list(self.apps.iterdir()), [])

    def test_the_release_gate_refuses_an_app_apple_has_not_approved(self):
        r = subprocess.run([str(ROOT / "mac/check-dmg.sh"), str(self.dmg)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("NOT approved by Apple", r.stderr)

    def test_a_script_cut_off_halfway_does_nothing(self):
        text = (ROOT / "install.sh").read_text()
        r = subprocess.run(["/bin/sh"], input=text[:text.rindex('main "$@"')], text=True,
                           capture_output=True, env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"})
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse(self.apps.exists())

    def _old_install(self):
        old = self.home / "Applications/frutflow.app/Contents/MacOS"
        old.mkdir(parents=True)
        agent = self.home / "Library/LaunchAgents/com.frutflow.dictation.plist"
        agent.parent.mkdir(parents=True)
        agent.write_text("agent")
        return old.parents[1], agent

    def test_an_older_install_is_never_replaced_without_a_yes(self):
        old, agent = self._old_install()
        r = self.install()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nothing was changed", r.stderr)
        self.assertTrue(old.exists() and agent.exists())
        self.assertFalse((self.apps / "frutflow.app").exists())

    def test_with_a_yes_the_older_install_goes_to_the_trash(self):
        old, agent = self._old_install()
        r = self.install(FRUTFLOW_REPLACE_OLD="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(old.exists() or agent.exists())
        self.assertEqual(len(list((self.home / ".Trash").iterdir())), 2)
        self.assertEqual(self.marker(), "new")


if __name__ == "__main__":
    unittest.main()

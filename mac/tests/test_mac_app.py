"""The downloadable Mac app: what it does by itself on first launch, and the
one-line installer. Run from the repo root with any Python that has flow.py's
packages, e.g. the built app's own:

    build/mac/dmg/frutflow.app/Contents/Resources/python/bin/python3 -m unittest discover -s mac/tests
"""
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frutflow"))
import flow  # noqa: E402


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


class OneLineInstaller(unittest.TestCase):
    """install.sh against a small local release, in a throwaway home folder."""

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.release = Path(cls._dir.name).resolve() / "release"
        payload = Path(cls._dir.name).resolve() / "payload"
        cls.release.mkdir()
        payload.mkdir()
        _fake_app(payload)
        cls.dmg = cls.release / "frut-Flow-macOS.dmg"
        subprocess.run(["hdiutil", "create", "-quiet", "-volname", "frut Flow test",
                        "-srcfolder", str(payload), "-format", "UDZO", str(cls.dmg)],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self._home = tempfile.TemporaryDirectory()
        self.addCleanup(self._home.cleanup)
        self.home = Path(self._home.name).resolve()
        self.apps = self.home / "Apps"
        self.sums(subprocess.run(["shasum", "-a", "256", self.dmg.name], cwd=self.release,
                                 capture_output=True, text=True, check=True).stdout)

    def sums(self, text):
        (self.release / "SHA256SUMS").write_text(text)

    def install(self, **env):
        # Piped into sh with no terminal, as `curl … | sh` in a script would be.
        # launchctl is a stub: the login agent's name is the same for every home.
        stubs = self.home / "stubs"
        stubs.mkdir(exist_ok=True)
        (stubs / "launchctl").write_text("#!/bin/sh\nexit 0\n")
        (stubs / "launchctl").chmod(0o755)
        return subprocess.run(
            ["/bin/sh"], input=(ROOT / "install.sh").read_text(), text=True,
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

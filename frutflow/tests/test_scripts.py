"""Tests for the files AROUND flow.py: the watchdog's backoff logic, the
dependency lock, the example config, run.sh's interpreter choice, restart.sh's
shutdown wait, and the installers. Nothing here launches the app, touches
launchd, or installs anything — the watchdog, restart.sh and the installer are
sourced (their main code is guarded) and driven with stubs, and run.sh and the
GitHub installer run in a temp dir against stub python/brew/curl commands.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402  imported after adding the repository root


class WatchdogBackoffTests(unittest.TestCase):
    HARNESS = r"""
source "$WATCHDOG"
LOG="$TMP/watchdog.log"; FLOW_LOG="$TMP/flow.log"
running=0; relaunches=0; slept=""
flow_is_running() { [ "$running" -eq 1 ]; }
relaunch_app() { relaunches=$((relaunches + 1)); }
pause() { slept="$slept $1"; }
"""

    def _run(self, script: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run(
                ["/bin/bash", "-c", self.HARNESS + script],
                env={"WATCHDOG": str(ROOT / "watchdog.sh"), "TMP": tmp,
                     "HOME": tmp, "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return dict(line.split("=", 1) for line in out.stdout.split() if "=" in line)

    def test_sourcing_the_watchdog_does_not_start_its_loop(self):
        # Reaching the echo at all proves `source` returned.
        self.assertEqual(self._run('echo "sourced=yes"'), {"sourced": "yes"})

    def test_a_single_sighting_does_not_reset_the_backoff(self):
        got = self._run("""
watchdog_tick 100; watchdog_tick 120; watchdog_tick 140
echo "after_three=$consecutive_relaunches"
running=1; watchdog_tick 160            # alive 20 s after the relaunch...
echo "one_sighting=$consecutive_relaunches"
running=0; watchdog_tick 180            # ...and crashed again
echo "crashed_again=$consecutive_relaunches relaunches=$relaunches"
""")
        self.assertEqual(got["after_three"], "3")
        self.assertEqual(got["one_sighting"], "3")      # used to drop to 0 here
        self.assertEqual(got["crashed_again"], "4")
        self.assertEqual(got["relaunches"], "4")

    def test_a_sustained_healthy_run_resets_it(self):
        got = self._run("""
watchdog_tick 100; watchdog_tick 120
running=1; watchdog_tick 140; watchdog_tick 200
echo "not_yet=$consecutive_relaunches"
watchdog_tick 260                       # 120 s of unbroken health
echo "reset=$consecutive_relaunches"
""")
        self.assertEqual(got["not_yet"], "2")
        self.assertEqual(got["reset"], "0")

    def test_a_crash_restarts_the_healthy_streak(self):
        got = self._run("""
watchdog_tick 100
running=1; watchdog_tick 120; watchdog_tick 200     # 80 s healthy
running=0; watchdog_tick 212                        # crash: streak void
running=1; watchdog_tick 224; watchdog_tick 300     # only 76 s since the crash
echo "count=$consecutive_relaunches"
""")
        self.assertEqual(got["count"], "2")

    def test_fifth_consecutive_relaunch_backs_off_for_five_minutes(self):
        got = self._run("""
for t in 100 120 140 160; do watchdog_tick $t; done
echo "before=$(echo $slept | tr ' ' ',')"
watchdog_tick 180
echo "after=$(echo $slept | tr ' ' ',')"
""")
        self.assertNotIn("300", got["before"].split(","))
        self.assertEqual(got["after"].split(",")[-1], "300")


class RequirementsLockTests(unittest.TestCase):
    @staticmethod
    def _norm(name: str) -> str:
        return re.sub(r"[-_.]+", "-", name).lower()

    @staticmethod
    def _ver(text: str) -> tuple:
        return tuple(int(p) for p in re.findall(r"\d+", text)[:4])

    def _entries(self) -> dict:
        """name -> (version, [sha256 hashes]), joining backslash continuations."""
        text = (ROOT / "requirements.lock").read_text()
        entries = {}
        for line in text.replace("\\\n", " ").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pin, *opts = line.split()
                name, _, version = pin.partition("==")
                self.assertTrue(version, f"not an exact pin: {line!r}")
                hashes = [o.split(":", 1)[1] for o in opts if o.startswith("--hash=sha256:")]
                self.assertEqual(len(hashes), len(opts), f"unexpected option in {line!r}")
                entries[self._norm(name)] = (version, hashes)
        return entries

    def _lock(self) -> dict:
        return {name: version for name, (version, _) in self._entries().items()}

    def test_every_pin_is_hashed(self):
        # pip's --require-hashes mode (switched on by the first --hash) rejects
        # the WHOLE install if any one pin lacks a hash.
        for name, (_, hashes) in self._entries().items():
            self.assertTrue(hashes, f"{name} has no --hash")
            for h in hashes:
                self.assertRegex(h, r"^[0-9a-f]{64}$", name)

    def test_lock_names_its_python(self):
        text = (ROOT / "requirements.lock").read_text()
        self.assertRegex(text, r"(?m)^# python: \d+\.\d+$")   # run.sh parses this

    def test_every_declared_requirement_is_pinned_within_its_bounds(self):
        pins = self._lock()
        for raw in (ROOT / "requirements.txt").read_text().splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            name = re.match(r"[A-Za-z0-9_.\-]+", line).group(0)
            key = self._norm(name)
            self.assertIn(key, pins, f"{name} is required but not in the lock")
            pinned = self._ver(pins[key])
            for op, bound in re.findall(r"(>=|<)\s*([0-9][0-9.]*)", line):
                if op == ">=":
                    self.assertGreaterEqual(pinned, self._ver(bound),
                                            f"{name} pin is below its floor")
                else:
                    self.assertLess(pinned, self._ver(bound),
                                    f"{name} pin is above its ceiling")


# A stand-in interpreter for run.sh: answers run.sh's version probes as Python
# @VERSION@, "creates" a venv by copying itself, accepts pip, and on any other
# call reports that it launched flow.py. Every call is logged to $CALLS.
FAKE_PYTHON = r"""#!/bin/bash
V="@VERSION@"
echo "$0 $*" >> "$CALLS"
n() { local a="${1%%.*}" b="${1#*.}"; b="${b%%.*}"; echo $((a * 100 + b)); }
case "${1:-}" in
  -)  cat >/dev/null
      [ "$(n "$V")" -ge "$(n "$2")" ] && [ "$(n "$V")" -lt "$(n "$3")" ]; exit ;;
  -c) case "$2" in *'%d.%d.%d'*) echo "$V" ;; *) echo "${V%.*}" ;; esac ;;
  -m) case "$2" in venv) mkdir -p "$3/bin" && cp "$0" "$3/bin/python" ;; esac ;;
  *)  echo "LAUNCHED $*" ;;
esac
"""

# run.sh tries these before PATH; on a Mac that has them, a test meant to see
# only the stub interpreters would find a real one.
_ABSOLUTE_PY312 = ["/opt/homebrew/opt/python@3.12/bin/python3.12",
                   "/usr/local/opt/python@3.12/bin/python3.12",
                   "/opt/homebrew/bin/python3.12", "/usr/local/bin/python3.12"]
_HAS_REAL_PY312 = any(os.path.exists(p) for p in _ABSOLUTE_PY312)


class RunShPythonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.app = self.tmp / "app"
        self.bin = self.tmp / "bin"
        self.app.mkdir()
        self.bin.mkdir()
        for name in ("run.sh", "requirements.txt", "requirements.lock"):
            shutil.copy2(ROOT / name, self.app / name)
        (self.app / "flow.py").write_text("")
        brew_prefix = self.tmp / "brew"
        (brew_prefix / "opt/portaudio/lib").mkdir(parents=True)
        (brew_prefix / "opt/portaudio/lib/libportaudio.dylib").write_text("")
        self._script(self.bin / "brew", f'#!/bin/bash\n[ "$1" = --prefix ] && echo "{brew_prefix}"\nexit 0\n')
        # Always shadow /usr/bin/python3 (Apple's 3.9) so PATH order is ours.
        self.fake_python(self.bin / "python3", "3.9.6")

    @staticmethod
    def _script(path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
        return path

    def fake_python(self, path: Path, version: str) -> Path:
        return self._script(path, FAKE_PYTHON.replace("@VERSION@", version))

    def run_sh(self, **env) -> subprocess.CompletedProcess:
        full_env = {"HOME": str(self.tmp / "home"), "CALLS": str(self.tmp / "calls.log"),
                    "PATH": f"{self.bin}:/usr/bin:/bin", **env}
        return subprocess.run(["/bin/bash", str(self.app / "run.sh"), "--setup"],
                              env=full_env, capture_output=True, text=True, timeout=60)

    def calls(self) -> str:
        log = self.tmp / "calls.log"
        return log.read_text() if log.exists() else ""

    def venv_version(self) -> str:
        return re.search(r'V="([^"]+)"', (self.app / ".venv/bin/python").read_text()).group(1)

    def test_an_existing_supported_venv_is_kept(self):
        self.fake_python(self.app / ".venv/bin/python", "3.13.4")
        marker = self.app / ".venv/keep-me"
        marker.write_text("")
        self.fake_python(self.bin / "python3.12", "3.12.11")
        out = self.run_sh()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("creating virtualenv", out.stdout)
        self.assertTrue(marker.exists())
        self.assertEqual(self.venv_version(), "3.13.4")
        self.assertIn("LAUNCHED", out.stdout)

    def test_the_standalone_runtime_is_used_when_present(self):
        self.fake_python(self.app / ".runtime/bin/python3", "3.12.14")
        out = self.run_sh()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(f"{self.app}/.runtime/bin/python3 -m venv", self.calls())
        self.assertEqual(self.venv_version(), "3.12.14")

    def test_installer_handover_wins_and_a_3_15_venv_is_rebuilt(self):
        self.fake_python(self.app / ".venv/bin/python", "3.15.2")
        py312 = self.fake_python(self.tmp / "brew-py/python3.12", "3.12.11")
        out = self.run_sh(FRUTFLOW_PYTHON=str(py312))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("runs Python 3.15.2", out.stdout)
        self.assertEqual(self.venv_version(), "3.12.11")
        # 3.12 matches the lock's "# python:" line, so the lock is installed.
        self.assertIn("python deps from requirements.lock", out.stdout)

    def test_pip_is_pinned_not_upgraded_to_latest(self):
        py312 = self.fake_python(self.tmp / "brew-py/python3.12", "3.12.11")
        out = self.run_sh(FRUTFLOW_PYTHON=str(py312))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(self.calls(), r"-m pip install --quiet pip==\d+\.\d+(\.\d+)?\n")
        self.assertNotIn("--upgrade pip", self.calls())
        self.assertNotIn("--upgrade pip", (ROOT / "run.sh").read_text())

    @unittest.skipIf(_HAS_REAL_PY312, "a real Homebrew python3.12 would be found first")
    def test_python3_12_is_preferred_over_a_newer_python3(self):
        self.fake_python(self.bin / "python3", "3.15.2")
        self.fake_python(self.bin / "python3.12", "3.12.11")
        out = self.run_sh()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.venv_version(), "3.12.11")

    @unittest.skipIf(_HAS_REAL_PY312, "a real Homebrew python3.12 would be found first")
    def test_a_supported_python3_is_used_when_there_is_no_3_12(self):
        self.fake_python(self.bin / "python3", "3.14.0")
        out = self.run_sh()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.venv_version(), "3.14.0")

    @unittest.skipIf(_HAS_REAL_PY312, "a real Homebrew python3.12 would be found first")
    def test_only_unsupported_pythons_is_a_clear_error_that_keeps_the_venv(self):
        self.fake_python(self.bin / "python3", "3.15.2")
        self.fake_python(self.bin / "python3.11", "3.9.6")      # mislabelled: still rejected
        self.fake_python(self.app / ".venv/bin/python", "3.15.2")
        out = self.run_sh()
        self.assertEqual(out.returncode, 1)
        self.assertIn("needs Python 3.10 to 3.14", out.stderr)
        self.assertIn("3.15.2", out.stderr)
        self.assertIn("brew install python@3.12", out.stderr)
        self.assertTrue((self.app / ".venv/bin/python").exists())   # nothing deleted
        self.assertNotIn("LAUNCHED", out.stdout)


class RestartTests(unittest.TestCase):
    # restart.sh sourced with its process lookup, signals and sleeps stubbed.
    # `alive` is the set of pids find_flow_pids reports (parent 101 + child 102
    # on macOS 27); `exit_after` is how many pauses SIGTERM takes to work
    # (-1: never).
    HARNESS = r"""
source "$RESTART"
alive=" 101 102 "; exit_after=-1; pauses=0; newcomer=""
find_flow_pids() { for p in $alive; do echo "$p"; done; }
signal_pids() {
  local sig="$1"; shift
  echo "signal $sig $*" >> "$TMP/signals"
  if [ "$sig" = KILL ]; then for p in "$@"; do alive="${alive/ $p / }"; done; fi
}
pause() {
  pauses=$((pauses + 1))
  if [ "$exit_after" -ge 0 ] && [ "$pauses" -ge "$exit_after" ]; then
    alive=" $newcomer "
  fi
}
"""

    def _run(self, script: str) -> tuple[dict, list]:
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run(
                ["/bin/bash", "-c", self.HARNESS + script],
                env={"RESTART": str(ROOT / "restart.sh"), "TMP": tmp, "HOME": tmp,
                     "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True, timeout=30)
            signals = Path(tmp, "signals")
            sent = signals.read_text().splitlines() if signals.exists() else []
        self.assertEqual(out.returncode, 0, out.stderr)
        return dict(line.split("=", 1) for line in out.stdout.split() if "=" in line), sent

    def test_sourcing_does_not_restart_anything(self):
        got, sent = self._run('echo "sourced=yes"')
        self.assertEqual(got, {"sourced": "yes"})
        self.assertEqual(sent, [])

    def test_waits_for_both_processes_to_exit_before_returning(self):
        got, sent = self._run('exit_after=3; stop_flow_processes; echo "pauses=$pauses left=${alive// /}"')
        self.assertEqual(sent, ["signal TERM 101 102"])
        self.assertEqual(got["pauses"], "3")
        self.assertEqual(got["left"], "")

    def test_kills_what_is_still_there_after_about_ten_seconds(self):
        got, sent = self._run('stop_flow_processes; echo "pauses=$pauses left=${alive// /}"')
        self.assertEqual(sent, ["signal TERM 101 102", "signal KILL 101 102"])
        self.assertEqual(got["pauses"], "20")       # 20 x 0.5 s
        self.assertEqual(got["left"], "")

    def test_an_instance_started_meanwhile_is_not_killed(self):
        # The watchdog relaunched the app while the old one was exiting.
        got, sent = self._run('exit_after=2; newcomer=200; stop_flow_processes; '
                              'echo "left=${alive// /}"')
        self.assertEqual(sent, ["signal TERM 101 102"])
        self.assertEqual(got["left"], "200")

    # wait_for_dictation: `log_after N LINE` appends LINE at the Nth pause.
    WAIT = r"""
exit_after=-1
log_after() { at="$1"; line="$2"; }
pause() { pauses=$((pauses + 1)); [ "$pauses" = "${at:-}" ] && echo "$line" >> "$LOG"; return 0; }
prepare_flowdictate_dir
echo "10:00:00.000 [flow] timing total=1.00s queue=0.00s" >> "$LOG"
"""

    def test_a_dictation_in_progress_is_finished_first(self):
        for line in ("10:00:01.000 [flow] ● recording... (mic ready in 90 ms)",
                     "10:00:01.000 [flow] ● recording...",
                     "10:00:01.000 [flow] ● recording...\n10:00:01.500 [flow] transcribing...",
                     # two overlap: the first is done, the second still recording
                     "[flow] ● recording...\n[flow] transcribing...\n[flow] ● recording...\n"
                     "[flow] timing total=2.00s",
                     # a tap that was too short while the first is transcribed
                     "[flow] ● recording...\n[flow] transcribing...\n[flow] ● recording...\n"
                     "[flow] (too short, ignored)"):
            got, _ = self._run(self.WAIT + f"echo '{line}' >> \"$LOG\"; "
                               "echo '10:00:02.000 [flow] ■ mic stopped in 107 ms' >> \"$LOG\"; "
                               "log_after 3 '10:00:03.000 [flow] timing total=0.90s'; "
                               'wait_for_dictation; echo "pauses=$pauses"')
            self.assertEqual(got["pauses"], "4", line)     # + one for the clipboard

    def test_the_wait_for_a_dictation_is_bounded(self):
        got, _ = self._run(self.WAIT + "echo '10:00:01.000 [flow] ● recording...' >> \"$LOG\"; "
                           'wait_for_dictation; echo "pauses=$pauses"')
        self.assertEqual(got["pauses"], "40")       # 40 x 0.25 s

    def test_an_idle_or_absent_app_is_not_waited_for(self):
        for script in ("",                                       # last line: timing
                       "echo '[flow] (too short, ignored)' >> \"$LOG\"; ",
                       "echo '[flow] ● recording...' >> \"$LOG\"; alive=' '; ",
                       # died mid-dictation, then came back
                       "echo '[flow] ● recording...' >> \"$LOG\"; "
                       "echo '[flow] launching as a menu-bar app' >> \"$LOG\"; ",
                       'rm -f "$LOG"; '):
            got, _ = self._run(self.WAIT + script + 'wait_for_dictation; echo "pauses=$pauses"')
            self.assertEqual(got["pauses"], "0", script)

    def test_the_quit_command_waits_the_same_way(self):
        def function(name):
            text = (ROOT / name).read_text(encoding="utf-8")
            start = text.index("wait_for_dictation() {")
            return text[start:text.index("\n}\n", start)]
        self.assertEqual(function("Quit frutflow.command"), function("restart.sh"))
        last = (ROOT / "Quit frutflow.command").read_text(encoding="utf-8").splitlines()
        self.assertLess(last.index("wait_for_dictation"), last.index("stop_flow_processes"))

    def test_nothing_running_sends_nothing(self):
        got, sent = self._run('alive=" "; stop_flow_processes; echo "pauses=$pauses"')
        self.assertEqual(sent, [])
        self.assertEqual(got["pauses"], "0")


class InstallerManifestTests(unittest.TestCase):
    """install_payload() from "Install frut Flow.command", run on temp dirs."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dest = self.tmp / "install"

    def payload(self, name: str, files: dict) -> Path:
        src = self.tmp / name
        for rel, text in files.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text(text)
        return src

    def install(self, src: Path) -> subprocess.CompletedProcess:
        script = ('source "$INSTALLER"; SOURCE_DIR="$SRC"; INSTALL_DIR="$DEST"; '
                  'MANIFEST="$DEST/$MANIFEST_NAME"; install_payload')
        out = subprocess.run(
            ["/bin/bash", "-c", script],
            env={"INSTALLER": str(ROOT / "Install frut Flow.command"), "SRC": str(src),
                 "DEST": str(self.dest), "HOME": str(self.tmp / "home"),
                 "PATH": "/usr/bin:/bin"},
            capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out

    def test_sourcing_the_installer_installs_nothing(self):
        out = subprocess.run(
            ["/bin/bash", "-c", 'source "$INSTALLER"; echo sourced'],
            env={"INSTALLER": str(ROOT / "Install frut Flow.command"),
                 "HOME": str(self.tmp / "home"), "PATH": "/usr/bin:/bin"},
            capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "sourced")
        self.assertFalse((self.tmp / "home").exists())

    def test_reinstall_removes_only_files_the_old_payload_had_and_the_new_lacks(self):
        nfc = "Start früt Flow.command"
        nfd = "Start früt Flow.command"
        v1 = self.payload("v1", {"flow.py": "1", "old.py": "x", "assets/gone/a.png": "x",
                                 "assets/kept.png": "x", nfc: "1",
                                 "__pycache__/c.pyc": "x", "dist/build.zip": "x"})
        # Things the user (not the installer) put in the install folder.
        user = {".venv/bin/python": "", ".runtime/bin/python3": "",
                "flow.py.bak.20260101": "", "run.original.sh": "", "notes.txt": ""}
        for rel in user:
            (self.dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.dest / rel).write_text("")
        self.install(v1)
        manifest = (self.dest / ".installed-files").read_text().splitlines()
        self.assertIn("old.py", manifest)
        self.assertIn("assets/gone/a.png", manifest)
        self.assertFalse(any(m.startswith(("__pycache__", "dist", ".venv")) for m in manifest))

        # (A different size, so rsync's size+mtime quick check sees the change
        # even though both payloads were written within the same second.)
        v2 = self.payload("v2", {"flow.py": "v2", "new.py": "x", "assets/kept.png": "x",
                                 nfd: "2"})
        out = self.install(v2)
        self.assertFalse((self.dest / "old.py").exists())
        self.assertFalse((self.dest / "assets/gone").exists())   # emptied dir pruned
        self.assertTrue((self.dest / "assets/kept.png").exists())
        self.assertEqual((self.dest / "flow.py").read_text(), "v2")
        self.assertTrue((self.dest / "new.py").exists())
        # Same file under another Unicode spelling: kept, not deleted as "dropped".
        self.assertTrue((self.dest / nfc).exists())
        for rel in user:
            self.assertTrue((self.dest / rel).exists(), rel)
        self.assertIn("removed old.py", out.stdout)
        manifest = (self.dest / ".installed-files").read_text().splitlines()
        self.assertNotIn("old.py", manifest)
        self.assertIn("new.py", manifest)

    def test_an_install_without_a_manifest_deletes_nothing(self):
        (self.dest).mkdir(parents=True)
        (self.dest / "leftover.py").write_text("")
        self.install(self.payload("v1", {"flow.py": "1"}))
        self.assertTrue((self.dest / "leftover.py").exists())

    def test_manifest_entries_cannot_reach_outside_or_into_the_venv(self):
        self.dest.mkdir(parents=True)
        outside = self.tmp / "outside.txt"
        outside.write_text("")
        (self.dest / ".venv/bin").mkdir(parents=True)
        (self.dest / ".venv/bin/python").write_text("")
        (self.dest / ".installed-files").write_text(
            f"../outside.txt\n{outside}\n.venv/bin/python\nsub/../../outside.txt\n")
        self.install(self.payload("v1", {"flow.py": "1"}))
        self.assertTrue(outside.exists())
        self.assertTrue((self.dest / ".venv/bin/python").exists())


class GitHubInstallerTests(unittest.TestCase):
    """The one-file installer, run in a temp dir: curl is a stub that serves a
    local zip, brew/uname/clear are stubs, and the "downloaded" installer just
    reports that it ran."""

    SCRIPT = ROOT / "Install frut Flow from GitHub.command"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.zip = self.tmp / "served.zip"
        stubs = {
            "brew": "#!/bin/bash\nexit 0\n",
            "uname": "#!/bin/bash\necho arm64\n",
            "clear": "#!/bin/bash\nexit 0\n",
            "curl": ('#!/bin/bash\necho "$*" >> "$CALLS"\n'
                     'while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
                     'cp "$SERVED" "$out"\n'),
        }
        for name, text in stubs.items():
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)

    def serve(self, entries: dict) -> None:
        with zipfile.ZipFile(self.zip, "w") as z:
            for name, text in entries.items():
                z.writestr(name, text)

    def run_installer(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["/bin/bash", str(self.SCRIPT)], input="\n",
            env={"HOME": str(self.tmp / "home"), "TMPDIR": str(self.tmp),
                 "CALLS": str(self.tmp / "curl.log"), "SERVED": str(self.zip),
                 "PATH": f"{self.bin}:/usr/bin:/bin"},
            capture_output=True, text=True, timeout=60)

    GOOD = {
        "frut-flow-main/README.md": "",
        "frut-flow-main/frutflow/Install frut Flow.command": 'echo "INNER RAN in $(basename "$(dirname "$0")")"\n',
        "frut-flow-main/frutflow/flow.py": "",
        "frut-flow-main/frutflow/run.sh": "",
    }

    def test_downloads_verifies_and_hands_over(self):
        self.serve(self.GOOD)
        out = self.run_installer()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("INNER RAN in frutflow", out.stdout)
        curl_args = (self.tmp / "curl.log").read_text()
        for flag in ("--proto =https", "--tlsv1.2", "-fL", "--retry"):
            self.assertIn(flag, curl_args)
        self.assertIn("archive/refs/heads/main.zip", curl_args)

    def test_an_empty_download_fails(self):
        self.zip.write_bytes(b"")
        out = self.run_installer()
        self.assertEqual(out.returncode, 1)
        self.assertIn("download was empty", out.stdout)

    def test_a_truncated_download_fails(self):
        self.serve(self.GOOD)
        self.zip.write_bytes(self.zip.read_bytes()[:-40])
        out = self.run_installer()
        self.assertEqual(out.returncode, 1)
        self.assertIn("not a complete zip", out.stdout)

    def test_an_unexpected_layout_fails(self):
        for entries in ({"other-thing/frutflow/flow.py": ""},
                        {**self.GOOD, "stray.txt": ""},
                        {"frut-flow-main/frutflow/flow.py": ""}):
            with self.subTest(entries=list(entries)):
                self.serve(entries)
                out = self.run_installer()
                self.assertEqual(out.returncode, 1)
                self.assertNotIn("INNER RAN", out.stdout)

    def test_homebrew_is_downloaded_before_it_is_run(self):
        text = self.SCRIPT.read_text()
        self.assertNotRegex(text, r'bash -c "\$\(curl')
        self.assertRegex(text, r"curl -fsSL --proto '=https' --tlsv1\.2 https://raw\.githubusercontent\.com/Homebrew")
        self.assertIn('[ -n "$installer" ] || fail', text)
        # One place to pin the downloaded branch/tag.
        self.assertEqual(len(re.findall(r"(?m)^FRUTFLOW_REF=", text)), 1)


class ExampleConfigTests(unittest.TestCase):
    def test_example_config_matches_the_defaults(self):
        example = json.loads((ROOT / "config.example.json").read_text())
        self.assertEqual(example, flow.DEFAULT_CONFIG)


if __name__ == "__main__":
    unittest.main()

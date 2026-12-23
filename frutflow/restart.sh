#!/usr/bin/env bash
# Restart früt Flow (use after changing ~/.flowdictate/config.json).
# Stops the running instance and relaunches it as frutflow.app (menu-bar app).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
FLOWDICTATE_DIR="$HOME/.flowdictate"
APP="$HOME/Applications/frutflow.app"
LOG="$FLOWDICTATE_DIR/flow.log"
MAX_LOG_BYTES=$((5 * 1024 * 1024))

rotate_log_if_needed() {
  local size
  [ -f "$LOG" ] || return 0
  size="$(/usr/bin/wc -c < "$LOG" 2>/dev/null | /usr/bin/tr -d '[:space:]')"
  case "$size" in
    ""|*[!0-9]*) return 0 ;;
  esac
  if [ "$size" -ge "$MAX_LOG_BYTES" ]; then
    /bin/mv -f "$LOG" "$LOG.1" 2>/dev/null || return 0
  fi
}

prepare_flowdictate_dir() {
  umask 077
  mkdir -p "$FLOWDICTATE_DIR"
  chmod 700 "$FLOWDICTATE_DIR"
  : >> "$LOG"
  chmod 600 "$LOG"
}

process_cwd_matches_flow() {
  local pid="$1"
  local cwd
  cwd="$(LC_ALL=UTF-8 lsof -a -p "$pid" -d cwd -Fn 2>/dev/null |
    sed -n 's/^n//p' | head -n 1)"
  [ -n "$cwd" ] || return 1
  # Compare directory identity so NFC/NFD spellings of "früt" are equivalent.
  # Accept this script's folder AND the installed instance's code directory,
  # so restart works from any copy of the script, not only the one sitting
  # next to the running code.
  [ "$cwd" -ef "$SCRIPT_DIR" ] && return 0
  local code_dir=""
  if [ -f "$FLOWDICTATE_DIR/code_dir" ]; then
    code_dir="$(head -n 1 "$FLOWDICTATE_DIR/code_dir" 2>/dev/null || true)"
  fi
  [ -n "$code_dir" ] && [ -d "$code_dir" ] && [ "$cwd" -ef "$code_dir" ]
}

flow_process_matches() {
  local pid="$1"
  local args="$2"

  # Avoid comparing the full non-ASCII argv path: ps locale escaping and Unicode
  # normalization can change its bytes. The cwd/inode check establishes identity.
  if [[ "$args" == *python*"/flow.py"* ||
        "$args" == *python*" flow.py"* ||
        "$args" == *python*" ./flow.py"* ]]; then
    # The installed .app instance is identifiable by its ASCII bundle path.
    if [[ "$args" == *"frutflow.app/Contents/MacOS/"* ]]; then
      return 0
    fi
    process_cwd_matches_flow "$pid"
    return
  fi

  return 1
}

find_flow_pids() {
  local pid args
  ps -axww -o pid= -o args= | while read -r pid args; do
    [ -n "$pid" ] || continue
    case "$pid" in
      *[!0-9]*) continue ;;
    esac
    if flow_process_matches "$pid" "$args"; then
      printf '%s\n' "$pid"
    fi
  done
}

signal_pids() {  # $1 = signal name, rest = pids
  local sig="$1"
  shift
  [ "$#" -gt 0 ] || return 0
  kill "-$sig" "$@" 2>/dev/null || true
}
pause() { sleep "$1"; }

# Don't stop the app in the middle of a dictation: flow.log has one line when a
# recording starts and one when its text is done (or it was dropped). While more
# have started than ended, wait up to 10 s, then 2.5 s more, in which the app gives
# the clipboard back. Reads only the kind of line, never needs the app's help.
wait_for_dictation() {
  local i busy
  [ -n "$(find_flow_pids)" ] || return 0
  for ((i = 0; i < 40; i++)); do
    busy="$({ /usr/bin/tail -n 200 "$LOG" 2>/dev/null || true; } | LC_ALL=C /usr/bin/awk '
      /\[flow\] .* recording\.\.\./ { n++ }
      /\[flow\] (timing |\(too short|transcription queue is full)/ { if (n) n-- }
      /\[flow\] launching / { n = 0 }
      END { if (n) print "busy" }' || true)"
    if [ "$busy" != busy ]; then
      [ "$i" -eq 0 ] || pause 2.5
      return 0
    fi
    pause 0.25
  done
}

# Of the pids given, print those that are still running früt Flow. Checking
# against find_flow_pids (not just kill -0) means a recycled pid never counts,
# and an instance the watchdog starts meanwhile is never mistaken for one that
# refuses to quit.
still_running() {
  local current pid
  current=" $(find_flow_pids | tr '\n' ' ') "
  for pid in "$@"; do
    case "$current" in
      *" $pid "*) printf '%s\n' "$pid" ;;
    esac
  done
}

# Stop every running instance and return only once all are gone. On macOS 27
# the app runs as a parent plus a child process; both match and both are
# signalled. `open` while the old instance is still shutting down merely
# re-activates the dying process (LSMultipleInstancesProhibited), and the app
# then stays down — so wait for the exit, up to ~10 s, then SIGKILL what is
# left.
stop_flow_processes() {
  local pids left i
  pids="$(find_flow_pids | tr '\n' ' ')"
  [ -n "${pids// /}" ] || return 0
  # shellcheck disable=SC2086  # pids is a space-separated list of numbers
  signal_pids TERM $pids
  for ((i = 0; i < 20; i++)); do
    # shellcheck disable=SC2086
    left="$(still_running $pids | tr '\n' ' ')"
    [ -n "${left// /}" ] || return 0
    pause 0.5
  done
  echo "früt Flow did not quit within 10 s; forcing it to stop (pid ${left% })."
  # shellcheck disable=SC2086
  signal_pids KILL $left
  for ((i = 0; i < 10; i++)); do
    # shellcheck disable=SC2086
    left="$(still_running $left | tr '\n' ' ')"
    [ -n "${left// /}" ] || return 0
    pause 0.2
  done
  echo "Warning: pid ${left% } is still running after SIGKILL." >&2
}

main() {
  prepare_flowdictate_dir
  wait_for_dictation
  stop_flow_processes
  sleep 1   # let LaunchServices register the exit before `open`
  rotate_log_if_needed
  /usr/bin/open -g "$APP"
  sleep 6
  echo "früt Flow restarted (menu-bar app). Recent log:"
  { grep -v "\[flow\]\[debug\]" "$LOG" 2>/dev/null || true; } | tail -6
}

# Run only when executed, not when sourced by the test-suite.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main
fi

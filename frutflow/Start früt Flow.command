#!/bin/bash
# Double-click this file to start früt Flow. Keep the Terminal window it opens
# running while you dictate. Close the window (or press Ctrl-C) to stop.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
FLOWDICTATE_DIR="$HOME/.flowdictate"
LOG="$FLOWDICTATE_DIR/flow.log"

# The code + virtualenv to run: next to this file in a set-up folder, else the
# installed copy recorded in ~/.flowdictate/code_dir (read only) — a copy in
# the unzipped download or the DMG has no .venv of its own.
CODE_DIR=""
INSTALLED_DIR=""
if [ -f "$FLOWDICTATE_DIR/code_dir" ]; then
  INSTALLED_DIR="$(head -n 1 "$FLOWDICTATE_DIR/code_dir" 2>/dev/null || true)"
fi
for d in "$SCRIPT_DIR" "$INSTALLED_DIR"; do
  if [ -n "$d" ] && [ -x "$d/.venv/bin/python" ] && [ -f "$d/flow.py" ]; then
    CODE_DIR="$d"
    break
  fi
done
VENV_PY="${CODE_DIR:-$SCRIPT_DIR}/.venv/bin/python"

cd "${CODE_DIR:-$SCRIPT_DIR}"
clear || true
echo "Starting früt Flow — loading the speech model (a few seconds)…"
echo "Keep this window open. Hold your dictation key (Right Option unless you changed it) to dictate."
echo
# Create the log owner-only (0600): it can contain dictated text, so no other
# local user should be able to read it. APPEND + rotate at 5 MB like the
# watchdog and restart.sh do — truncating here would destroy the history the
# rotation scheme exists to preserve.
umask 077
mkdir -p "$FLOWDICTATE_DIR"
chmod 700 "$FLOWDICTATE_DIR"
if [ -f "$LOG" ] && [ "$(/usr/bin/wc -c < "$LOG" | /usr/bin/tr -d '[:space:]')" -ge $((5 * 1024 * 1024)) ] 2>/dev/null; then
  /bin/mv -f "$LOG" "$LOG.1" 2>/dev/null || true
fi
: >> "$LOG"
chmod 600 "$LOG"
if [ -z "$CODE_DIR" ]; then
  echo "früt Flow isn't set up yet: no virtualenv next to this file ($SCRIPT_DIR)"
  echo "or in the installed copy (${INSTALLED_DIR:-none recorded})."
  echo "Double-click \"Install frut Flow.command\" first."
  exit 1
fi
# force arm64 so the native speech wheels load; mirror output to the log so
# status (permissions) can be reviewed after the fact.
exec > >(tee -a "$LOG") 2>&1
exec /usr/bin/arch -arm64 "$VENV_PY" "$CODE_DIR/flow.py"

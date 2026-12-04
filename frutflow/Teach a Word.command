#!/bin/bash
# Double-click to teach früt Flow a correction — asks in up to four small
# dialog boxes (the word it got wrong, what it should have typed, then optional
# context and an optional app), no typing in Terminal. Takes effect on your
# next dictation (no restart needed).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
FLOWDICTATE_DIR="$HOME/.flowdictate"

# The code + virtualenv to run. Next to this file in an installed or set-up
# folder; but a copy in the unzipped download or the DMG has no .venv, so fall
# back to the installed copy the installer recorded in ~/.flowdictate/code_dir
# (read only).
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

if [ -z "$CODE_DIR" ]; then
  /usr/bin/osascript - "$SCRIPT_DIR" "${INSTALLED_DIR:-(none recorded)}" <<'OSA' >/dev/null 2>&1
on run argv
  display dialog "früt Flow is not set up on this Mac yet, so there is nowhere to save the word." & return & return & "No virtualenv was found next to this file (" & item 1 of argv & ") or in the installed copy (" & item 2 of argv & ")." & return & return & "Double-click \"Install frut Flow.command\" first, then try again." with title "früt Flow" buttons {"OK"} default button "OK"
end run
OSA
  exit 1
fi
VENV_PY="$CODE_DIR/.venv/bin/python"

cd "$CODE_DIR"

# NOTE: user-entered words are passed to osascript as `on run argv` ARGUMENTS,
# never interpolated into the AppleScript source. That keeps a stray quote (or a
# crafted "…" & (do shell script …) payload) as inert text instead of executable
# AppleScript. Do not "simplify" this back to string interpolation.

heard=$(/usr/bin/osascript <<'OSA' 2>/dev/null
try
  set r to text returned of (display dialog "Teach früt Flow a fix." & return & return & "What did it type WRONG?  (the word it got wrong)" default answer "" with title "Teach früt Flow" buttons {"Cancel", "Next"} default button "Next")
  return r
on error
  return ""
end try
OSA
)
[ -z "$heard" ] && exit 0

correct=$(/usr/bin/osascript - "$heard" <<'OSA' 2>/dev/null
on run argv
  set heardWord to item 1 of argv
  try
    set r to text returned of (display dialog "What should it have typed instead of \"" & heardWord & "\"?" default answer "" with title "Teach früt Flow" buttons {"Cancel", "Next"} default button "Next")
    return r
  on error
    return ""
  end try
end run
OSA
)
[ -z "$correct" ] && exit 0

context=$(/usr/bin/osascript <<'OSA' 2>/dev/null
try
  set r to text returned of (display dialog "Optional context." & return & return & "Add the sentence or situation where this fix matters. Leave blank to skip." default answer "" with title "Teach früt Flow" buttons {"Cancel", "Next"} default button "Next")
  return r
on error
  return ""
end try
OSA
)

app_context=$(/usr/bin/osascript <<'OSA' 2>/dev/null
try
  set r to text returned of (display dialog "Optional app." & return & return & "Use this fix especially in which app? Leave blank to use it everywhere." default answer "" with title "Teach früt Flow" buttons {"Cancel", "Save"} default button "Save")
  return r
on error
  return ""
end try
OSA
)

umask 077
mkdir -p "$FLOWDICTATE_DIR"
chmod 700 "$FLOWDICTATE_DIR"

if ! err="$("$VENV_PY" "$CODE_DIR/flow.py" --correct "$heard" "$correct" --correct-context "$context" --correct-app "$app_context" 2>&1 >/dev/null)"; then
  /usr/bin/osascript - "$(printf '%s' "$err" | tail -n 3)" <<'OSA' >/dev/null 2>&1
on run argv
  display dialog "Could not save the correction." & return & return & item 1 of argv with title "früt Flow" buttons {"OK"} default button "OK"
end run
OSA
  exit 1
fi

/usr/bin/osascript - "$correct" "$heard" <<'OSA' >/dev/null 2>&1
on run argv
  set c to item 1 of argv
  set h to item 2 of argv
  display dialog "Saved. früt Flow will now type \"" & c & "\" instead of \"" & h & "\" from your next dictation on." with title "früt Flow" buttons {"Great"} default button "Great"
end run
OSA

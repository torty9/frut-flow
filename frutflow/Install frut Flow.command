#!/bin/bash
# Double-click installer for people receiving frut Flow as a zip.
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "$0")" && pwd -P)"
INSTALL_DIR="$HOME/Applications/frut-flow"
APP="$HOME/Applications/frutflow.app"
FLOWDICTATE_DIR="$HOME/.flowdictate"
CODE_PTR="$FLOWDICTATE_DIR/code_dir"
AGENT="$HOME/Library/LaunchAgents/com.frutflow.dictation.plist"
LABEL="com.frutflow.dictation"
ENABLE_LOCAL_REPAIR="${FRUTFLOW_ENABLE_LOCAL_REPAIR:-1}"
PRELOAD_MODELS="${FRUTFLOW_PRELOAD_MODELS:-1}"
# Lists the files this installer copied into INSTALL_DIR, so the next install
# can delete the ones a newer version no longer ships (see below).
MANIFEST_NAME=".installed-files"
MANIFEST="$INSTALL_DIR/$MANIFEST_NAME"

enabled() {
  case "${1:-}" in
    1|true|TRUE|yes|YES|on|ON) return 0 ;;
    *) return 1 ;;
  esac
}

pause() {
  echo
  read -r -p "Press Return to close this window."
}

fail() {
  echo
  echo "Install failed: $*"
  pause
  exit 1
}

# The payload's files, relative to SOURCE_DIR, one per line, with the same
# exclusions as the rsync that copies them.
payload_files() {
  (cd "$SOURCE_DIR" && find . \
      \( -name .venv -o -name __pycache__ -o -name dist \) -prune -o \
      \( -type f -o -type l \) ! -name .DS_Store ! -name "$MANIFEST_NAME" -print) |
    sed 's|^\./||' | LC_ALL=C sort
}

# rsync copies new and changed files but never deletes, so a file dropped from
# a later version used to linger in the install folder forever. A blanket
# --delete is not an option: that folder also holds things the installer never
# copied (.venv, .runtime, flow.py.bak.*, run.original.sh, ...). So delete only
# what the PREVIOUS install's manifest says it copied and the new payload no
# longer contains. An install from before the manifest existed has none, and
# nothing is deleted that time.
remove_files_dropped_from_payload() {
  [ -f "$MANIFEST" ] || return 0
  local rel
  while IFS= read -r rel; do
    case "$rel" in
      ""|/*|..|../*|*/..|*/../*) continue ;;          # never leave INSTALL_DIR
      .venv|.venv/*|.runtime|.runtime/*) continue ;;  # never touch the interpreter
    esac
    # Still shipped? Checked as a path lookup rather than by comparing lists,
    # so an NFC vs NFD spelling of "früt" counts as the same file, as it does
    # on disk.
    if [ -e "$SOURCE_DIR/$rel" ] || [ -L "$SOURCE_DIR/$rel" ]; then
      continue
    fi
    if [ -f "$INSTALL_DIR/$rel" ] || [ -L "$INSTALL_DIR/$rel" ]; then
      rm -f "$INSTALL_DIR/$rel"
      echo "  removed $rel (no longer part of frut Flow)"
      case "$rel" in
        */*) (cd "$INSTALL_DIR" && rmdir -p "${rel%/*}" 2>/dev/null) || true ;;
      esac
    fi
  done < "$MANIFEST"
}

write_payload_manifest() {
  payload_files > "$MANIFEST.tmp"
  mv -f "$MANIFEST.tmp" "$MANIFEST"
}

# Copy SOURCE_DIR's app files into INSTALL_DIR, then prune what was dropped.
install_payload() {
  mkdir -p "$INSTALL_DIR"
  rsync -a \
    --exclude ".DS_Store" \
    --exclude ".venv" \
    --exclude "__pycache__" \
    --exclude "dist" \
    --exclude "$MANIFEST_NAME" \
    "$SOURCE_DIR"/ "$INSTALL_DIR"/
  remove_files_dropped_from_payload
  write_payload_manifest
}

load_homebrew_path() {
  if [ -x /opt/homebrew/bin/brew ]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  fi
}

# Exit 0 if interpreter $1 runs and is 3.10-3.14 (run.sh enforces the same range).
python_supported() {
  [ -x "$1" ] || return 1
  "$1" - >/dev/null 2>&1 <<'PY'
import sys
raise SystemExit(0 if (3, 10) <= sys.version_info[:2] < (3, 15) else 1)
PY
}

ensure_homebrew() {
  load_homebrew_path
  if command -v brew >/dev/null 2>&1; then
    return 0
  fi

  echo "Homebrew is needed to install the local audio and Python dependencies."
  echo "This will run the official installer from https://brew.sh."
  echo
  read -r -p "Install Homebrew now? [y/N] " answer
  case "$answer" in
    y|Y|yes|YES) ;;
    *) fail "Homebrew was not installed." ;;
  esac

  # Download first, then run: with the download inline, a failed curl handed
  # bash an EMPTY script, which "succeeded", and the user was told Homebrew had
  # been installed but was missing from PATH.
  local installer
  installer="$(curl -fsSL --proto '=https' --tlsv1.2 https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" ||
    fail "Could not download the Homebrew installer (no network connection?)."
  [ -n "$installer" ] || fail "The Homebrew installer download was empty."
  /bin/bash -c "$installer"
  load_homebrew_path
  command -v brew >/dev/null 2>&1 ||
    fail "Homebrew installed, but brew is not available on PATH."
}

# Install Homebrew's python@3.12 and hand it to run.sh (FRUTFLOW_PYTHON), which
# builds the venv from it. Not plain "python": that formula tracks the newest
# release (3.15 by late 2026), and onnxruntime/mlx ship no wheels for it yet,
# so pip failed every fresh install. 3.12 is also what requirements.lock pins.
ensure_python() {
  # An existing venv on a supported Python is kept (run.sh never rebuilds a
  # working one), so there is nothing to install for it.
  if python_supported "$INSTALL_DIR/.venv/bin/python"; then
    return 0
  fi

  local py312
  py312="$(brew --prefix python@3.12 2>/dev/null || echo /opt/homebrew/opt/python@3.12)/bin/python3.12"
  if ! python_supported "$py312"; then
    echo "Installing Python 3.12 with Homebrew..."
    echo
    brew install python@3.12 || fail "Homebrew could not install Python 3.12."
    load_homebrew_path
  fi
  python_supported "$py312" || fail "Python 3.12 is still not available at $py312."
  export FRUTFLOW_PYTHON="$py312"
}

# The interpreter the venv was built from. The app bundle needs a copy of THAT
# binary: the launcher runs it against the venv's site-packages, so a different
# Python version (e.g. whatever python3 is on PATH) crashes on import.
venv_base_python() {
  "$INSTALL_DIR/.venv/bin/python" - <<'PY'
import os, sys
cands = [getattr(sys, "_base_executable", ""), os.path.realpath(sys.executable)]
print(next(c for c in cands if c and os.path.isfile(c) and os.access(c, os.X_OK)))
PY
}

venv_python_version() {
  "$INSTALL_DIR/.venv/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])'
}

# Sourced (by the test-suite) rather than run: stop after the definitions.
if [ "${BASH_SOURCE[0]}" != "$0" ]; then
  return 0
fi

clear || true
echo "frut Flow installer"
echo

if [ "$(uname -m)" != "arm64" ]; then
  fail "This version is built for Apple Silicon Macs."
fi

# mlx publishes wheels only for macOS 14+; gating here beats a cryptic pip
# "no matching distribution" failure after minutes of Homebrew setup.
MACOS_MAJOR="$(/usr/bin/sw_vers -productVersion | cut -d. -f1)"
if [ "${MACOS_MAJOR:-0}" -lt 14 ]; then
  fail "frut Flow needs macOS 14 (Sonoma) or newer — this Mac runs $(/usr/bin/sw_vers -productVersion)."
fi

ensure_homebrew
ensure_python

mkdir -p "$HOME/Applications"

if [ "$SOURCE_DIR" != "$INSTALL_DIR" ]; then
  echo "Installing app files to:"
  echo "  $INSTALL_DIR"
  echo
  install_payload
else
  echo "App files are already in $INSTALL_DIR"
  echo
fi

cd "$INSTALL_DIR"
chmod +x ./*.sh ./*.command 2>/dev/null || true

umask 077
mkdir -p "$FLOWDICTATE_DIR"
chmod 700 "$FLOWDICTATE_DIR"
printf "%s\n" "$INSTALL_DIR" > "$CODE_PTR"
chmod 600 "$CODE_PTR"

echo "Installing dependencies and writing the default config..."
echo
setup_args=(--setup)
# Turn on on-device repair for a FRESH install only. Re-running the installer
# to upgrade must not flip a user who deliberately switched cleanup back to
# "basic" (and would otherwise re-download the ~1 GB repair model for them).
if enabled "$ENABLE_LOCAL_REPAIR" && [ ! -f "$FLOWDICTATE_DIR/config.json" ]; then
  setup_args+=(--enable-local-repair)
fi
"$INSTALL_DIR/run.sh" "${setup_args[@]}"

if enabled "$PRELOAD_MODELS"; then
  echo
  echo "Downloading and warming local models..."
  echo "This can take a while the first time. Future launches use the local cache."
  echo
  "$INSTALL_DIR/run.sh" --preload-models
fi

create_app_bundle() {
  if [ -d "$APP" ]; then
    # Keep the permissioned bundle, but refresh its embedded Python when the
    # venv's Python moved on: the old copied binary would otherwise run
    # against the venv's site-packages for ANOTHER version — an ABI mismatch
    # that crashes at launch and feeds the watchdog's relaunch loop.
    local want have python_path
    want="$(venv_python_version)"
    have="$("$APP/Contents/MacOS/python3" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo missing)"
    if [ "$have" != "$want" ]; then
      echo "Updating the app bundle's Python ($have -> $want)..."
      python_path="$(venv_base_python)"
      cp -f "$python_path" "$APP/Contents/MacOS/python3"
      chmod +x "$APP/Contents/MacOS/python3"
      # set-icon.py attaches the app icon as a Finder custom icon (an "Icon^M"
      # file plus a FinderInfo xattr on the bundle). codesign refuses to sign a
      # bundle carrying that ("Finder information, or similar detritus not
      # allowed"), so strip it first; set-icon.py puts it back after this step.
      xattr -d com.apple.FinderInfo "$APP" >/dev/null 2>&1 || true
      rm -f "$APP/Icon"$'\r'
      if command -v codesign >/dev/null 2>&1; then
        codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
      fi
      echo "(If macOS asks for one of frutflow's three permissions again, re-allow"
      echo " frutflow in Privacy & Security.)"
    else
      echo "Using existing app bundle:"
      echo "  $APP"
    fi
    echo
    return 0
  fi

  echo "Creating app bundle:"
  echo "  $APP"
  echo

  mkdir -p "$APP/Contents/MacOS"

  cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleDisplayName</key>
  <string>frutflow</string>
  <key>CFBundleExecutable</key>
  <string>frutflow</string>
  <key>CFBundleIdentifier</key>
  <string>com.frutflow.dictation</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>frutflow</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>LSMultipleInstancesProhibited</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSMicrophoneUsageDescription</key>
  <string>frutflow records your voice to transcribe it into text on-device.</string>
</dict>
</plist>
PLIST

  cat > "$APP/Contents/MacOS/frutflow" <<'LAUNCHER'
#!/bin/bash
# frutflow.app launcher. The bundle is the macOS permission owner; flow.py and
# the virtualenv live outside the bundle so updating the app code does not
# require re-signing the permissioned bundle.
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
BUNDLE_PY="$HERE/python3"
FLOWDICTATE_DIR="$HOME/.flowdictate"
LOG="$FLOWDICTATE_DIR/flow.log"
PTR="$FLOWDICTATE_DIR/code_dir"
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

umask 077
mkdir -p "$FLOWDICTATE_DIR"
chmod 700 "$FLOWDICTATE_DIR"
rotate_log_if_needed
: >> "$LOG"
chmod 600 "$LOG"

CODE_DIR=""
if [ -f "$PTR" ]; then
  d="$(cat "$PTR")"
  [ -n "$d" ] && [ -f "$d/flow.py" ] && CODE_DIR="$d"
fi

if [ -z "$CODE_DIR" ]; then
  echo "[frutflow] Cannot find flow.py. Re-run Install frut Flow.command." >> "$LOG"
  exit 1
fi

SP=""
for cand in "$CODE_DIR"/.venv/lib/python*/site-packages; do
  [ -d "$cand" ] && SP="$cand" && break
done
if [ -z "$SP" ]; then
  # Running without the virtualenv would only crash on the first import and
  # feed the watchdog a relaunch loop; say what is wrong instead.
  echo "[frutflow] No virtualenv under $CODE_DIR (.venv missing). Re-run Install frut Flow.command." >> "$LOG"
  exit 1
fi

export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:$PATH"
export DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}"
export PYTHONPATH="${SP:+$SP:}${PYTHONPATH:-}"
export PYTHONNOUSERSITE=1

cd "$CODE_DIR" || exit 1
exec /usr/bin/arch -arm64 "$BUNDLE_PY" "$CODE_DIR/flow.py" >> "$LOG" 2>&1
LAUNCHER

  chmod +x "$APP/Contents/MacOS/frutflow"
  python_path="$(venv_base_python)"
  cp "$python_path" "$APP/Contents/MacOS/python3"
  chmod +x "$APP/Contents/MacOS/python3"

  if command -v codesign >/dev/null 2>&1; then
    codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
  fi
}

create_launch_agent() {
  mkdir -p "$HOME/Library/LaunchAgents"
  "$INSTALL_DIR/.venv/bin/python" - "$AGENT" "$INSTALL_DIR/watchdog.sh" "$APP" <<'PY'
import plistlib
import sys
from pathlib import Path

agent_path = Path(sys.argv[1])
watchdog = sys.argv[2]
app_bundle = sys.argv[3]
plist = {
    "Label": "com.frutflow.dictation",
    "ProgramArguments": ["/bin/bash", watchdog],
    "RunAtLoad": True,
    # Keep the watchdog alive only while frutflow.app exists. Dragging the app
    # to the Trash is how Mac users uninstall; with a plain KeepAlive the agent
    # kept relaunching a missing app at every login, forever.
    "KeepAlive": {"PathState": {app_bundle: True}},
}
with agent_path.open("wb") as f:
    plistlib.dump(plist, f)
PY

  chmod 644 "$AGENT"
  /bin/launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
  /bin/launchctl bootstrap "gui/$(id -u)" "$AGENT" >/dev/null 2>&1 || true
  /bin/launchctl enable "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
}

create_app_bundle

if [ -x "$INSTALL_DIR/.venv/bin/python" ] && [ -f "$INSTALL_DIR/assets/frut-flow.icns" ]; then
  "$INSTALL_DIR/.venv/bin/python" "$INSTALL_DIR/set-icon.py" >/dev/null 2>&1 || true
fi

create_launch_agent

echo
echo "Setup finished."
echo
echo "One-time permission step:"
echo "Open System Settings > Privacy & Security and allow frutflow for:"
echo "- Microphone"
echo "- Accessibility (Device Control and Data Access in macOS 27.0 to 27.2,"
echo "  System & App Protection Override since 27.3)"
echo "- Input Monitoring"
echo
echo "If frutflow is not listed yet, press Return below to launch it once,"
echo "then open Privacy & Security again."
echo
read -r -p "Press Return to start frut Flow now."

/usr/bin/open -g "$APP"

echo
echo "frut Flow is installed."
echo "You can start it later from:"
echo "  $APP"
echo
read -r -p "Press Return to close this window."

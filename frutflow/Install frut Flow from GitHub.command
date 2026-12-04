#!/bin/bash
# Single-file installer: send this file to someone, and it downloads the app
# from GitHub before running the normal macOS installer.
set -euo pipefail

# WHAT gets installed. There are no tagged releases yet, so this follows the
# tip of the main branch: whoever runs this file gets whatever main holds at
# that moment, including changes made after the file was sent. To pin a
# release once one is tagged, change this to "tags/<tag>" (e.g. "tags/v1.0");
# GitHub serves branches and tags alike at archive/refs/<ref>.zip.
FRUTFLOW_REF="${FRUTFLOW_REF:-heads/main}"
REPO_ZIP_URL="${FRUTFLOW_REPO_ZIP_URL:-https://github.com/torty9/frut-flow/archive/refs/$FRUTFLOW_REF.zip}"
TMP_ROOT=""

cleanup() {
  if [ -n "$TMP_ROOT" ] && [ -d "$TMP_ROOT" ]; then
    rm -rf "$TMP_ROOT"
  fi
}
trap cleanup EXIT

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

load_homebrew_path() {
  if [ -x /opt/homebrew/bin/brew ]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  fi
}

ensure_homebrew() {
  load_homebrew_path
  if command -v brew >/dev/null 2>&1; then
    return 0
  fi

  echo "Homebrew is required to install PortAudio and Python packages."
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

# Python is NOT installed here: the downloaded "Install frut Flow.command" run
# below installs Homebrew's python@3.12 (or keeps a working existing venv), and
# keeping that logic in one place stops the two installers drifting apart.

clear || true
echo "frut Flow one-file installer"
echo

if [ "$(uname -m)" != "arm64" ]; then
  fail "This version is built for Apple Silicon Macs."
fi

ensure_homebrew

TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/frut-flow-install.XXXXXX")"
ZIP_PATH="$TMP_ROOT/frut-flow.zip"
EXTRACT_DIR="$TMP_ROOT/source"
mkdir -p "$EXTRACT_DIR"

echo
echo "Downloading frut Flow from GitHub..."
echo "  $REPO_ZIP_URL"
echo
curl --proto '=https' --tlsv1.2 -fL --retry 3 --retry-delay 2 --connect-timeout 30 \
  -o "$ZIP_PATH" "$REPO_ZIP_URL" ||
  fail "Could not download frut Flow from GitHub (no network connection?)."
[ -s "$ZIP_PATH" ] || fail "The frut Flow download was empty."
/usr/bin/unzip -tqq "$ZIP_PATH" >/dev/null 2>&1 ||
  fail "The frut Flow download is not a complete zip file. Please try again."

ditto -x -k "$ZIP_PATH" "$EXTRACT_DIR" || fail "Could not unpack the GitHub zip."

# A GitHub archive holds exactly one folder, "frut-flow-<ref>", with the app in
# its frutflow/ subfolder. Anything else is not the download we asked for.
shopt -s nullglob dotglob
top=("$EXTRACT_DIR"/*)
shopt -u nullglob dotglob
if [ "${#top[@]}" -ne 1 ] || [ ! -d "${top[0]}" ]; then
  fail "The GitHub zip does not contain the expected single frut-flow folder."
fi
SOURCE_DIR="${top[0]}"
case "$(basename "$SOURCE_DIR")" in
  frut-flow-*) ;;
  *) fail "The GitHub zip contains '$(basename "$SOURCE_DIR")', not a frut-flow folder." ;;
esac

APP_DIR="$SOURCE_DIR/frutflow"
if [ ! -f "$APP_DIR/Install frut Flow.command" ]; then
  # Backward-compatible fallback for archives that put the app directly at root.
  APP_DIR="$SOURCE_DIR"
fi
INSTALLER="$APP_DIR/Install frut Flow.command"
[ -f "$INSTALLER" ] && [ -f "$APP_DIR/flow.py" ] && [ -f "$APP_DIR/run.sh" ] ||
  fail "The downloaded repo does not contain the macOS installer and app files."
chmod +x "$INSTALLER"

export FRUTFLOW_ENABLE_LOCAL_REPAIR="${FRUTFLOW_ENABLE_LOCAL_REPAIR:-1}"
export FRUTFLOW_PRELOAD_MODELS="${FRUTFLOW_PRELOAD_MODELS:-1}"

echo "Starting the frut Flow installer..."
echo
/bin/bash "$INSTALLER"

#!/bin/sh
# Install früt Flow on a Mac, in one line:
#
#   curl -fsSL https://raw.githubusercontent.com/torty9/frut-flow/main/install.sh | sh
#
# Downloads the latest release, checks it against the release's SHA256SUMS and for
# the signature of früt Flow's maker, puts frutflow.app in Applications and opens
# it. No password, no Homebrew. Run it again to update. A download that fails a
# check is never opened, and früt Flow on this Mac stays as it is.
#
# Optional, as environment variables:
#   FRUTFLOW_INSTALL_DIR    where frutflow.app goes (default /Applications)
#   FRUTFLOW_NO_OPEN=1      don't open it afterwards
#   FRUTFLOW_REPLACE_OLD=1  replace an older Terminal install without asking
#   FRUTFLOW_RELEASE_URL    fetch the release files from here (a mirror; same checks)
set -eu

BASE="${FRUTFLOW_RELEASE_URL:-https://github.com/torty9/frut-flow/releases/latest/download}"
DMG=frut-Flow-macOS.dmg
OLD_APP="$HOME/Applications/frutflow.app"
OLD_AGENT="$HOME/Library/LaunchAgents/com.frutflow.dictation.plist"
TMP=""
new=""

say() { printf '%s\n' "$*"; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

cleanup() {
  [ -n "$TMP" ] || return 0
  # -force: a virus scanner may still be reading it.
  hdiutil detach -quiet -force "$TMP/dmg" >/dev/null 2>&1 || true
  rm -rf "$TMP" 2>/dev/null || true
  [ -z "$new" ] || rm -rf "$new"            # half a copy, if this was interrupted
}

# quit <path inside an app bundle>: ask what runs from there to quit, and wait.
quit() {
  here=$(printf '%s' "$1" | sed 's/[][(){}.*+?^$|\\]/\\&/g')      # pkill reads it as a pattern
  pkill -TERM -f "^$here" 2>/dev/null || return 0
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    pgrep -f "^$here" >/dev/null 2>&1 || return 0
    sleep 0.5
  done
  fail "früt Flow is still running. Quit it from the menu bar, then run this again."
}

# The older install ran from ~/Applications with a login agent that restarts it.
# Two copies would fight over the dictation key, so this one takes its place.
has_old_install() { [ -d "$OLD_APP" ] && [ ! -d "$OLD_APP/Contents/Resources/python" ]; }

ask_about_old_install() {
  has_old_install || return 0
  [ "${FRUTFLOW_REPLACE_OLD:-0}" != 1 ] || return 0
  say "An older früt Flow is installed in $HOME/Applications."
  say "This replaces it. Your settings, history and learned words stay."
  # Our own input is this script, so the answer comes from the terminal itself.
  if ! { printf 'Move the old app to the Trash? [y/N] ' >/dev/tty && read -r answer </dev/tty; } 2>/dev/null; then
    fail "nothing was changed. Run it in a Terminal window, or set FRUTFLOW_REPLACE_OLD=1."
  fi
  case "$answer" in
    y | Y | yes | YES) ;;
    *) fail "nothing was changed" ;;
  esac
}

retire_old_install() {
  has_old_install || return 0
  launchctl bootout "gui/$(id -u)/com.frutflow.dictation" >/dev/null 2>&1 || true
  quit "$OLD_APP/Contents/MacOS/"
  mkdir -p "$HOME/.Trash"
  stamp=$(date +%Y%m%d-%H%M%S)
  mv "$OLD_APP" "$HOME/.Trash/frutflow old $stamp.app" ||
    fail "couldn't move $OLD_APP to the Trash"
  if [ -f "$OLD_AGENT" ]; then mv "$OLD_AGENT" "$HOME/.Trash/com.frutflow.dictation $stamp.plist"; fi
  say "Moved the old app to the Trash. Its files in $HOME/Applications/frut-flow are no longer used."
}

main() {
  [ "$(uname -s)" = Darwin ] ||
    fail "this installs the Mac app. For Windows: $BASE/frut-Flow-Windows.exe"
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ] ||
    fail "früt Flow needs a Mac with an Apple chip (M1 or newer)"
  version=$(sw_vers -productVersion)
  [ "${version%%.*}" -ge 14 ] || fail "früt Flow needs macOS 14 or newer (this Mac has $version)"

  dest="${FRUTFLOW_INSTALL_DIR:-/Applications}"
  if [ -z "${FRUTFLOW_INSTALL_DIR:-}" ] && [ ! -w "$dest" ]; then dest="$HOME/Applications"; fi
  mkdir -p "$dest"
  ask_about_old_install

  trap cleanup EXIT
  trap 'exit 130' INT TERM
  TMP=$(mktemp -d "${TMPDIR:-/tmp}/frut-flow.XXXXXX")
  say "Downloading früt Flow..."
  curl -fsSL --proto '=https,file' --proto-redir '=https' --retry 3 -o "$TMP/sums" "$BASE/SHA256SUMS" ||
    fail "couldn't reach the früt Flow download (no internet?)"
  curl -fL --progress-bar --proto '=https,file' --proto-redir '=https' --retry 3 -o "$TMP/$DMG" "$BASE/$DMG" ||
    fail "the download stopped; run this again"
  want=$(awk -v name="$DMG" '$2 == name || $2 == "*" name { print $1; exit }' "$TMP/sums")
  got=$(shasum -a 256 "$TMP/$DMG" | awk '{ print $1 }')
  [ -n "$want" ] && [ "$want" = "$got" ] ||
    fail "the download doesn't match its checksum, so nothing was installed"
  # The checksum comes from the same place as the download. This tells who made it:
  # J69SPGYZMU is our team at Apple. codesign is part of macOS itself.
  /usr/bin/codesign --verify --strict \
    -R '=anchor apple generic and certificate leaf[subject.OU] = J69SPGYZMU' "$TMP/$DMG" 2>/dev/null ||
    fail "the download isn't signed by früt Flow's maker, so nothing was installed"

  mkdir "$TMP/dmg"
  hdiutil attach -quiet -nobrowse -readonly -noautoopen -mountpoint "$TMP/dmg" "$TMP/$DMG" ||
    fail "couldn't open the download"
  # Copied beside its final place first: a copy that fails leaves the old version be.
  new="$dest/.frutflow.app.installing"
  rm -rf "$new"
  ditto "$TMP/dmg/frutflow.app" "$new" || { rm -rf "$new"; fail "couldn't copy the app to $dest"; }
  xattr -dr com.apple.quarantine "$new" 2>/dev/null || true     # it passed the checks above

  retire_old_install
  quit "$dest/frutflow.app/Contents/MacOS/"
  whole=$new
  new=""                                    # from here on it is the app, and stays
  rm -rf "$dest/frutflow.app"
  mv "$whole" "$dest/frutflow.app"
  say "Installed $dest/frutflow.app"
  if [ "${FRUTFLOW_NO_OPEN:-0}" != 1 ]; then
    open "$dest/frutflow.app"
    say "It's opening now. The first time, it downloads its speech models (about 3.3 GB)."
  fi
}

# Last, so a script cut off halfway by the network does nothing.
main "$@"

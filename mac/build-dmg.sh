#!/bin/bash
# Build the Mac download: dist/frut-Flow-macOS.dmg, holding a frutflow.app that
# needs nothing else on the Mac (macOS 14+, Apple silicon). It carries its own
# Python and every package in frutflow/requirements.lock; the speech models are
# downloaded by the app on first launch.
#
#   mac/build-dmg.sh 1.2.0        the version shown in Finder (default 0.0.0)
#
# Needs an Apple silicon Mac with the Command Line Tools and a network. Every
# download is checked against a pinned SHA-256.
#
# By itself this makes a TEST build: signed ad hoc, which macOS blocks on every
# other Mac ("Apple could not verify…"). mac/publish.sh makes the real one, with
#   FRUTFLOW_SIGN_ID         a "Developer ID Application" certificate in the keychain
#   FRUTFLOW_NOTARY_PROFILE  the notarytool login saved in the keychain (default frutflow)
# which signs the app, has Apple check it, and attaches Apple's approval.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
VERSION="${1:-0.0.0}"
BUNDLE_ID="${FRUTFLOW_BUNDLE_ID:-com.frutflow.app}"      # another id for a test build
SIGN_ID="${FRUTFLOW_SIGN_ID:--}"                         # "-" is ad hoc
NOTARY="${FRUTFLOW_NOTARY_PROFILE:-frutflow}"
BUILD="$ROOT/build/mac"
DIST="$ROOT/dist"
APP="$BUILD/dmg/frutflow.app"
RES="$APP/Contents/Resources"
DMG="$DIST/frut-Flow-macOS.dmg"

# A relocatable CPython (python-build-standalone). Its minor version must be the
# one requirements.lock was frozen for. Bump the three together.
PY=3.12
PY_ASSET="cpython-3.12.16+20261124-aarch64-apple-darwin-install_only_stripped.tar.gz"
PY_SHA256=9d6d9d0d85feda3f9cb4eb3e048f0fed21ed280feda087927eaa4fbc7124826f
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261124/${PY_ASSET/+/%2B}"

step() { printf '\n==> %s\n' "$1"; }
fail() { printf '\nerror: %s\n' "$1" >&2; exit 1; }
macos_at_least() { [ "$(printf '%s\n' "$1" "$(sw_vers -productVersion)" | sort -V | head -1)" = "$1" ]; }

[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "the version must look like 1.2.0, not '$VERSION'"
[ "$(uname -sm)" = "Darwin arm64" ] || fail "build this on an Apple silicon Mac"
grep -qx "# python: *$PY" "$ROOT/frutflow/requirements.lock" ||
  fail "requirements.lock isn't frozen for Python $PY"

step "Python $PY"
mkdir -p "$BUILD/cache" "$DIST"
TARBALL="$BUILD/cache/$PY_ASSET"
if [ ! -f "$TARBALL" ]; then
  curl -fsSL --proto '=https' --retry 3 -o "$TARBALL.part" "$PY_URL"
  mv "$TARBALL.part" "$TARBALL"
fi
echo "$PY_SHA256  $TARBALL" | shasum -a 256 -c - >/dev/null ||
  { rm -f "$TARBALL"; fail "the Python download doesn't match its checksum"; }
rm -rf "$BUILD/dmg" "$BUILD/tools"
mkdir -p "$APP/Contents/MacOS" "$RES/app" "$BUILD/tools"
tar -xzf "$TARBALL" -C "$RES"                # makes Resources/python
tar -xzf "$TARBALL" -C "$BUILD/tools"        # a second one, with pip, to build with
TOOL_PY="$BUILD/tools/python/bin/python3"

step "Packages"
# For macOS 14, whatever this Mac runs: mlx publishes a build per macOS version.
"$TOOL_PY" -m pip install --quiet --disable-pip-version-check --no-deps \
  --require-hashes --only-binary=:all: --platform macosx_14_0_arm64 \
  --python-version "$PY" --target "$RES/python/lib/python$PY/site-packages" \
  -r "$ROOT/frutflow/requirements.lock"
# MLX a second time, built for macOS 26: only that build uses the neural
# accelerators in the graphics cores of an M5 or later. flow.py picks it
# (_use_newest_mlx).
MLX26="$RES/mlx-macos26"
awk '/^[a-z]/ { on = /^mlx(-metal)?==/ } on' "$ROOT/frutflow/requirements.lock" > "$BUILD/mlx.lock"
"$TOOL_PY" -m pip install --quiet --disable-pip-version-check --no-deps \
  --require-hashes --only-binary=:all: --platform macosx_26_0_arm64 \
  --python-version "$PY" --target "$MLX26" -r "$BUILD/mlx.lock"
for wheel in "$MLX26"/mlx-*.dist-info/WHEEL "$MLX26"/mlx_metal-*.dist-info/WHEEL; do
  grep -q 'macosx_26_0_arm64' "$wheel" || fail "that isn't MLX for macOS 26: $wheel"
done
rm -rf "$MLX26/bin"                          # tools whose paths point at this Mac

step "App"
cp "$ROOT/frutflow/flow.py" "$ROOT/LICENSE" "$RES/app/"
mkdir "$RES/app/assets"
cp "$ROOT/frutflow/assets/frut-flow.icns" "$RES/app/assets/"
cp "$ROOT/frutflow/assets/frut-flow.icns" "$RES/"
clang -O2 -Wall -Werror -arch arm64 -mmacosx-version-min=14.0 \
  -I "$BUILD/tools/python/include/python$PY" -L "$RES/python/lib" "-lpython$PY" \
  -Wl,-rpath,@executable_path/../Resources/python/lib \
  -o "$APP/Contents/MacOS/frutflow" "$ROOT/mac/launcher.c"

# Not used by the app: Python's GUI toolkit, tests, installer and C headers, and
# the command-line tools packages bring along (their paths point at this Mac).
(
  cd "$RES/python"
  find bin -mindepth 1 ! -name "python*" -delete
  rm -rf bin/python*-config include share lib/pkgconfig lib/itcl* lib/tcl* lib/tk* \
    lib/thread* lib/libtcl* lib/libtk*
  cd "lib/python$PY"
  rm -rf config-* ensurepip idlelib lib2to3 pydoc_data test tkinter turtledemo \
    lib-dynload/_tkinter* site-packages/bin site-packages/pip site-packages/pip-*
  find site-packages -type d \( -name tests -o -name test \) -prune -exec rm -rf {} +
)
find "$APP" \( -name .DS_Store -o -name __pycache__ -o -name '*.a' \) -prune -exec rm -rf {} +

# Finder and System Settings show the localized name, "früt Flow"; the folder
# keeps a plain ASCII one.
/usr/bin/plutil -create xml1 "$APP/Contents/Info.plist"
plist() { /usr/bin/plutil -insert "$1" "-$2" "$3" "$APP/Contents/Info.plist"; }
plist CFBundleIdentifier string "$BUNDLE_ID"
plist CFBundleName string frutflow
plist CFBundleDisplayName string frutflow
plist LSHasLocalizedDisplayName bool YES
plist CFBundleExecutable string frutflow
plist CFBundleIconFile string frut-flow.icns
plist CFBundlePackageType string APPL
plist CFBundleInfoDictionaryVersion string 6.0
plist CFBundleDevelopmentRegion string en
plist CFBundleShortVersionString string "$VERSION"
plist CFBundleVersion string "$(date -u +%Y%m%d.%H%M%S)"   # flow.py: "a new build"
plist LSMinimumSystemVersion string 14.0
plist LSMultipleInstancesProhibited bool YES
plist NSHighResolutionCapable bool YES
plist NSMicrophoneUsageDescription string \
  "früt Flow records your voice while you hold the dictation key and turns it into text on this Mac."
mkdir "$RES/en.lproj"
printf '"CFBundleDisplayName" = "früt Flow";\n"CFBundleName" = "früt Flow";\n' \
  > "$RES/en.lproj/InfoPlist.strings"

# Compiled ahead, because a signed app must not write into itself. Checked by
# content never, so copying the app (new file dates) doesn't invalidate it.
"$RES/python/bin/python3" -m compileall -q -j 0 --invalidation-mode unchecked-hash \
  -s "$RES" "$RES/python/lib/python$PY" "$MLX26" >/dev/null ||
  echo "    (some package files are templates, not Python; that's fine)"

step "Sign and check"
xattr -cr "$APP"
# Apple approves an app only if every program file in it is signed, in the
# "hardened" mode that forbids what mac/entitlements.plist doesn't ask for:
#   audio-input                       the microphone
#   allow-unsigned-executable-memory  numba compiles while it runs; without this
#                                     the app is killed at the first dictation
ENTITLEMENTS="$BUILD/entitlements.plist"
cp "$ROOT/mac/entitlements.plist" "$ENTITLEMENTS"
STAMP=--timestamp
if [ "$SIGN_ID" = - ]; then
  # An ad hoc signature names no team, so the app may not load its own libraries.
  /usr/bin/plutil -insert 'com\.apple\.security\.cs\.disable-library-validation' -bool YES "$ENTITLEMENTS"
  STAMP=--timestamp=none
fi
SIGN=(codesign --force --options runtime "$STAMP" --sign "$SIGN_ID")
"$TOOL_PY" - "$RES" > "$BUILD/programs" <<'PY'
import os, sys
MAGIC = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}      # Mach-O, universal
for folder, _, names in os.walk(sys.argv[1]):
    for path in (os.path.join(folder, n) for n in names):
        if not os.path.islink(path):
            with open(path, "rb") as f:
                if f.read(4) in MAGIC:
                    sys.stdout.write(path + "\0")
PY
# Some packages' libraries still list folders of the computer they were built on
# (/Users/runner/..., /tmp/...) as places to look for other libraries. Nothing
# uses them, and an app shouldn't look for code outside itself. (Gatekeeper refuses
# such an app outright if it also has library validation turned off. Ours doesn't.)
outside_paths() {
  otool -l "$1" | grep -A2 'cmd LC_RPATH' | sed -n 's/^ *path \(\/.*\) (offset [0-9]*)$/\1/p' |
    grep -vE '^/(usr/lib|System)(/|$)' | sort -u || true
}
while IFS= read -r -d '' program; do
  outside_paths "$program" | while IFS= read -r folder; do
    install_name_tool -delete_rpath "$folder" "$program" 2>/dev/null
  done
  [ -z "$(outside_paths "$program")" ] || fail "$program still looks for libraries outside the app"
done < "$BUILD/programs"
xargs -0 -n 20 -P 4 "${SIGN[@]}" < "$BUILD/programs" 2> "$BUILD/codesign.log" ||
  { grep -v "replacing existing signature" "$BUILD/codesign.log" >&2; fail "signing failed"; }
"${SIGN[@]}" --entitlements "$ENTITLEMENTS" "$RES/python/bin/python$PY" 2>/dev/null
"${SIGN[@]}" --entitlements "$ENTITLEMENTS" "$APP"
echo "Signed $(tr -cd '\0' < "$BUILD/programs" | wc -c | tr -d ' ') program files and the app"
SMOKE="$BUILD/smoke-home"
rm -rf "$SMOKE"; mkdir "$SMOKE"
# Everything the app loads, imported by the app's own Python with nothing of this
# Mac's in reach, then the real launcher running a real command.
env -i HOME="$SMOKE" PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 NUMBA_CACHE_DIR="$SMOKE/numba" \
  "$RES/python/bin/python3" -c '
import sys, AppKit, ApplicationServices, AVFoundation, Quartz, jellyfish, rapidfuzz
import faster_whisper, mlx.core, mlx_lm, parakeet_mlx, sounddevice
home = sys.prefix
outside = [m.__file__ for m in list(sys.modules.values())
           if getattr(m, "__file__", None) and not m.__file__.startswith(home)]
assert not outside, outside
import numba                                  # killed here if hardened mode forbids it
assert numba.njit(lambda x: x + 1)(41) == 42' || fail "the built app can't load or run its packages"
# Both builds of MLX calculate, the second one on a Mac new enough for it.
if macos_at_least 26.2; then
  env -i HOME="$SMOKE" PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$MLX26" \
    "$RES/python/bin/python3" -c 'import mlx.core as mx; assert "mlx-macos26" in mx.__file__
assert mx.sum(mx.ones(3)).item() == 3' || fail "MLX for macOS 26 doesn't run"
else
  echo "    (this Mac is too old to try MLX for macOS 26)"
fi
# That was python3; the app's own executable needs the same rights.
codesign -d --entitlements - --xml "$APP" 2>/dev/null | /usr/bin/plutil -convert json -o - - |
  grep -q '"com.apple.security.cs.allow-unsigned-executable-memory":true' ||
  fail "the app isn't allowed to run its speech engine"
SAID="$(env -i HOME="$SMOKE" PATH=/usr/bin:/bin "$APP/Contents/MacOS/frutflow" --try "um hello there" 2>&1)"
echo "$SAID"
grep -q "^out: Hello there" <<<"$SAID" || fail "the built app didn't clean up a sentence"
if macos_at_least 26.2 &&
    ! sysctl -n machdep.cpu.brand_string | grep -qE '^Apple (M[1-4]|A1[0-8])( |$)'; then
  grep -q "using MLX's build for newer chips" <<<"$SAID" || fail "the app didn't take MLX for macOS 26"
fi
# The signature still holds, so running it wrote nothing into the bundle.
codesign --verify --deep --strict "$APP" || fail "running the app changed it"
if grep -rlI --exclude-dir=__pycache__ "$ROOT" "$APP"; then
  fail "the files above contain this Mac's build folder"
fi

step "Disk image"
ln -s /Applications "$BUILD/dmg/Applications"
if [ "$SIGN_ID" = - ]; then cp "$ROOT/mac/If macOS blocks it.txt" "$BUILD/dmg/"; fi
rm -f "$DMG"
hdiutil create -quiet -volname "frut Flow" -srcfolder "$BUILD/dmg" -fs APFS -format ULFO "$DMG"
hdiutil verify -quiet "$DMG"

if [ "$SIGN_ID" = - ]; then
  printf '\nThis is a TEST build: macOS blocks it on other Macs. Release with mac/publish.sh.\n'
else
  step "Apple's check (uploads the disk image; usually a few minutes)"
  codesign --force --timestamp --sign "$SIGN_ID" "$DMG"
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY" --wait \
    --output-format json > "$BUILD/notary.json" || { cat "$BUILD/notary.json"; fail "couldn't send it to Apple"; }
  if [ "$(/usr/bin/plutil -extract status raw "$BUILD/notary.json")" != Accepted ]; then
    xcrun notarytool log "$(/usr/bin/plutil -extract id raw "$BUILD/notary.json")" \
      --keychain-profile "$NOTARY" || true
    fail "Apple didn't approve it; the reasons are above"
  fi
  xcrun stapler staple -q "$DMG"
  "$ROOT/mac/check-dmg.sh" "$DMG"
fi
echo "Built $DMG ($(du -h "$DMG" | cut -f1 | tr -d ' '), version $VERSION)"

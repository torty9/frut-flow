#!/bin/bash
# Build the Mac download: dist/frut-Flow-macOS.dmg, holding a frutflow.app that
# needs nothing else on the Mac (macOS 14+, Apple silicon). It carries its own
# Python and every package in frutflow/requirements.lock; the speech models are
# downloaded by the app on first launch.
#
#   mac/build-dmg.sh 1.2.0        the version shown in Finder (default 0.0.0)
#
# Needs an Apple silicon Mac with the Command Line Tools and a network. Every
# download is checked against a pinned SHA-256. The result is signed ad hoc, so
# Gatekeeper asks once for "Open Anyway" when it was downloaded with a browser.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
VERSION="${1:-0.0.0}"
BUNDLE_ID="${FRUTFLOW_BUNDLE_ID:-com.frutflow.app}"      # another id for a test build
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

step "App"
cp "$ROOT/frutflow/flow.py" "$ROOT/LICENSE" "$RES/app/"
mkdir "$RES/app/assets"
cp "$ROOT/frutflow/assets/frut-flow.icns" "$RES/app/assets/"
cp -R "$ROOT/frutflow/assets/phosphor" "$RES/app/assets/"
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
find "$APP" \( -name .DS_Store -o -name __pycache__ \) -prune -exec rm -rf {} +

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
  -s "$RES" "$RES/python/lib/python$PY" >/dev/null ||
  echo "    (some package files are templates, not Python; that's fine)"

step "Sign and check"
xattr -cr "$APP"
codesign --force --sign - "$APP"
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
assert not outside, outside'
SAID="$(env -i HOME="$SMOKE" PATH=/usr/bin:/bin "$APP/Contents/MacOS/frutflow" --try "um hello there")"
echo "$SAID"
grep -q "^out: Hello there" <<<"$SAID" || fail "the built app didn't clean up a sentence"
# The signature still holds, so running it wrote nothing into the bundle.
codesign --verify --strict "$APP" || fail "running the app changed it"
if grep -rlI --exclude-dir=__pycache__ "$ROOT" "$APP"; then
  fail "the files above contain this Mac's build folder"
fi

step "Disk image"
ln -s /Applications "$BUILD/dmg/Applications"
cp "$ROOT/mac/If macOS blocks it.txt" "$BUILD/dmg/"
rm -f "$DMG"
hdiutil create -quiet -volname "frut Flow" -srcfolder "$BUILD/dmg" -fs APFS -format ULFO "$DMG"
hdiutil verify -quiet "$DMG"
echo "Built $DMG ($(du -h "$DMG" | cut -f1 | tr -d ' '), version $VERSION)"

#!/bin/bash
# Would this disk image open on a stranger's Mac without "Apple could not verify…"?
# Asks Gatekeeper itself, about the image and about the app inside. Exits 1 if not.
#
#   mac/check-dmg.sh dist/frut-Flow-macOS.dmg
set -euo pipefail
DMG="${1:?usage: mac/check-dmg.sh <disk image>}"
fail() { printf 'NOT approved by Apple: %s\n' "$1" >&2; exit 1; }

MNT="$(mktemp -d)"
trap 'hdiutil detach -quiet "$MNT" >/dev/null 2>&1 || true; rmdir "$MNT" 2>/dev/null || true' EXIT

xcrun stapler validate -q "$DMG" >/dev/null 2>&1 || fail "the disk image carries no notarization ticket"
spctl --assess --type open --context context:primary-signature "$DMG" 2>/dev/null ||
  fail "macOS would refuse the disk image"
hdiutil attach -quiet -nobrowse -readonly -noautoopen -mountpoint "$MNT" "$DMG"
for app in "$MNT"/*.app; do
  codesign --verify --deep --strict "$app" || fail "the signature of $(basename "$app") is broken"
  verdict="$(spctl --assess --type execute -vv "$app" 2>&1)" || fail "macOS would refuse $(basename "$app")"
  grep -qx "source=Notarized Developer ID" <<<"$verdict" || fail "$(basename "$app") isn't notarized"
done
echo "Approved by Apple: opens without the warning."

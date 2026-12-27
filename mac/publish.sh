#!/bin/bash
# Publish a release whose Mac app opens on anyone's Mac without a warning.
#
#   1. Set __version__ in windows/frutflow_win/__init__.py, commit, push, and push
#      the tag v<version>. release.yml then puts the Windows app on a draft release.
#   2. mac/publish.sh            builds, has Apple check it, tests it, fills the draft
#      mac/publish.sh --publish  the same, then makes the release public
#
# This runs on the Mac that holds the Developer ID certificate, not on GitHub: a
# signing key stored there could be used by everyone who can push to the repo.
# Once per Mac, first:
#   - create a "Developer ID Application" certificate (Xcode > Settings > Accounts)
#   - xcrun notarytool store-credentials frutflow
set -euo pipefail
cd "$(dirname "$0")/.."
DMG=dist/frut-Flow-macOS.dmg
EXE=frut-Flow-Windows.exe
fail() { printf '\nerror: %s\n' "$1" >&2; exit 1; }
case "${1:-}" in "" | --publish) ;; *) fail "unknown option $1" ;; esac

version=$(tr -d '\r' < windows/frutflow_win/__init__.py | sed -n 's/^__version__ = "\(.*\)"$/\1/p')
tag="v$version"
[ -z "$(git status --porcelain)" ] || fail "there are uncommitted changes"
remote=$(git ls-remote origin "refs/tags/$tag" "refs/tags/$tag^{}" | tail -1 | cut -f1)
[ -n "$remote" ] || fail "the tag $tag isn't on GitHub"
[ "$remote" = "$(git rev-parse HEAD)" ] || fail "this folder isn't at $tag"
[ "$(gh release view "$tag" --json isDraft --jq .isDraft 2>/dev/null)" = true ] ||
  fail "there is no draft release $tag (is release.yml still running, or is it public already?)"

ids=$(security find-identity -v -p codesigning | awk '/"Developer ID Application: / { print $2 }')
[ "$(grep -c . <<<"$ids")" = 1 ] ||
  fail "this needs exactly one Developer ID Application certificate in the keychain (found $(grep -c . <<<"$ids"))"

FRUTFLOW_SIGN_ID="$ids" mac/build-dmg.sh "$version"      # ends with mac/check-dmg.sh
build/mac/dmg/frutflow.app/Contents/Resources/python/bin/python3 -B \
  -m unittest discover -s mac/tests

gh release download "$tag" --pattern "$EXE" --dir dist --clobber
(cd dist && shasum -a 256 "$(basename "$DMG")" "$EXE" > SHA256SUMS && cat SHA256SUMS)
gh release upload "$tag" "$DMG" dist/SHA256SUMS --clobber
if [ "${1:-}" = --publish ]; then
  gh release edit "$tag" --draft=false --latest
  echo "früt Flow $version is public."
else
  echo "The draft $tag is complete. Look it over, then: gh release edit $tag --draft=false --latest"
fi

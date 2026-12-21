#!/usr/bin/env bash
# Builds FixtureApp and wraps it as app/.build/FixtureApp.app (F027): Info.plist with bundle id
# dev.hcfixture.FixtureApp and an English localization (so the F179 language reader reports "en", not nil),
# the SwiftPM resource bundle in Contents/Resources, ad-hoc signature.
set -euo pipefail
cd "$(dirname "$0")/.."

swift build --product FixtureApp
bin="$(swift build --show-bin-path)"
app=".build/FixtureApp.app"

rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp Support/FixtureApp-Info.plist "$app/Contents/Info.plist"
cp "$bin/FixtureApp" "$app/Contents/MacOS/FixtureApp"
cp -R "$bin/handcuffs_FixtureApp.bundle" "$app/Contents/Resources/"
# Strip extended attributes first: iCloud/File Provider tags on files under ~/Documents make codesign
# refuse with "resource fork, Finder information, or similar detritus not allowed".
xattr -cr "$app"
codesign -s - --force "$app"
codesign --verify --strict "$app"
echo "built app/$app"

#!/usr/bin/env bash
# Builds ElectronLikeFixture and wraps it as app/.build/ElectronLike.app (F065 manual check): Info.plist
# with bundle id dev.hcfixture.ElectronLike, an EMPTY Contents/Frameworks/Electron Framework.framework/
# directory as the detection marker (no binary in it), ad-hoc signature. A self-made test target only.
set -euo pipefail
cd "$(dirname "$0")/.."

swift build --product ElectronLikeFixture
bin="$(swift build --show-bin-path)"
app=".build/ElectronLike.app"

rm -rf "$app"
mkdir -p "$app/Contents/MacOS"
cp Support/ElectronLike-Info.plist "$app/Contents/Info.plist"
cp "$bin/ElectronLikeFixture" "$app/Contents/MacOS/ElectronLike"
xattr -cr "$app"
codesign -s - --force "$app"
codesign --verify --strict "$app"
# The marker goes in after signing: codesign rejects an empty framework bundle as a subcomponent. The app is
# self-built and never quarantined, so it still launches; only the detection reads this directory.
mkdir -p "$app/Contents/Frameworks/Electron Framework.framework"
echo "built app/$app"

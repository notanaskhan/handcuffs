#!/usr/bin/env bash
# F101 (docs/sprints/F101.md § 3.5, ADR 0032): builds the menu-bar app and assembles the dev bundle
# app/.build/handcuffs-dev.app. Info.plist from HCMenuBar-Info.plist (LSUIElement, placeholder bundle id
# dev.handcuffs.app until F158) with HCBrainExecutable = this checkout's .venv/bin/hc (dev only; the F159
# release app bundles the brain). Assembled in a temp dir under app/.build and handed to sign.sh, which signs,
# verifies and only then moves it into place (a failed build never leaves a half-signed bundle at the final path).
# F106: test-only overrides are cleared, and the signing mode and identity are checked before the (slow) release
# build, so a missing identity fails in a second (docs/sprints/F106.md § 1.2).
set -euo pipefail
cd "$(dirname "$0")/.."
unset HC_SIGN_TEST_ROOT HC_CODESIGN HC_SECURITY HC_OPENSSL HC_SIGN_ENTITLEMENTS
Support/sign.sh --preflight

swift build -c release --product HCMenuBar
swift build -c release --product hc-client
bin="$(swift build -c release --show-bin-path)"
brain="$(cd .. && pwd)/.venv/bin/hc"
[ -f "$brain" ] || { echo "make-menubar-app: $brain is missing (run ./init.sh)" >&2; exit 2; }

final=".build/handcuffs-dev.app"
staging="$(mktemp -d .build/handcuffs-dev.XXXXXX)"
trap 'rm -rf "$staging"' EXIT
app="$staging/handcuffs-dev.app"
mkdir -p "$app/Contents/MacOS"
cp Support/HCMenuBar-Info.plist "$app/Contents/Info.plist"
/usr/bin/plutil -replace HCBrainExecutable -string "$brain" "$app/Contents/Info.plist"
cp "$bin/HCMenuBar" "$app/Contents/MacOS/HCMenuBar"
# F159: the client the brain spawns lives in the bundle, signed by sign.sh with the app's identity and the stable
# identifier <prefix>.client, so its privacy grants survive rebuilds; the app names it to the brain
# (HC_CLIENT_PATH). Its SwiftPM resources go where Bundle.module looks (Contents/Resources).
cp "$bin/hc-client" "$app/Contents/MacOS/hc-client"
mkdir -p "$app/Contents/Resources"
ditto "$bin/handcuffs_HCProtocol.bundle" "$app/Contents/Resources/handcuffs_HCProtocol.bundle"
# F153: no batch B check tool (hc-* other than the client) ever ships in the bundle.
if find "$app" -name 'hc-*' ! -name hc-client | grep -q .; then
    echo "make-menubar-app: a check tool is in the bundle" >&2; exit 3
fi
# iCloud/File Provider tags under ~/Documents make codesign refuse ("detritus not allowed").
xattr -cr "$app"
Support/sign.sh "$app" "$final"
/usr/bin/plutil -lint "$final/Contents/Info.plist"
echo "built app/$final"

#!/usr/bin/env bash
# F159 (ADR 0063): builds the standalone app app/.build/handcuffs.app: the menu-bar app, the signed hc-client
# and the bundled brain (make-brain-runtime.sh). No repo, uv or system Python is needed to run it: Info.plist
# names HCBrainRuntime (relative to Contents/Resources) and no HCBrainExecutable; the app runs
# `<python> -I -B -m hc.entry session`, and the brain finds Contents/MacOS/hc-client.
# Signing (until F158): HC_RELEASE_SIGNING_MODE, default adhoc. The per-machine `handcuffs dev` identity never
# signs a release (ADR 0057 (e)). Then tools/bundle_scan.py must find nothing before the bundle is moved into place.
set -euo pipefail
cd "$(dirname "$0")/.."
unset HC_SIGN_TEST_ROOT HC_CODESIGN HC_SECURITY HC_OPENSSL HC_SIGN_ENTITLEMENTS HC_SIGNING_DRY_RUN
export HC_SIGNING_MODE="${HC_RELEASE_SIGNING_MODE:-adhoc}"
case "$HC_SIGNING_MODE" in
    "self-signed:handcuffs dev") echo "make-release-app: the dev identity never signs a release" >&2; exit 2 ;;
esac
Support/sign.sh --preflight

swift build -c release --product HCMenuBar
swift build -c release --product hc-client
bin="$(swift build -c release --show-bin-path)"
repo="$(cd .. && pwd)"

final=".build/handcuffs.app"
staging="$(mktemp -d .build/handcuffs-release.XXXXXX)"
trap 'rm -rf "$staging"' EXIT
app="$staging/handcuffs.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
plist="$app/Contents/Info.plist"
cp Support/HCMenuBar-Info.plist "$plist"
/usr/bin/plutil -remove HCBrainExecutable "$plist"
/usr/bin/plutil -replace HCBrainRuntime -string "brain/python/bin/python3.14" "$plist"
/usr/bin/plutil -replace CFBundleDisplayName -string "handcuffs" "$plist"
cp "$bin/HCMenuBar" "$app/Contents/MacOS/HCMenuBar"
cp "$bin/hc-client" "$app/Contents/MacOS/hc-client"
# SwiftPM resources (the protocol schemas hc-client validates against): Bundle.module finds them in
# Bundle.main.resourceURL, which for both executables in Contents/MacOS is this app's Contents/Resources.
ditto "$bin/handcuffs_HCProtocol.bundle" "$app/Contents/Resources/handcuffs_HCProtocol.bundle"
# Debug-map stabs name the build machine's object paths; release binaries drop them (signing comes after).
/usr/bin/strip -S "$app/Contents/MacOS/HCMenuBar" "$app/Contents/MacOS/hc-client"
Support/make-brain-runtime.sh "$app/Contents/Resources/brain"
# F153: no check tool ships; hc-client is the one helper the brain spawns.
if find "$app" -name 'hc-*' ! -name hc-client | grep -q .; then
    echo "make-release-app: a check tool is in the bundle" >&2; exit 3
fi
chmod -R go-w "$app"
xattr -cr "$app"
uv run --locked python "$repo/tools/bundle_scan.py" "$app" --forbid "$repo" --forbid "$HOME"
Support/sign.sh "$app" "$final"
/usr/bin/codesign --verify --deep --strict "$final"
/usr/bin/plutil -lint "$final/Contents/Info.plist"
echo "built app/$final ($(du -sh "$final" | cut -f1), signing: $HC_SIGNING_MODE)"

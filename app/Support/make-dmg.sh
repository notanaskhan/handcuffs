#!/usr/bin/env bash
# F160 (ADR 0063): builds the release DMG from app/.build/handcuffs.app (make-release-app.sh first):
# a read-only, compressed UDIF image (UDZO) holding exactly handcuffs.app and an /Applications link, verified with
# `hdiutil verify`, plus a .sha256 file next to it. Until F158's Developer ID mode exists nothing is notarized, so
# the name always ends '-not-notarized' (F160 step 3).
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/.."
app=".build/handcuffs.app"
[ -d "$app" ] || { echo "make-dmg: $app is missing (make app-release)" >&2; exit 2; }
/usr/bin/codesign --verify --deep --strict "$app"
version="$(/usr/bin/plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")"
case "$version" in *[!0-9.]* | "") echo "make-dmg: bad version '$version'" >&2; exit 2 ;; esac
mode="$(/usr/bin/plutil -extract HCSigningMode raw "$app/Contents/Info.plist" 2>/dev/null)" || mode="unknown"

outdir=".build/dmg"
name="handcuffs-$version-not-notarized"
dmg="$outdir/$name.dmg"
mkdir -p "$outdir"
staging="$(mktemp -d .build/dmg-staging.XXXXXX)"
trap 'rm -rf "$staging"' EXIT
ditto "$app" "$staging/handcuffs.app"
ln -s /Applications "$staging/Applications"
rm -f "$dmg" "$dmg.sha256"
hdiutil create -quiet -volname "handcuffs" -srcfolder "$staging" -fs APFS -format UDZO -ov "$dmg"
hdiutil verify -quiet "$dmg"
(cd "$outdir" && shasum -a 256 "$name.dmg" > "$name.dmg.sha256")
# Release notes for testers (L27: since macOS 15, Control-click -> Open no longer bypasses Gatekeeper).
cat > "$outdir/$name.txt" <<NOTES
handcuffs $version (signing: $mode, not notarized)

Install:
1. Open $name.dmg and drag handcuffs into Applications.
2. Open handcuffs from Applications. macOS says it can't check it for malicious software; click Done.
3. System Settings -> Privacy & Security -> scroll to Security -> "handcuffs was blocked" -> Open Anyway,
   then confirm with your password or Touch ID. (Right-click -> Open no longer bypasses this on macOS 15+.)
4. Grant Microphone, Accessibility and Input Monitoring when asked. With an ad hoc build these grants
   reset on every update; re-grant them after installing a new version.

Check the download: shasum -a 256 $name.dmg  (must match $name.dmg.sha256)
NOTES
echo "built app/$dmg ($(du -h "$dmg" | cut -f1); signing: $mode; not notarized)"
cat "$dmg.sha256"

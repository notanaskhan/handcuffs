#!/usr/bin/env bash
# F101 (docs/sprints/F101.md § 3.5, Rev 2 R7): the one signing entry point for the menu-bar app bundle. F106
# (stable self-signed identity) and F158 (Developer ID, notarization) extend this file; nothing else signs.
#
#   sign.sh <staged.app> <final.app>
#
# 1. The mode: HC_SIGNING_MODE (environment) > `mode=` in app/Support/signing.conf > built-in `adhoc`. The source
#    is printed. Modes: adhoc | self-signed:<identity name> | developer-id (refused until F158). `notarize=on`
#    is refused until F158 too. signing.conf may hold only `mode=` and `notarize=` lines and # comments.
# 2. Identity names starting with `-`, empty, or containing a newline or NUL are refused; an accepted name is
#    one argv element after --sign, never a shell string.
# 3. The mode is written into the staged bundle's Info.plist (HCSigningMode) BEFORE signing, so every artifact
#    says which mode built it.
# 4. Sign, then `codesign --verify --strict`; only then is the staged bundle moved into place. On any failure
#    the staged bundle is deleted and a previous bundle at <final.app> is left untouched.
# codesign is called only through HC_CODESIGN (default /usr/bin/codesign). HC_SIGNING_DRY_RUN=1 prints every
# step (and the exact codesign argv) and changes nothing.
# Ad-hoc re-signing changes the designated requirement, so macOS privacy grants (TCC) reset on every rebuild
# (brief § 9); F106 fixes that with a stable self-signed identity.
set -euo pipefail

staged="${1:?usage: sign.sh <staged.app> <final.app>}"
final="${2:?usage: sign.sh <staged.app> <final.app>}"
here="$(cd "$(dirname "$0")" && pwd)"
conf="${HC_SIGNING_CONF:-$here/signing.conf}"
codesign="${HC_CODESIGN:-/usr/bin/codesign}"
dry="${HC_SIGNING_DRY_RUN:-}"

fail() {
    echo "sign.sh: $1" >&2
    if [ -z "$dry" ]; then rm -rf "$staged"; fi
    exit 2
}

conf_mode=""
notarize="off"
if [ -f "$conf" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            ''|'#'*) ;;
            mode=*) conf_mode="${line#mode=}" ;;
            notarize=*) notarize="${line#notarize=}" ;;
            *) fail "signing.conf: only mode= and notarize= lines are allowed" ;;
        esac
    done < "$conf"
fi

if [ -n "${HC_SIGNING_MODE+set}" ]; then
    mode="$HC_SIGNING_MODE"; source="environment"
elif [ -n "$conf_mode" ]; then
    mode="$conf_mode"; source="signing.conf"
else
    mode="adhoc"; source="default"
fi
echo "signing: $mode (from $source)"

[ "$notarize" = "off" ] || fail "notarize=$notarize arrives with F158"
case "$mode" in
    adhoc) identity="-" ;;
    self-signed:*)
        identity="${mode#self-signed:}"
        [ -n "$identity" ] || fail "self-signed needs an identity name"
        case "$identity" in -*) fail "an identity name may not start with '-'" ;; esac
        if [ "$(printf '%s' "$identity" | wc -l | tr -d ' ')" != "0" ]; then fail "an identity name is one line"; fi
        ;;
    developer-id) fail "signing mode developer-id arrives with F158" ;;
    *) fail "unknown signing mode (adhoc, self-signed:<name>)" ;;
esac

plist="$staged/Contents/Info.plist"
if [ -n "$dry" ]; then
    echo "plist HCSigningMode=$mode"
    printf 'sign'; printf ' %q' "$codesign" --force --sign "$identity" --options runtime --timestamp=none "$staged"; echo
    printf 'verify'; printf ' %q' "$codesign" --verify --strict "$staged"; echo
    echo "move $staged -> $final"
    exit 0
fi

/usr/bin/plutil -replace HCSigningMode -string "$mode" "$plist" || fail "could not record the mode"
# iCloud/File Provider tags on files under ~/Documents (also re-added on the plist just written) make codesign
# refuse with "resource fork, Finder information, or similar detritus not allowed".
/usr/bin/xattr -cr "$staged" || fail "could not clear extended attributes"
"$codesign" --force --sign "$identity" --options runtime --timestamp=none "$staged" || fail "codesign failed"
"$codesign" --verify --strict "$staged" || fail "codesign --verify failed"
rm -rf "$final"
mv "$staged" "$final"
echo "signed $final ($mode)"

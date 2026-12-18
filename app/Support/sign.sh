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
# 4. Sign, then `codesign --verify --strict`; only then is the staged bundle swapped into place (the previous
#    bundle is moved aside first and put back if the move fails). On any failure the staged bundle is deleted,
#    but only if it is a `*.app` directly inside the build root (app/.build), and <final.app> is left untouched.
# 5. The entitlements are app/Support/HCMenuBar.entitlements: exactly com.apple.security.device.audio-input, the
#    hardened runtime's resource-access entitlement without which tccd refuses the microphone prompt (ADR 0043 § 6).
#    A missing or malformed file is refused before signing.
# codesign is /usr/bin/codesign. HC_CODESIGN is honoured only in a dry run (where it is only printed) or with
# HC_SIGN_TEST_ROOT (the tests' build root instead of app/.build); HC_SIGN_ENTITLEMENTS only with
# HC_SIGN_TEST_ROOT. HC_SIGNING_DRY_RUN=1 prints every step (and the exact codesign argv) and changes nothing.
# Ad-hoc re-signing changes the designated requirement, so macOS privacy grants (TCC) reset on every rebuild
# (brief § 9); F106 fixes that with a stable self-signed identity.
set -euo pipefail

staged="${1:?usage: sign.sh <staged.app> <final.app>}"
final="${2:?usage: sign.sh <staged.app> <final.app>}"
here="$(cd "$(dirname "$0")" && pwd)"
conf="${HC_SIGNING_CONF:-$here/signing.conf}"
dry="${HC_SIGNING_DRY_RUN:-}"
codesign="/usr/bin/codesign"
entitlements="$here/HCMenuBar.entitlements"
build_root="$here/../.build"
if [ -n "${HC_SIGN_TEST_ROOT:-}" ]; then
    build_root="$HC_SIGN_TEST_ROOT"
    codesign="${HC_CODESIGN:-$codesign}"
    entitlements="${HC_SIGN_ENTITLEMENTS:-$entitlements}"
elif [ -n "$dry" ]; then
    codesign="${HC_CODESIGN:-$codesign}"
fi

# Deletes the staged bundle only when it is a *.app whose parent lies inside the build root.
discard() {
    [ -n "$dry" ] && return 0
    case "$staged" in *.app) ;; *) return 0 ;; esac
    [ -d "$staged" ] || return 0
    local root parent
    root="$(cd "$build_root" 2>/dev/null && pwd -P)" || return 0
    parent="$(cd "$(dirname "$staged")" && pwd -P)" || return 0
    case "$parent/" in "$root"/*) rm -rf "$staged" ;; esac
}

fail() {
    echo "sign.sh: $1" >&2
    discard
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

/usr/bin/plutil -lint -s "$entitlements" >/dev/null 2>&1 || fail "the entitlements file is missing or malformed"

plist="$staged/Contents/Info.plist"
if [ -n "$dry" ]; then
    echo "plist HCSigningMode=$mode"
    printf 'sign'; printf ' %q' "$codesign" --force --sign "$identity" --options runtime \
        --entitlements "$entitlements" --timestamp=none "$staged"; echo
    printf 'verify'; printf ' %q' "$codesign" --verify --strict "$staged"; echo
    echo "move $staged -> $final"
    exit 0
fi

/usr/bin/plutil -replace HCSigningMode -string "$mode" "$plist" || fail "could not record the mode"
# iCloud/File Provider tags on files under ~/Documents (also re-added on the plist just written) make codesign
# refuse with "resource fork, Finder information, or similar detritus not allowed".
/usr/bin/xattr -cr "$staged" || fail "could not clear extended attributes"
"$codesign" --force --sign "$identity" --options runtime --entitlements "$entitlements" --timestamp=none \
    "$staged" || fail "codesign failed"
"$codesign" --verify --strict "$staged" || fail "codesign --verify failed"
aside=""
if [ -e "$final" ]; then
    aside="$final.previous.$$"
    mv "$final" "$aside" || fail "could not move the previous bundle aside"
fi
if ! mv "$staged" "$final"; then
    [ -z "$aside" ] || mv "$aside" "$final"
    fail "could not move the signed bundle into place"
fi
[ -z "$aside" ] || rm -rf "$aside"
echo "signed $final ($mode)"

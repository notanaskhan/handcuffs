#!/usr/bin/env bash
# F101 (docs/sprints/F101.md § 3.5) + F106 (docs/sprints/F106.md, ADR 0057): the one signing entry point for the
# menu-bar app bundle. F158 (Developer ID, notarization) extends this file; nothing else signs.
#
#   sign.sh <staged.app> <final.app>      sign, check, then swap into place
#   sign.sh --preflight                   check the mode and (self-signed) the identity; touch nothing
#
# 1. The mode (signing-lib.sh): HC_SIGNING_MODE > `mode=` in app/Support/signing.conf > `adhoc`; the source is
#    printed. Modes: adhoc | self-signed:<identity name> | developer-id (refused until F158). notarize=on too.
# 2. self-signed: the name is checked (letters, digits, space, . _ -) and resolved to the SHA-1 of the one
#    code-signing identity with exactly that name in the login keychain; codesign gets the hash and --keychain,
#    never the name. No -r and no --identifier: the designated requirement (DR) is codesign's default,
#    `identifier "<bundle id>" and certificate leaf = H"<sha1>"`, the same for every build (ADR 0057).
# 3. The mode is written into the staged Info.plist (HCSigningMode) BEFORE signing.
# 4. Sign, `codesign --verify --strict`, and in self-signed mode also: the DR equals the stable form, the hardened
#    runtime flag is set and the entitlements equal the committed file. Only then is the staged bundle swapped in
#    (the previous one moved aside and put back if the move fails). On any failure the staged bundle is deleted,
#    but only if it is a `*.app` inside the build root (app/.build), and <final.app> is left untouched.
# 5. Entitlements: app/Support/HCMenuBar.entitlements, exactly com.apple.security.device.audio-input (ADR 0043 § 6)
#    and the calendars / address book resource-access keys (ADR 0085: hardened-runtime access to EventKit and
#    Contacts; TCC still prompts). hc-client gets app/Support/HCClient.entitlements (the same two keys), checked
#    in self-signed mode like the app's.
# codesign is /usr/bin/codesign. HC_CODESIGN is honoured only in a dry run (printed) or with HC_SIGN_TEST_ROOT
# (the tests' build root); HC_SIGN_ENTITLEMENTS, HC_SECURITY and HC_OPENSSL only with HC_SIGN_TEST_ROOT.
# HC_SIGNING_DRY_RUN=1 prints every step and changes nothing. Ad hoc DRs are a cdhash: privacy grants (TCC) reset
# on every ad hoc rebuild (TN3127); self-signed keeps them.
set -euo pipefail
export LC_ALL=C
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"

preflight=""
if [ "${1:-}" = "--preflight" ]; then
    preflight=1
    staged=""; final=""
else
    staged="${1:?usage: sign.sh <staged.app> <final.app> | sign.sh --preflight}"
    final="${2:?usage: sign.sh <staged.app> <final.app> | sign.sh --preflight}"
fi
dry="${HC_SIGNING_DRY_RUN:-}"
codesign="/usr/bin/codesign"
entitlements="$here/HCMenuBar.entitlements"
client_entitlements="$here/HCClient.entitlements"
build_root="$here/../.build"
if [ -n "${HC_SIGN_TEST_ROOT:-}" ]; then
    build_root="$HC_SIGN_TEST_ROOT"
    codesign="${HC_CODESIGN:-$codesign}"
    entitlements="${HC_SIGN_ENTITLEMENTS:-$entitlements}"
    client_entitlements="${HC_SIGN_CLIENT_ENTITLEMENTS:-$client_entitlements}"
elif [ -n "$dry" ]; then
    codesign="${HC_CODESIGN:-$codesign}"
fi

# Deletes the staged bundle only when it is a *.app whose parent lies inside the build root.
discard() {
    [ -n "$dry" ] && return 0
    [ -n "$staged" ] || return 0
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

hc_tool_paths || fail "tool paths refused"
hc_read_mode || fail "bad signing configuration"
mode="$HC_MODE"
echo "signing: $mode (from $HC_MODE_SOURCE)"

[ "$HC_NOTARIZE" = "off" ] || fail "notarize=$HC_NOTARIZE arrives with F158"
sha=""
case "$mode" in
    adhoc)
        identity="-"
        echo "ad hoc: macOS privacy grants reset on every rebuild (ADR 0057)" >&2 ;;
    self-signed:*)
        name="${mode#self-signed:}"
        hc_check_name "$name" || fail "bad identity name"
        sha="$(hc_resolve_identity "$name")" || fail "no usable signing identity"
        identity="$sha" ;;
    developer-id) fail "signing mode developer-id arrives with F158" ;;
    *) fail "unknown signing mode (adhoc, self-signed:<name>)" ;;
esac

if [ -n "$preflight" ]; then
    [ -z "$sha" ] || echo "identity $sha ($name)"
    exit 0
fi

/usr/bin/plutil -lint -s "$entitlements" >/dev/null 2>&1 || fail "the entitlements file is missing or malformed"
plist="$staged/Contents/Info.plist"
keychain="$(hc_login_keychain)"
sign_argv=(--force --sign "$identity")
expected=""
if [ -n "$sha" ]; then
    bundle_id="$(/usr/bin/plutil -extract CFBundleIdentifier raw "$plist" 2>/dev/null)" || bundle_id=""
    hc_check_bundle_id "$bundle_id" || fail "bad bundle id in the staged Info.plist"
    expected="$(hc_expected_dr "$bundle_id" "$sha")"
    sign_argv+=(--keychain "$keychain")
fi
sign_argv+=(--options runtime --entitlements "$entitlements" --timestamp=none "$staged")

# F159 (ADR 0064): nested code (the bundled CPython, its extension modules and Contents/MacOS/hc-client) is
# signed first, inside out, with the same identity and no entitlements. hc-client gets the hardened runtime; the
# interpreter and its modules don't (library validation would refuse self-signed/ad hoc modules; ADR 0064).
nested=()
if [ -d "$staged/Contents" ]; then
    while IFS= read -r -d '' file; do
        [ "$file" = "$staged/Contents/MacOS/HCMenuBar" ] && continue
        magic="$(od -An -tx1 -N4 "$file" 2>/dev/null | tr -d ' \n')"
        case "$magic" in cffaedfe | cafebabe) nested+=("$file") ;; esac
    done < <(find "$staged/Contents" -type f \( -perm -u+x -o -name '*.so' -o -name '*.dylib' \) -print0 | sort -z -r)
fi
# hc-client is signed with a stable identifier derived from the app's bundle id (dev.handcuffs.app ->
# dev.handcuffs.client), so in self-signed mode its DR is as stable as the app's and its grants survive rebuilds.
client="$staged/Contents/MacOS/hc-client"
client_id=""
if [ ${#nested[@]} -gt 0 ]; then
    app_id="$(/usr/bin/plutil -extract CFBundleIdentifier raw "$staged/Contents/Info.plist" 2>/dev/null)" || app_id=""
    hc_check_bundle_id "$app_id" || fail "bad bundle id in the staged Info.plist"
    client_id="${app_id%.*}.client"
    if [ -f "$client" ]; then
        /usr/bin/plutil -lint -s "$client_entitlements" >/dev/null 2>&1 \
            || fail "the client entitlements file is missing or malformed"
    fi
fi
nested_argv() {  # sets nargv for one nested file
    nargv=(--force --sign "$identity")
    [ -z "$sha" ] || nargv+=(--keychain "$keychain")
    [ "$1" != "$client" ] || nargv+=(--identifier "$client_id" --options runtime --entitlements "$client_entitlements")
    nargv+=(--timestamp=none "$1")
}

if [ -n "$dry" ]; then
    if [ -n "$sha" ]; then
        echo "identity $sha ($name)"
        echo "expect designated => $expected"
    fi
    echo "plist HCSigningMode=$mode"
    for file in ${nested[@]+"${nested[@]}"}; do
        nested_argv "$file"
        printf 'nested'; printf ' %q' "$codesign" "${nargv[@]}"; echo
    done
    printf 'sign'; printf ' %q' "$codesign" "${sign_argv[@]}"; echo
    printf 'verify'; printf ' %q' "$codesign" --verify --strict "$staged"; echo
    if [ -n "$sha" ]; then
        printf 'check'; printf ' %q' "$codesign" -d -r- "$staged"; echo
        printf 'check'; printf ' %q' "$codesign" -dv "$staged"; echo
        printf 'check'; printf ' %q' "$codesign" -d --entitlements - --xml "$staged"; echo
    fi
    echo "move $staged -> $final"
    exit 0
fi

/usr/bin/plutil -replace HCSigningMode -string "$mode" "$plist" || fail "could not record the mode"
# iCloud/File Provider tags on files under ~/Documents (also re-added on the plist just written) make codesign
# refuse with "resource fork, Finder information, or similar detritus not allowed".
/usr/bin/xattr -cr "$staged" || fail "could not clear extended attributes"
for file in ${nested[@]+"${nested[@]}"}; do
    nested_argv "$file"
    "$codesign" "${nargv[@]}" >/dev/null 2>&1 || fail "codesign failed on nested code: $file"
done
"$codesign" "${sign_argv[@]}" || fail "codesign failed"
"$codesign" --verify --strict "$staged" || fail "codesign --verify failed"
if [ -n "$sha" ]; then
    dr_out="$("$codesign" -d -r- "$staged" 2>/dev/null)" || fail "could not read the designated requirement"
    actual="$(printf '%s\n' "$dr_out" | hc_read_dr)" || actual=""
    [ "$actual" = "$expected" ] || fail "designated requirement is not the stable form: '$actual'"
    flags="$("$codesign" -dv "$staged" 2>&1 | sed -n 's/.*flags=0x[0-9a-f]*(\([^)]*\)).*/\1/p' | head -n 1)"
    case ",$flags," in *,runtime,*) ;; *) fail "the signature lacks the hardened runtime" ;; esac
    want="$(/usr/bin/plutil -convert xml1 -o - "$entitlements")"
    got="$("$codesign" -d --entitlements - --xml "$staged" 2>/dev/null \
        | /usr/bin/plutil -convert xml1 -o - - 2>/dev/null)" || got=""
    [ "$got" = "$want" ] || fail "the signed entitlements are not exactly the committed file"
    if [ -f "$client" ]; then
        dr_out="$("$codesign" -d -r- "$client" 2>/dev/null)" || fail "could not read hc-client's requirement"
        actual="$(printf '%s\n' "$dr_out" | hc_read_dr)" || actual=""
        [ "$actual" = "$(hc_expected_dr "$client_id" "$sha")" ] || fail "hc-client's DR is not stable: '$actual'"
        want="$(/usr/bin/plutil -convert xml1 -o - "$client_entitlements")"
        got="$("$codesign" -d --entitlements - --xml "$client" 2>/dev/null \
            | /usr/bin/plutil -convert xml1 -o - - 2>/dev/null)" || got=""
        [ "$got" = "$want" ] || fail "hc-client's signed entitlements are not exactly the committed file"
    fi
fi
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

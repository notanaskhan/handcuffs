#!/usr/bin/env bash
# F106 `make sign-check` (docs/sprints/F106.md § 1.3, ADR 0057): reports how every built bundle in app/.build is
# signed (mode, authority, team, hardened runtime, designated requirement) and whether its macOS privacy grants
# survive a rebuild. Read-only: it never signs, moves or deletes anything.
# Exit: 0 the dev bundle (handcuffs-dev.app) matches the configured mode; 1 it is missing, lacks the hardened
# runtime or doesn't match; 2 configuration error (bad conf, mode, name; identity missing). Other bundles
# (FixtureApp, ElectronLike) are reported only.
set -euo pipefail
export LC_ALL=C
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"

hc_tool_paths || exit 2
codesign="/usr/bin/codesign"
build_root="$here/../.build"
if [ -n "${HC_SIGN_TEST_ROOT:-}" ]; then
    build_root="$HC_SIGN_TEST_ROOT"
    codesign="${HC_CODESIGN:-$codesign}"
fi

dev_dr=""; dev_runtime=""; dev_found=""
for app in "$build_root"/*.app; do
    [ -d "$app" ] || continue
    base="$(basename "$app")"
    mode="$(/usr/bin/plutil -extract HCSigningMode raw "$app/Contents/Info.plist" 2>/dev/null)" || mode=""
    info="$("$codesign" -dv "$app" 2>&1)" || info=""
    authority="$(printf '%s\n' "$info" | sed -n 's/^Authority=//p' | head -n 1)"
    team="$(printf '%s\n' "$info" | sed -n 's/^TeamIdentifier=//p' | head -n 1)"
    flags="$(printf '%s\n' "$info" | sed -n 's/.*flags=0x[0-9a-f]*(\([^)]*\)).*/\1/p' | head -n 1)"
    case ",$flags," in *,runtime,*) runtime="yes" ;; *) runtime="no" ;; esac
    dr="$("$codesign" -d -r- "$app" 2>/dev/null | hc_read_dr)" || dr=""
    bundle_id="$(/usr/bin/plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist" 2>/dev/null)" \
        || bundle_id=""
    leaf="$(printf '%s\n' "$dr" \
        | sed -n "s/^identifier \"\([A-Za-z0-9.-]*\)\" and certificate leaf = H\"\([0-9a-f]\{40\}\)\"\$/\1 \2/p")"
    case "$dr" in
        "cdhash "*) verdict="resets on rebuild: ad hoc (cdhash)" ;;
        *)
            if [ -n "$leaf" ] && [ "${leaf%% *}" = "$bundle_id" ]; then
                verdict="stable: self-signed $(printf '%s' "${leaf#* }" | tr 'a-f' 'A-F')"
            else
                verdict="unexpected: the designated requirement is neither ad hoc nor the self-signed form"
            fi ;;
    esac
    echo "$base"
    echo "  mode: ${mode:-unknown}"
    echo "  authority: ${authority:-ad hoc}"
    echo "  team: ${team:-not set}"
    echo "  runtime: $runtime"
    echo "  designated: ${dr:-none}"
    echo "  $verdict"
    if [ "$base" = "handcuffs-dev.app" ]; then
        dev_found=1; dev_dr="$dr"; dev_runtime="$runtime"; dev_verdict="$verdict"; dev_id="$bundle_id"
    fi
done

hc_read_mode || exit 2
echo "configured: $HC_MODE (from $HC_MODE_SOURCE)"
expected=""
case "$HC_MODE" in
    adhoc) ;;
    self-signed:*)
        name="${HC_MODE#self-signed:}"
        hc_check_name "$name" || exit 2
        sha="$(hc_resolve_identity "$name")" || exit 2
        echo "identity: $sha ($name)" ;;
    *) echo "sign-check: mode $HC_MODE is not checked before F158" >&2; exit 2 ;;
esac

if [ -z "$dev_found" ]; then
    echo "handcuffs-dev.app is missing: run make app-dev"
    exit 1
fi
if [ "$dev_runtime" != "yes" ]; then
    echo "handcuffs-dev.app lacks the hardened runtime"
    exit 1
fi
case "$HC_MODE" in
    adhoc)
        case "$dev_dr" in
            "cdhash "*) echo "ok: ad hoc as configured; privacy grants reset on every rebuild" ;;
            *) echo "mismatch: configured adhoc, but handcuffs-dev.app is not ad hoc signed ($dev_verdict)"
               exit 1 ;;
        esac ;;
    self-signed:*)
        expected="$(hc_expected_dr "$dev_id" "$sha")"
        if [ "$dev_dr" = "$expected" ]; then
            echo "ok: stable; privacy grants survive rebuilds signed by $sha"
        else
            case "$dev_verdict" in
                "stable: "*) echo "mismatch: identity changed since this build; grants will reset on the next build" ;;
                *) echo "mismatch: configured $HC_MODE, but handcuffs-dev.app is: $dev_verdict" ;;
            esac
            exit 1
        fi ;;
esac

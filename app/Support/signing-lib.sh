# F106 (docs/sprints/F106.md § 1.1, ADR 0057): shared signing rules, sourced by sign.sh, sign-check.sh and
# make-dev-identity.sh. Pure functions: each returns a status and prints its message on stderr. None exits,
# deletes or touches a bundle; the caller decides. bash 3.2 compatible (macOS /bin/bash).
export LC_ALL=C

# Sets HC_SECURITY_BIN and HC_OPENSSL_BIN. The real tools, unless HC_SIGN_TEST_ROOT is set: then a fake security is
# required, and HOME and TMPDIR must lie strictly under the test root's parent, so no test can reach a keychain.
hc_tool_paths() {
    HC_SECURITY_BIN=/usr/bin/security
    HC_OPENSSL_BIN=/usr/bin/openssl
    if [ -z "${HC_SIGN_TEST_ROOT:-}" ]; then
        local var
        for var in HC_SECURITY HC_OPENSSL; do
            if [ -n "$(eval "printf '%s' \"\${$var:-}\"")" ]; then
                echo "$var is honoured only under HC_SIGN_TEST_ROOT" >&2
                return 2
            fi
        done
        return 0
    fi
    echo "test root set: tool overrides active" >&2
    if [ -z "${HC_SECURITY:-}" ]; then
        echo "tests must name a fake security (HC_SECURITY)" >&2
        return 2
    fi
    local dir
    dir="$(cd "$(dirname "$HC_SECURITY")" 2>/dev/null && pwd -P)" || dir=""
    case "$HC_SECURITY|$dir/" in
        /usr/*|/bin/*|/sbin/*|/System/*|*"|/usr/"*|*"|/bin/"*|*"|/sbin/"*|*"|/System/"*)
            echo "HC_SECURITY must be a fake, not a system security" >&2
            return 2 ;;
    esac
    if [ -L "$HC_SECURITY" ] || [ -z "$dir" ]; then
        echo "HC_SECURITY must be a fake file, not a link" >&2
        return 2
    fi
    local parent
    parent="$(cd "$HC_SIGN_TEST_ROOT/.." 2>/dev/null && pwd -P)" || parent=""
    if [ -z "$parent" ] || [ "$parent" = "/" ]; then
        echo "HC_SIGN_TEST_ROOT must be an existing directory below another" >&2
        return 2
    fi
    local name value resolved
    for name in HOME TMPDIR; do
        value="$(eval "printf '%s' \"\${$name:-}\"")"
        resolved="$(cd "$value" 2>/dev/null && pwd -P)" || resolved=""
        case "$resolved/" in
            "$parent"/?*) ;;
            *) echo "under a test root, $name must lie inside the test area ($parent)" >&2; return 2 ;;
        esac
    done
    HC_SECURITY_BIN="$HC_SECURITY"
    HC_OPENSSL_BIN="${HC_OPENSSL:-/usr/bin/openssl}"
}

# Sets HC_MODE, HC_MODE_SOURCE, HC_NOTARIZE. HC_SIGNING_MODE (environment) > mode= in the conf
# (HC_SIGNING_CONF, default app/Support/signing.conf) > adhoc. The conf may hold only mode=, notarize= and comments.
hc_read_mode() {
    local conf="${HC_SIGNING_CONF:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/signing.conf}"
    local conf_mode="" line
    HC_NOTARIZE="off"
    if [ -f "$conf" ]; then
        while IFS= read -r line || [ -n "$line" ]; do
            case "$line" in
                ''|'#'*) ;;
                mode=*) conf_mode="${line#mode=}" ;;
                notarize=*) HC_NOTARIZE="${line#notarize=}" ;;
                *) echo "signing.conf: only mode= and notarize= lines are allowed" >&2; return 2 ;;
            esac
        done < "$conf"
    fi
    if [ -n "${HC_SIGNING_MODE+set}" ]; then
        HC_MODE="$HC_SIGNING_MODE"; HC_MODE_SOURCE="environment"
    elif [ -n "$conf_mode" ]; then
        HC_MODE="$conf_mode"; HC_MODE_SOURCE="signing.conf"
    else
        HC_MODE="adhoc"; HC_MODE_SOURCE="default"
    fi
}

hc_check_name() {
    local name="$1" re='^[A-Za-z0-9]([A-Za-z0-9 ._-]{0,62}[A-Za-z0-9._-])?$'
    case "$name" in
        '') echo "self-signed needs an identity name" >&2; return 2 ;;
        -*) echo "an identity name may not start with '-'" >&2; return 2 ;;
        *"
"*) echo "an identity name is one line" >&2; return 2 ;;
    esac
    if ! [[ $name =~ $re ]]; then
        echo "identity name may contain only letters, digits, space, '.', '_' and '-' (not at the end: space)" >&2
        return 2
    fi
}

hc_check_bundle_id() {
    local re='^[A-Za-z0-9][A-Za-z0-9.-]*$'
    if ! [[ $1 =~ $re ]]; then
        echo "the bundle id must be letters, digits, '.' and '-'" >&2
        return 2
    fi
}

hc_login_keychain() {
    printf '%s\n' "$HOME/Library/Keychains/login.keychain-db"
}

# Prints the distinct SHA-1s of code-signing identities whose name is exactly $1, from the "Matching identities"
# section of `security find-identity -p codesigning <login keychain>` (read-only; untrusted self-signed included).
hc_list_identity() {
    local name="$1" out line in_matching=0 hashes="" hash nm suffix
    local re='^ *[0-9]+\) ([0-9A-F]{40}) "([^"]*)"( \((.*)\))?$'
    out="$("$HC_SECURITY_BIN" find-identity -p codesigning "$(hc_login_keychain)")" || {
        echo "the identity lookup (security find-identity) failed" >&2
        return 2
    }
    while IFS= read -r line; do
        case "$line" in
            *"Matching identities"*) in_matching=1; continue ;;
            *"Valid identities only"*) in_matching=0; continue ;;
        esac
        [ "$in_matching" = 1 ] || continue
        [[ $line =~ $re ]] || continue
        hash="${BASH_REMATCH[1]}"; nm="${BASH_REMATCH[2]}"; suffix="${BASH_REMATCH[4]}"
        [ "$nm" = "$name" ] || continue
        case "$suffix" in
            ''|CSSMERR_TP_NOT_TRUSTED) ;;
            CSSMERR_TP_CERT_EXPIRED)
                echo "the certificate '$name' has expired: delete it in Keychain Access and have a human run" \
                    "'make sign-identity' (all grants reset once)" >&2
                return 2 ;;
            *) echo "the certificate '$name' is not usable ($suffix)" >&2; return 2 ;;
        esac
        case " $hashes " in *" $hash "*) ;; *) hashes="$hashes $hash" ;; esac
    done <<EOF
$out
EOF
    for hash in $hashes; do printf '%s\n' "$hash"; done
}

# Prints the one SHA-1 for name $1, or explains why there isn't exactly one.
hc_resolve_identity() {
    local name="$1" hashes count
    hashes="$(hc_list_identity "$name")" || return 2
    count="$(printf '%s' "$hashes" | grep -c . || true)"
    if [ "$count" = 1 ]; then
        printf '%s\n' "$hashes"
        return 0
    fi
    if [ "$count" = 0 ]; then
        echo "no code-signing identity named '$name' in the login keychain: a human runs 'make sign-identity'" \
            "once at the Mac (or build with HC_SIGNING_MODE=adhoc)" >&2
    else
        echo "$count identities named '$name'; keep one (Keychain Access → login → My Certificates)" >&2
    fi
    return 2
}

# The DR codesign gives a self-signed leaf by default (probe, docs/sprints/F106.md § 0). Only ever used to CHECK a
# signature; never passed to codesign (TN3127: don't hand-write DRs).
hc_expected_dr() {
    printf 'identifier "%s" and certificate leaf = H"%s"\n' "$1" "$(printf '%s' "$2" | tr 'A-F' 'a-f')"
}

# Reads `codesign -d -r-` stdout; prints the DR after "designated => " (also "# designated => ", the implicit ad hoc
# form) with every H"<hex>" in lower case. Returns 1 if there is no designated line.
hc_read_dr() {
    local line
    while IFS= read -r line; do
        case "$line" in
            "designated => "*) line="${line#designated => }" ;;
            "# designated => "*) line="${line#\# designated => }" ;;
            *) continue ;;
        esac
        printf '%s\n' "$line" | awk '{
            out = ""; s = $0
            while (match(s, /H"[0-9A-Fa-f]+"/)) {
                out = out substr(s, 1, RSTART - 1) "H" tolower(substr(s, RSTART + 1, RLENGTH - 1))
                s = substr(s, RSTART + RLENGTH)
            }
            print out s
        }'
        return 0
    done
    return 1
}

#!/usr/bin/env bash
# F106 `make sign-identity` (docs/sprints/F106.md § 1.4, ADR 0057): creates the stable self-signed code-signing
# identity named in app/Support/signing.conf (mode=self-signed:<name>) in the login keychain. ONLY A HUMAN RUNS
# THIS, ONCE, in Terminal at the Mac: it needs a terminal and the name typed back. A second run changes nothing.
# The key is RSA 3072, encrypted on disk, imported non-extractable (-x) with only /usr/bin/codesign allowed to use
# it (-T); no -A, no trust-settings change. The temp directory (in $TMPDIR, 0700) is removed on every exit. Never
# prints key or certificate material.
set -euo pipefail
export LC_ALL=C
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd -P)"
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"

die() {
    echo "make-dev-identity: $1" >&2
    exit 2
}

hc_tool_paths || die "tool paths refused; nothing was changed"
hc_read_mode || die "bad signing configuration; nothing was changed"
case "$HC_MODE" in
    self-signed:*) name="${HC_MODE#self-signed:}" ;;
    *) die "the configured signing mode is '$HC_MODE' (from $HC_MODE_SOURCE); this needs mode=self-signed:<name>" ;;
esac
hc_check_name "$name" || die "bad identity name; nothing was changed"
keychain="$(hc_login_keychain)"

existing="$(hc_list_identity "$name")" || die "nothing was changed"
count="$(printf '%s' "$existing" | grep -c . || true)"
if [ "$count" = 1 ]; then
    echo "already present: $existing; nothing to do."
    echo "If you did not create this certificate, delete it in Keychain Access → login → My Certificates and run"
    echo "this again (all privacy grants reset once)."
    exit 0
fi
[ "$count" = 0 ] || { hc_resolve_identity "$name" >/dev/null || true; die "nothing was changed"; }

cat <<EOF
This creates the code-signing identity '$name' in your login keychain:
  $keychain
so that 'make app-dev' signs every build the same way and macOS keeps the Accessibility, Microphone and
Input Monitoring grants across rebuilds (ADR 0057). The private key stays in the keychain; nothing is written
to the repo.

Password prompts you may see:
  1. Now: if your login keychain is locked, macOS asks for its password. Type your Mac login password.
  2. On the first 'make app-dev': "codesign wants to sign using key '$name' in your keychain".
     Type your Mac login password and click Always Allow, so later builds don't ask again.
  Nothing asks you to trust the certificate, and nothing should.
Afterwards: 'make app-dev', 'make sign-check', then re-grant the permissions to handcuffs-dev once.
EOF

if [ -z "${HC_SIGN_TEST_ROOT:-}" ] && [ ! -t 0 ]; then
    die "run this yourself in Terminal at the Mac (stdin is not a terminal); nothing was changed"
fi
printf "Type the identity name (%s) to create it: " "$name"
IFS= read -r answer || answer=""
[ "$answer" = "$name" ] || die "the name did not match; nothing was changed"

umask 077
work="$(mktemp -d "${TMPDIR:-/tmp}/hc-identity.XXXXXX")" || die "could not create a temp directory"
cleanup() { rm -rf "$work"; }
trap cleanup EXIT
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM
trap 'cleanup; exit 129' HUP
real="$(cd "$work" && pwd -P)"
home_real="$(cd "$HOME" 2>/dev/null && pwd -P)" || home_real="$HOME"
case "$real/" in
    "$home_real/Documents/"*|"$home_real/Desktop/"*|"$repo/"*)
        die "TMPDIR is in a synced or repo folder ($real); nothing was changed" ;;
esac
if [ -n "${HC_SIGN_TEST_ROOT:-}" ]; then
    area="$(cd "$HC_SIGN_TEST_ROOT/.." && pwd -P)"
    case "$real/" in "$area"/?*) ;; *) die "TMPDIR is outside the test area; nothing was changed" ;; esac
else
    case "$real/" in
        /private/var/folders/*|/private/tmp/*) ;;
        *) die "TMPDIR must be the system temp folder (/private/var/folders or /private/tmp); nothing was changed" ;;
    esac
fi

cat > "$work/cert.cnf" <<EOF
[req]
distinguished_name = dn
prompt = no
x509_extensions = ext
[dn]
CN = $name
[ext]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,codeSigning
subjectKeyIdentifier = hash
EOF
pass="$(head -c 32 /dev/urandom | /usr/bin/base64)"
HC_ID_PASS="$pass" "$HC_OPENSSL_BIN" req -x509 -newkey rsa:3072 -sha256 -days 3650 -config "$work/cert.cnf" \
    -keyout "$work/key.pem" -out "$work/cert.pem" -passout env:HC_ID_PASS 2>"$work/openssl.err" \
    || { cat "$work/openssl.err" >&2; die "openssl could not create the certificate; nothing was changed"; }
HC_ID_PASS="$pass" "$HC_OPENSSL_BIN" pkcs12 -export -inkey "$work/key.pem" -in "$work/cert.pem" -name "$name" \
    -out "$work/id.p12" -passin env:HC_ID_PASS -passout env:HC_ID_PASS 2>"$work/openssl.err" \
    || { cat "$work/openssl.err" >&2; die "openssl could not package the identity; nothing was changed"; }
"$HC_SECURITY_BIN" import "$work/id.p12" -k "$keychain" -f pkcs12 -x -T /usr/bin/codesign -P "$pass" >/dev/null \
    || die "security import failed; check Keychain Access for a partial '$name' and delete it"

sha="$(hc_resolve_identity "$name")" || die "imported, but the identity is not usable; see the message above"
echo
echo "created: $sha ($name)"
echo "make app-dev will sign with designated requirement:"
echo "  $(hc_expected_dr "$(/usr/bin/plutil -extract CFBundleIdentifier raw "$here/HCMenuBar-Info.plist")" "$sha")"

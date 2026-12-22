#!/usr/bin/env bash
# F159 (ADR 0063): assembles the bundled brain into <out> (X.app/Contents/Resources/brain):
#   <out>/python    python-build-standalone CPython (brain-runtime.conf), checksum-verified, pruned
#   site-packages   the locked runtime dependencies (uv.lock, no dev group, hashes required, wheels only) + hc
# Everything is precompiled (unchecked-hash .pyc, so the signed bundle is never written to; the app runs -B).
# Downloads only the pinned archive (cached in app/.build/runtime-cache) and the locked wheels. Nothing downloaded
# is executed except the verified interpreter itself (to precompile). Not signed here: sign.sh does that.
set -euo pipefail
export LC_ALL=C
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
out="${1:?usage: make-brain-runtime.sh <out dir>}"
conf="$here/brain-runtime.conf"
value() { sed -n "s/^$1=//p" "$conf" | head -n 1; }
version="$(value version)"; file="$(value file)"; url="$(value url)"; sha="$(value sha256)"
minor="${version%.*}"
[ -n "$version" ] && [ -n "$file" ] && [ -n "$sha" ] || { echo "make-brain-runtime: bad $conf" >&2; exit 2; }
case "$url" in https://github.com/astral-sh/python-build-standalone/releases/download/*) ;;
    *) echo "make-brain-runtime: url is not a python-build-standalone release" >&2; exit 2 ;; esac

cache="$repo/app/.build/runtime-cache"
mkdir -p "$cache"
archive="$cache/$file"
if [ ! -f "$archive" ]; then
    curl --proto '=https' --tlsv1.2 -fsSL -o "$archive.part" "$url"
    mv "$archive.part" "$archive"
fi
got="$(shasum -a 256 "$archive" | cut -d' ' -f1)"
if [ "$got" != "$sha" ]; then
    rm -f "$archive"
    echo "make-brain-runtime: checksum mismatch for $file (got $got); deleted" >&2
    exit 3
fi
echo "runtime $file sha256 ok"

[ ! -e "$out" ] || { echo "make-brain-runtime: $out already exists" >&2; exit 2; }
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"  # absolute, so compileall's -s strips it from every .pyc path
tar -xzf "$archive" -C "$out"
py="$out/python"
[ -f "$py/bin/python$minor" ] || { echo "make-brain-runtime: no python$minor in the archive" >&2; exit 3; }
lib="$py/lib/python$minor"
site="$lib/site-packages"

# Prune: one interpreter binary, no headers, Tcl/Tk, IDLE, tests, pip or build config.
find "$py/bin" -mindepth 1 ! -name "python$minor" -exec rm -rf {} +
rm -rf "$py/include" "$py/share" "$py/lib/pkgconfig" "$py/lib"/libpython* "$py/lib"/tcl* "$py/lib"/tk* \
    "$py/lib"/itcl* "$py/lib"/thread* "$py/lib"/libtcl* "$py/lib"/libtk*
rm -rf "$lib/idlelib" "$lib/tkinter" "$lib/turtledemo" "$lib/ensurepip" "$lib/turtle.py" "$lib"/config-* \
    "$lib/lib-dynload"/_tkinter* "$site"/pip "$site"/pip-*

# Locked runtime dependencies only, by hash, as wheels (no build step runs).
reqs="$(mktemp "${TMPDIR:-/tmp}/hc-brain-reqs.XXXXXX")"
trap 'rm -f "$reqs"' EXIT
(cd "$repo" && uv export --locked --no-dev --no-emit-project --format requirements-txt -q -o "$reqs")
uv pip install --no-config --python "$py/bin/python$minor" --target "$site" --require-hashes --no-deps \
    --only-binary :all: -q -r "$reqs"
rm -rf "$site/bin"
# The brain itself: the package source, as committed (no tests, no caches).
cp -R "$repo/brain/hc" "$site/hc"
find "$site/hc" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$site/hc" -name '.DS_Store' -delete

# No tests anywhere (stdlib or dependencies), no stale caches.
find "$lib" -type d \( -name test -o -name tests -o -name idle_test -o -name __pycache__ \) -prune \
    -exec rm -rf {} +
find "$lib" -type f \( -name 'test_*.py' -o -name conftest.py \) -delete

# Precompile with paths relative to the bundle (no build-machine path in a .pyc).
"$py/bin/python$minor" -I -B -m compileall -q -j 0 --invalidation-mode unchecked-hash -s "$out" -p "/brain" "$lib"
chmod -R go-w "$out"
echo "brain runtime: $(du -sh "$out" | cut -f1) in $out"

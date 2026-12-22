#!/bin/sh
# Builds the design mockups (Apple frameworks only, not a shipping target) and writes PNGs to docs/design/.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
tmp="${TMPDIR:-/tmp}/hc-design-mockups"
mkdir -p "$tmp"
swiftc -swift-version 5 -O -o "$tmp/render" "$here"/*.swift
"$tmp/render" "$here/.."

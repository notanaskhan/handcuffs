#!/usr/bin/env bash
# Sets up the dev environment from pinned versions and runs the full check.
# Needs: uv, Python 3.14, Swift 6.1+ (Xcode or Command Line Tools). Never downloads scripts.
set -euo pipefail
cd "$(dirname "$0")"

need() { command -v "$1" >/dev/null || { echo "missing: $1 ($2)"; exit 1; }; }
need uv "brew install uv"
need swift "xcode-select --install"
uv python find 3.14 >/dev/null || { echo "missing: Python 3.14 (brew install python@3.14)"; exit 1; }

uv sync --locked
make lint
make test
echo "init.sh: all green"

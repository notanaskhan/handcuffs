#!/usr/bin/env bash
# Teaser reset (docs/teaser.md): puts FixtureApp back into its launch state between takes.
# Touches FixtureApp only: stops our own fixture process by its exact bundle path, then relaunches the same
# bundle with no flags (counter 0, Title empty, Notes seeded, Size Medium, 1000 rows). No Apple Events, no
# input posted, no other app touched. FixtureApp keeps no state on disk, so a relaunch is a clean start.
set -euo pipefail
cd "$(dirname "$0")/.."

app="$PWD/app/.build/FixtureApp.app"
bin="$app/Contents/MacOS/FixtureApp"
[[ -x "$bin" ]] || { echo "teaser_reset: no FixtureApp bundle; run 'make fixture' first" >&2; exit 2; }

# Our fixture only: match the full executable path, never a name.
pids="$(pgrep -f "^$bin" || true)"
if [[ -n "$pids" ]]; then
    kill $pids
    for _ in $(seq 1 50); do
        pgrep -f "^$bin" >/dev/null || break
        sleep 0.1
    done
    if pgrep -f "^$bin" >/dev/null; then
        echo "teaser_reset: FixtureApp did not quit" >&2
        exit 1
    fi
fi

# -n: a fresh instance; -F: don't restore saved windows.
open -n -F "$app"
for _ in $(seq 1 50); do
    pgrep -f "^$bin" >/dev/null && break
    sleep 0.1
done
pgrep -f "^$bin" >/dev/null || { echo "teaser_reset: FixtureApp did not start" >&2; exit 1; }
sleep 1  # let the window and its web form finish loading before the next take
echo "teaser_reset: FixtureApp is fresh (pid $(pgrep -f "^$bin" | head -1))"

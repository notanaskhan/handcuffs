#!/bin/bash
# Live map smoke (docs/engine/plan.md § 7): serve tests/fixtures/engine on 127.0.0.1, open it in a SEPARATE
# Chrome (its own --user-data-dir under the scratch dir, never the user's profile), run hc-map-check against
# that Chrome's pid, then quit it and stop the server. Moves the real pointer over that window only.
#   tools/engine_smoke.sh [scratch-dir]
#   PAGE=results.html tools/engine_smoke.sh   # reflexes: the brain's Lists and Resolver on the real map
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRATCH="${1:-/private/tmp/claude-501/hc-engine-smoke}"
PORT="${PORT:-8765}"
PAGE="${PAGE:-index.html}"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
mkdir -p "$SCRATCH"
PROFILE="$(mktemp -d "$SCRATCH/chrome.XXXXXX")"
python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$ROOT/tests/fixtures/engine" >/dev/null 2>&1 &
SERVER=$!
# FLAG=enhanced (default): the probe sets AXEnhancedUserInterface on Chrome, as the app's lease does;
# FLAG=force: Chrome starts with --force-renderer-accessibility (the full tree, slower to read)
FLAG="${FLAG:-enhanced}"
EXTRA=""
[ "$FLAG" = "force" ] && EXTRA="--force-renderer-accessibility"
"$CHROME" --user-data-dir="$PROFILE" --no-first-run --no-default-browser-check --disable-sync $EXTRA \
  --window-position=80,80 --window-size=1100,900 "http://127.0.0.1:$PORT/$PAGE" >/dev/null 2>&1 &
BROWSER=$!
cleanup() { kill "$BROWSER" 2>/dev/null; kill "$SERVER" 2>/dev/null; sleep 1; rm -rf "$PROFILE"; }
trap cleanup EXIT
sleep 4
osascript -e "tell application \"System Events\" to set frontmost of (first process whose unix id is $BROWSER) to true" \
  >/dev/null 2>&1
sleep 1
if [ "$PAGE" = "results.html" ]; then
  (cd "$ROOT" && uv run --locked python tools/engine_reflex_smoke.py "$ROOT/app/.build/debug/hc-map-check" \
    "$BROWSER" "$FLAG" "select the first option" "the cheapest" "select the second option" "the earliest" \
    "the third one" "the cheapest" "select the first option" "click Continue")
  exit $?
fi
PROBE_FLAG=""
[ "$FLAG" = "enhanced" ] && PROBE_FLAG="--enhanced"
"$ROOT/app/.build/debug/hc-map-check" "$BROWSER" --boxes $PROBE_FLAG \
  "click:any:Does nothing" "click:page:Book now" \
  "click:control:I agree to the terms" \
  "click:menu:Open details" \
  "click:any:Close details" \
  "type:text:Search:Dubai Marina" \
  "click:page:AXButton|Search" \
  "click:page:Book now" \
  "click:page:Select" \
  "click:any:Accept cookies" \
  "click:page:Continue"

#!/bin/bash
# Live map smoke (docs/engine/plan.md § 7): serve tests/fixtures/engine on 127.0.0.1, open it in a SEPARATE
# Chrome (its own --user-data-dir under the scratch dir, never the user's profile), run hc-map-check against
# that Chrome's pid, then quit it and stop the server. Moves the real pointer over that window only.
#   tools/engine_smoke.sh [scratch-dir]
#   PAGE=results.html tools/engine_smoke.sh   # reflexes: the brain's Lists and Resolver on the real map
#   PAGE=forms.html tools/engine_smoke.sh     # forms: suggestions, dropdowns, checkboxes, dates, a password
#   PAGE='profile.html?shape=b' tools/engine_smoke.sh  # one "fill ..." request; shapes a-d
#   PAGE=controls.html tools/engine_smoke.sh  # R3: hover menu, sliders, frames, drags, vision (canvas, icons)
#   PAGE=editing.html tools/engine_smoke.sh   # v1.32: a click into a text area, appends at the end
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
# Chrome starts with --force-renderer-accessibility (the fuller tree the app's AXEnhancedUserInterface lease
# gives; the probe itself never writes accessibility flags: FlagGuardrailTests)
FLAG="force"
EXTRA="--force-renderer-accessibility"
"$CHROME" --user-data-dir="$PROFILE" --no-first-run --no-default-browser-check --disable-sync $EXTRA \
  --window-position=80,80 --window-size=1100,900 "http://127.0.0.1:$PORT/$PAGE" >/dev/null 2>&1 &
BROWSER=$!
cleanup() { kill "$BROWSER" 2>/dev/null; kill "$SERVER" 2>/dev/null; sleep 1; rm -rf "$PROFILE"; }
trap cleanup EXIT
sleep 4
osascript -e "tell application \"System Events\" to set frontmost of (first process whose unix id is $BROWSER) to true" \
  >/dev/null 2>&1
sleep 1
if [ "$PAGE" = "forms.html" ]; then
  (cd "$ROOT" && uv run --locked python tools/engine_forms_smoke.py "$ROOT/app/.build/debug/hc-map-check" \
    "$BROWSER" "type Dubai in From" "type Lon in To" "choose Business from the cabin menu" \
    "choose Window from the seat menu" "tick I agree" "tick return trip" "turn flexible dates on" \
    "turn flexible dates on" "set depart to 3 January" "set check-in to 5 January" \
    "set the return date to 7 February" "set check-out to 3 March" "type hunter2 in Password")
  exit $?
fi
if [ "$PAGE" = "editing.html" ]; then
  (cd "$ROOT" && uv run --locked python tools/engine_edit_smoke.py "$ROOT/app/.build/debug/hc-map-check" "$BROWSER")
  exit $?
fi
if [ "$PAGE" = "controls.html" ]; then
  (cd "$ROOT" && uv run --locked python tools/engine_controls_smoke.py "$ROOT/app/.build/debug/hc-map-check" \
    "$BROWSER" "hover over Products" "open the Products menu and click Pricing" "set the volume to 30%" \
    "set price max to 200" "click Frame button" "click Other frame button" "drag Alpha task onto Delta task" \
    "drag report.txt to the Bin" "click the Launch button" "click the star icon" "click the settings icon")
  exit $?
fi
case "$PAGE" in profile.html*)  # PAGE='profile.html?shape=a' (a-d: the date-of-birth and gender shapes)
  (cd "$ROOT" && uv run --locked python tools/engine_forms_smoke.py "$ROOT/app/.build/debug/hc-map-check" \
    "$BROWSER" "fill first name Anas, last name Khan, gender male, date of birth 3 January 1990")
  exit $?;;
esac
if [ "$PAGE" = "results.html" ]; then
  (cd "$ROOT" && uv run --locked python tools/engine_reflex_smoke.py "$ROOT/app/.build/debug/hc-map-check" \
    "$BROWSER" "$FLAG" "select the first option" "the cheapest" "select the second option" "the earliest" \
    "the third one" "the cheapest" "select the first option" "click Continue")
  exit $?
fi
"$ROOT/app/.build/debug/hc-map-check" "$BROWSER" --boxes \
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

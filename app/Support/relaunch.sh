#!/bin/bash
# Quit the running menu-bar app and open the freshly built one through Finder, so macOS treats the app (not the
# terminal that ran this) as responsible for it and its privacy grants apply (human 2026-12-23). Dev only.
set -euo pipefail
APP="${1:-$(cd "$(dirname "$0")/../.build" && pwd)/handcuffs-dev.app}"
[ -d "$APP" ] || { echo "relaunch: no app at $APP (run make app-dev first)" >&2; exit 1; }

if pgrep -x HCMenuBar >/dev/null; then
  pkill -x HCMenuBar || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do pgrep -x HCMenuBar >/dev/null || break; sleep 0.5; done
  pgrep -x HCMenuBar >/dev/null && { pkill -9 -x HCMenuBar || true; sleep 0.5; }
fi

# Finder opens it exactly like a double-click. The first run asks once to let this terminal control Finder.
if osascript -e "tell application \"Finder\" to open (POSIX file \"$APP\" as alias)" >/dev/null 2>&1; then
  echo "relaunch: opened $APP through Finder"
else
  open -R "$APP"
  echo "relaunch: couldn't ask Finder; double-click handcuffs-dev.app in the Finder window" >&2
fi

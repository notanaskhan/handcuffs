"""Act on partial speech (docs/general-agent.md § 6, ADR 0086): which early replies may run before the user
has finished speaking.

"While I'm speaking, only open apps, tabs and pages. No typing, sending or changing anything until the request
is complete." The early opening's reply (hc.cu.prewarm) may be executed early only when its batch (a trailing
`task_done` aside, which is not an action) consists solely of these custom tools:
- `launch` {app}: open or switch to an app;
- `open_url` {url, app?}: a site's front page in the browser (security pass M2: no path beyond `/`, no query
  and no fragment, so never a search or a page the model built before the request is complete);
- `space_left` / `space_right`: switch Spaces;
- `window` {action: full_screen | exit_full_screen}: the app's window full screen (not minimise or tile).

Never a toolset member (no clicks, keys, typing, scrolls), never `spotlight`, `paste`, `media`, `files` or
`ask_user`, and at most MAX_STEPS steps. This is only a pre-filter: every step still goes through the gate,
and only a plain allow is posted early (hc.cu.early_act); anything else stops the early run.
"""

from typing import Any, Final
from urllib.parse import urlsplit

from hc.cu import finish

OPENERS: Final = frozenset({"launch", "open_url", "space_left", "space_right", "window"})
WINDOW_ACTIONS: Final = frozenset({"full_screen", "exit_full_screen"})
MAX_STEPS: Final = 3


def opening_batch(calls: tuple[dict[str, Any], ...]) -> tuple[dict[str, Any], ...] | None:
    """The calls to run early, or None when anything in the reply isn't a side-effect-free opening step."""
    if not all(isinstance(call, dict) for call in calls):
        return None
    batch, _ = finish.split(tuple(calls))
    if not batch or len(batch) > MAX_STEPS:
        return None
    return batch if all(_opener(call) for call in batch) else None


def _opener(call: Any) -> bool:
    if not isinstance(call, dict) or call.get("type") != "tool_use" or call.get("toolset_name") is not None:
        return False
    name = call.get("name")
    if name not in OPENERS:
        return False
    data = call.get("input")
    if name == "window":
        return isinstance(data, dict) and data.get("action") in WINDOW_ACTIONS
    if name == "open_url":
        return isinstance(data, dict) and _front_page(data.get("url"))
    return True


def _front_page(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        bool(parts.hostname)
        and parts.path in ("", "/")
        and not parts.query
        and not parts.fragment
        and ("?" not in url and "#" not in url)
    )

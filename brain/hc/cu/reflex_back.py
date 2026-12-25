"""Release 2 item 3 (engine plan § 5 "corrections and follow-ups", § 10.4 `back`): "back", and a correction
("no, the second one", "instead, the cheapest") after a reflex press.

- `back`: one gated `key cmd+left` in a browser in front (Chromium and Firefox go back on it; where nothing
  changes the step reads as `noEffect` and the planner takes over). Never with a text field focused on the
  map (there it would move the caret).
- A correction after a press that opened another page in the same tab (`address` / `title` seen, under
  FRESH_S ago, same app): back first, then wait until the map shows the page that press was made on (its
  title) before choosing again; another page never gets the corrected press. A press that changed nothing
  but a control, a menu or a new window: the correction runs on the current map.
`Last` holds closed values only (bundle id, the page's title and site, the effect name), never page text
beyond the title the map already carries.
"""

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Final

from hc.core.browsers import is_browser
from hc.cu.actions import parse
from hc.cu.calls import Runner, capture
from hc.cu.errors import CuParseError
from hc.engine.lists import FIELDS
from hc.wire.map import MapResultBody

FRESH_S: Final = 60.0  # the follow-up carry window (hc.session.follow_ups.CARRY_WINDOW_NS)
NAVIGATED: Final = frozenset({"address", "title"})
BACK_KEY: Final = "cmd+Left"
LOOKS: Final = 6
LOOK_GAP_S: Final = 0.15


@dataclass(frozen=True, slots=True)
class Last:
    bundle: str
    title: str | None
    site: str | None
    effect: str | None
    at: float


_last: dict[str, Last] = {}


def pressed(agent: str, snap: MapResultBody, effect: str | None) -> None:
    """A reflex press was confirmed on `snap`'s page with `effect`."""
    bundle = snap.app.bundle_id if snap.app is not None else ""
    _last[agent] = Last(bundle, snap.title, snap.site, effect, time.monotonic())


def navigated(agent: str, snap: MapResultBody | None) -> Last | None:
    """The last press, when it opened another page in this same app within FRESH_S."""
    last = _last.get(agent)
    if last is None or time.monotonic() - last.at > FRESH_S or last.effect not in NAVIGATED:
        return None
    if snap is not None and snap.app is not None and snap.app.bundle_id != last.bundle:
        return None
    return last


def forget(agent: str) -> None:
    _last.pop(agent, None)


def typing_focus(snap: MapResultBody | None) -> bool:
    return snap is not None and any(e.focused and e.role in FIELDS for e in snap.elements)


async def back(runner: Runner) -> bool:
    """One gated browser back; True when it was posted and the screen changed."""
    shot, _ = await capture(runner.client, runner.state)
    if shot is None or shot.result.body.shot_id is None:
        return False
    ctx = shot.result.body.context
    if ctx is None or ctx.bundle_id is None or not is_browser(ctx.bundle_id):
        return False
    call = {"type": "tool_use", "id": "reflex_back", "name": "key", "toolset_name": "computer",
            "input": {"text": BACK_KEY}}  # fmt: skip
    try:
        cu = parse(call, shot.result.body.width, shot.result.body.height)
    except CuParseError:
        return False
    combo = cu.combos[0] if cu.combos else None
    halted = await runner._post(cu, combo, None, shot.result.body.shot_id)
    return halted is None and runner.state.unchanged is None


async def back_to(runner: Runner, last: Last, look: Any) -> MapResultBody | None:
    """Back, then the map once it shows the page the last press was made on; None otherwise."""
    if not await back(runner):
        return None
    for _ in range(LOOKS):
        snap: MapResultBody | None = await look()
        if snap is not None and snap.title == last.title and snap.site == last.site:
            return snap
        if runner.session.stopped:
            return None
        await asyncio.sleep(LOOK_GAP_S)
    return None

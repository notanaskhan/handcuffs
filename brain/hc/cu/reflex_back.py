"""Release 2 item 3 (engine plan § 5 "corrections and follow-ups", § 10.4 `back`): "back", and a correction
("no, the second one", "instead, the cheapest") after a reflex press.

- `back`: one gated `key cmd+left` in a browser in front (Chromium and Firefox go back on it; where nothing
  changes the step reads as `noEffect` and the planner takes over). Never with a text field focused on the
  map (there it would move the caret).
- A correction after a press that opened another page in the same tab (`address` / `title` seen, under
  FRESH_S ago, same app): back first, then wait until the map shows the page that press was made on (its
  title) before choosing again; another page never gets the corrected press. A press that changed nothing
  but a control, a menu or a new window: the correction runs on the current map.
2026-12-26 (launch test: "no, the second one" after the planner opened the first result pressed the second
link of the opened page): the planner's picks are remembered too. A planner map press of a link (or of the
item its `pick` chose) that opened a page records that page like a reflex press; a planner click on the
screenshot in a browser records the page it was made on with the effect unknown, and a correction then goes
back when the page in front is another one (title / site differ). Back repeats (up to BACKS) while each back
lands on another page that isn't it; when it can't get there, the planner gets the request with a note.
Typing, pasting, opening a page or an app forgets the record (the user moved on).
`Last` holds closed values only (bundle id, the page's title and site, the effect name), never page text
beyond the title the map (or the screen context) already carries.
"""

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Final

from hc.core.browsers import is_browser
from hc.cu import keys
from hc.cu.actions import CuAction
from hc.cu.calls import Runner, capture
from hc.engine.lists import FIELDS
from hc.wire.map import MapResultBody

FRESH_S: Final = 60.0  # the follow-up carry window (hc.session.follow_ups.CARRY_WINDOW_NS)
NAVIGATED: Final = frozenset({"address", "title"})
BACK_KEY: Final = "cmd+Left"
LOOKS: Final = 6
LOOK_GAP_S: Final = 0.15
BACKS: Final = 3
FORGETS: Final = frozenset({"type", "paste", "open_url", "launch"})  # a planner step that moves on
NOT_BACK: Final = ("The user corrected the last choice (they mean another item of the same list), but I "
                   "couldn't get back to the page that list was on. Go back to it and choose the item they "
                   "asked for.")  # fmt: skip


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


def clicked(agent: str, name: str, ctx: Any) -> None:
    """A planner step posted in a browser (Runner._post): a click on the screenshot records the page it was
    made on (its effect unknown); typing, pasting or opening something forgets the record."""
    if name in FORGETS:
        forget(agent)
        return
    bundle = getattr(ctx, "bundle_id", None)
    if name != "left_click" or not isinstance(bundle, str) or not is_browser(bundle):
        return
    url = getattr(ctx, "url", None)
    site = url.split("://", 1)[-1].split("/", 1)[0].casefold() if isinstance(url, str) and url else None
    title = getattr(ctx, "window_title", None)
    _last[agent] = Last(
        bundle, title if isinstance(title, str) else None, site or None, None, time.monotonic()
    )


def navigated(agent: str, snap: MapResultBody | None) -> Last | None:
    """The last press, when it opened another page in this same app within FRESH_S (a click at a point:
    when the page in front isn't the one it was made on)."""
    last = _last.get(agent)
    if last is None or time.monotonic() - last.at > FRESH_S:
        return None
    if snap is not None and snap.app is not None and snap.app.bundle_id != last.bundle:
        return None
    if last.effect is None:
        return last if snap is not None and not same_page(last, snap) else None
    return last if last.effect in NAVIGATED else None


def _host(site: str | None) -> str | None:
    return site.casefold().removeprefix("www.") if site else None


def _title(title: str | None) -> str:
    return " ".join((title or "").casefold().split())


def same_page(last: Last, snap: MapResultBody) -> bool:
    """`snap` shows the page `last` was made on: the same site (when both are known) and title (a window
    title may carry the browser's or the profile's name after the page's)."""
    if last.site and snap.site and _host(last.site) != _host(snap.site):
        return False
    a, b = _title(last.title), _title(snap.title)
    if not a or not b:
        return a == b and bool(last.site and snap.site)
    return a == b or a.startswith(b) or b.startswith(a)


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
    combo = keys.combo(BACK_KEY)
    if combo is None:
        return False
    cu = CuAction(tool_id="reflex_back", name="key", combos=(combo,))  # as parse builds a key step
    halted = await runner._post(cu, combo, None, shot.result.body.shot_id)
    return halted is None and runner.state.unchanged is None


async def back_to(
    runner: Runner, last: Last, look: Any, now: MapResultBody | None = None
) -> MapResultBody | None:
    """Back (up to BACKS times), then the map once it shows the page the last press was made on; None
    otherwise (the planner gets the request with a note). Another back only after the last one landed on
    another page that isn't it (a page still loading is waited for, never backed past)."""
    before = _title(now.title) if now is not None else None
    for _ in range(BACKS):
        if not await back(runner):
            break
        landed = None
        for _ in range(LOOKS):
            snap: MapResultBody | None = await look()
            if snap is not None and same_page(last, snap):
                return snap
            if runner.session.stopped:
                return None
            if snap is not None and before is not None and _title(snap.title) != before:
                landed = _title(snap.title)
                break
            await asyncio.sleep(LOOK_GAP_S)
        if landed is None:
            break
        before = landed
    runner.state.ran_note = NOT_BACK
    return None

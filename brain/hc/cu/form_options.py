"""The option of a list `choose` left showing (security review HIGH, 2026-12-26): the client presses only
an exact native menu item itself; for a web listbox or suggestion list it types / opens, waits for the list
and answers `uncertain` + `dialog` without pressing. The option is then pressed here as its own gated
`map_act` click with the option's own role, label and near words, so the gate's send / pay / delete rules
judge it and an unconfirmed effectful press is never repeated. Only option-like roles near the control count;
a plain button or link is never an "option". Pure choice + one gated press; no site rules.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Final

from hc.core.action import Verb
from hc.cu import map_run, unchanged
from hc.engine import resolve
from hc.session.task_loop import Finish
from hc.wire.map import MapElement, MapResultBody

ROLES: Final = frozenset({"AXStaticText", "AXMenuItem", "AXRow", "AXCell", "AXGroup", "AXListItem"})
NEAR_Y: Final = 450
NEAR_X: Final = 300
TOOL: Final = "reflex_option"
DONE: Final = "Chose it."

Look = Callable[[str], Awaitable[MapResultBody | None]]


def shown(outcome: Any) -> bool:
    """The client's answer for "the list is showing; press its option yourself"."""
    return outcome is not None and outcome.outcome == "uncertain" and outcome.effect_seen == "dialog"


def near(e: MapElement, control: MapElement) -> bool:
    gap = max(0, e.y - (control.y + control.h), control.y - (e.y + e.h))
    return gap <= NEAR_Y and e.x < control.x + control.w + NEAR_X and e.x + e.w > control.x - NEAR_X


def best(snap: MapResultBody, control: MapElement, value: str) -> MapElement | None:
    """The option matching `value` (exact > starts > contains, then reading order) near the control."""
    scored = []
    for e in snap.elements:
        if (
            e.role not in ROLES
            or not e.press
            or not e.enabled
            or e.sensitive
            or not e.label
            or e.id == control.id
        ):
            continue
        if not near(e, control) or not resolve.shown(e, snap.view):
            continue
        got = resolve.score(value, e.label)
        if got is not None and got[1] != "close":
            scored.append((-got[0], e.y, e.x, e))
    return min(scored, key=lambda s: s[:3])[3] if scored else None


async def press(runner: Any, control: MapElement, value: str, look: Look) -> Finish | None:
    """Presses the shown option through the gate; None hands over to the planner."""
    snap = await look(value)
    option = best(snap, control, value) if snap is not None else None
    if snap is None or option is None:
        return None
    got = await map_run._act(
        runner, f"{TOOL}_{runner.state.steps + 1}", None, snap, option, "click", "any", None
    )
    if got.text == unchanged.UNSURE:
        return Finish(Verb.FAIL, unchanged.UNSURE)
    if got.is_error and runner.last_sent is None:  # denied, declined or held by the gate
        return Finish(Verb.FAIL, got.text)
    outcome = getattr(runner.last_sent, "map", None)
    if outcome is not None and outcome.outcome == "confirmed":
        return Finish(Verb.DONE, DONE)
    return None


__all__ = ["ROLES", "best", "press", "shown"]

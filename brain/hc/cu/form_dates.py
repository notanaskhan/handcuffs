"""Calendar pickers (docs/engine/plan.md § 5 R2.3): when a date field ignores typing (read-only, opens a
picker), the reflex works the picker the way a person does, role- and position-based, no site rules:

1. find the shown month: a text or label reading "<Month> <Year>" near the field; none: press the field's
   opener (a small control just right of it, else the field) and look again;
2. step months with the picker's arrows: the pressable controls on the heading's row, leftmost = earlier,
   rightmost = later (both "< January 2027 >" and "January 2027 << >>" shapes), one press per month, each
   checked by the heading moving one month the right way;
3. press the day: a cell named with the full date beats one named only by its number; among numbers, the first
   after the month's "1" (the spill-over days of the month before come first);
4. ask the client to `choose` the date again: it confirms without typing once the field reads as that date.

Every press is a gated `map_act` click (hc.cu.map_run); anything unclear hands over to the planner (None),
but a press the gate denied or held, the user declined, or whose effect is unsure ends the task (Finish).
"""

import asyncio
import datetime as dt
from collections.abc import Awaitable, Callable
from typing import Any, Final

from hc.core.action import Verb
from hc.cu import map_run, unchanged
from hc.engine import dates, resolve
from hc.session.task_loop import Finish
from hc.wire.map import MapElement, MapResultBody

MONTH_STEPS: Final = 24
NEAR_Y: Final = 450
NEAR_X: Final = 350
ROW: Final = 20  # an arrow's centre is within this of the heading's centre (points)
OPENER_GAP: Final = 80
TOOL: Final = "reflex_date"
SETTLES: Final = 2
SETTLE_S: Final = 0.3

Look = Callable[[], Awaitable[MapResultBody | None]]


def _cx(n: Any) -> float:
    return float(n.x + n.w / 2)


def _cy(n: Any) -> float:
    return float(n.y + n.h / 2)


def heading(snap: MapResultBody, field: MapElement) -> tuple[int, int, Any] | None:
    """(year, month, node) of the calendar heading nearest the field."""
    found = []
    nodes: list[Any] = [*snap.texts, *snap.elements]
    for n in nodes:
        got = dates.shown_month(n.label or "") if n.label else None
        if got is None:
            continue
        gap = max(0, n.y - (field.y + field.h), field.y - (n.y + n.h))
        if gap <= NEAR_Y and abs(_cx(n) - _cx(field)) <= NEAR_X + field.w:
            found.append((gap, got, n))
    if not found:
        return None
    _, (year, month), node = min(found, key=lambda f: f[0])
    return year, month, node


def opener(snap: MapResultBody, field: MapElement) -> MapElement:
    """A small pressable control just right of the field on its row (a calendar button), else the field."""
    row = [e for e in snap.elements if resolve.pressable(e) and e.enabled and abs(_cy(e) - _cy(field)) <= ROW
           and 0 <= e.x - (field.x + field.w) <= OPENER_GAP and e.w <= 60]  # fmt: skip
    return min(row, key=lambda e: e.x) if row else field


def chain(snap: MapResultBody, group: int | None, levels: int) -> set[int]:
    """`group` and its ancestors, `levels` in all (the map's lists ancestry)."""
    parents = {g.id: g.parent for g in snap.groups}
    out: set[int] = set()
    while group is not None and len(out) < levels:
        out.add(group)
        group = parents.get(group)
    return out


def inside(snap: MapResultBody, e: MapElement, head: Any) -> bool:
    """Whether `e` is in the picker the heading belongs to: one of the heading's two nearest ancestors is one
    of e's three nearest (a day inside the picker's table; a control under the picker, like the next field's
    own calendar button, is not). Without ancestry (no lists): true."""
    if not snap.groups or head.group is None:
        return True
    return bool(chain(snap, e.group, 3) & chain(snap, head.group, 2))


def arrows(snap: MapResultBody, head: Any) -> tuple[MapElement, MapElement] | None:
    """(earlier, later): the leftmost and rightmost pressable controls on the heading's row in its picker."""
    row = [e for e in snap.elements if resolve.pressable(e) and e.enabled and abs(_cy(e) - _cy(head)) <= ROW
           and abs(_cx(e) - _cx(head)) <= NEAR_X and e.w <= 80 and inside(snap, e, head)]  # fmt: skip
    if len(row) < 2:
        return None
    row.sort(key=lambda e: e.x)
    return row[0], row[-1]


def day_cell(snap: MapResultBody, head: Any, day: dt.date) -> MapElement | None:
    below = [e for e in snap.elements if e.press and e.enabled and not e.sensitive and e.label
             and head.y < e.y <= head.y + NEAR_Y and abs(_cx(e) - _cx(head)) <= NEAR_X
             and inside(snap, e, head)]  # fmt: skip
    below.sort(key=lambda e: (e.y, e.x))
    full = [e for e in below if dates.day_label(e.label or "", day) == 2]
    if full:
        return full[0]
    first = next((i for i, e in enumerate(below) if (e.label or "").strip() == "1"), 0)
    numbers = [e for e in below[first:] if dates.day_label(e.label or "", day) == 1]
    return numbers[0] if numbers else None


class Ended(Exception):
    """Seam review M(a): the gate denied, held or the user declined a press (nothing was posted), or an
    effectful press's outcome is unsure: the task ends with that answer, never handed to the planner."""

    def __init__(self, end: Finish) -> None:
        super().__init__(end.text)
        self.end = end


def _check(runner: Any, got: Any) -> None:
    """Raise Ended for a refusal or an UNSURE answer (as form_options.press and the reflex do)."""
    if got.text == unchanged.UNSURE:
        raise Ended(Finish(Verb.FAIL, unchanged.UNSURE))
    if got.is_error and runner.last_sent is None:  # denied, declined or held by the gate
        raise Ended(Finish(Verb.FAIL, got.text))


class Settle(Exception):
    """A press refused `covered` just after the picker appeared: Chromium's hit test still answers the
    controls under it for a few hundred ms (live: the field below a fresh picker). Look again, then retry."""


async def _press(runner: Any, snap: MapResultBody, e: MapElement, *, quiet: bool = False) -> bool:
    """A gated click; `quiet`: `noEffect` is fine too (a month arrow redraws only texts, which the client's
    check doesn't watch: the heading is checked instead, and the date at the end)."""
    got = await map_run._act(runner, f"{TOOL}_{runner.state.steps + 1}", None, snap, e, "click", "any", None)
    _check(runner, got)
    if getattr(runner.last_sent, "reason", None) == "covered":
        raise Settle
    outcome = getattr(runner.last_sent, "map", None)
    ok = ("confirmed", "no_effect") if quiet else ("confirmed",)
    return not got.is_error and outcome is not None and outcome.outcome in ok


def _same(snap: MapResultBody, e: MapElement) -> MapElement | None:
    same = [x for x in snap.elements if (x.role, x.label) == (e.role, e.label)]
    return same[0] if len(same) == 1 else None


async def calendar(runner: Any, field: MapElement, day: dt.date, look: Look) -> Finish | None:
    """The picker route after `choose` of a date had no effect on `field`; None hands over to the planner."""
    settles = 0
    while True:
        try:
            return await _calendar(runner, field, day, look)
        except Ended as ended:
            return ended.end
        except Settle:
            settles += 1
            if settles > SETTLES:
                return None
            await asyncio.sleep(SETTLE_S)


async def _calendar(runner: Any, field: MapElement, day: dt.date, look: Look) -> Finish | None:
    opened = False
    for _ in range(MONTH_STEPS + 3):
        snap = await look()
        if snap is None or runner.session.stopped:
            return None
        field_now = _same(snap, field) or field
        head = heading(snap, field_now)
        pair = selects(snap, field_now)
        if pair is not None and (head is None or abs(_months(head, day)) > 1):
            # a picker with month and year selects (birth dates are decades back): set them, then the day
            return await _by_selects(runner, field, day, pair, look)
        if head is None:
            if opened:
                return None
            opened = True
            if not await _press(runner, snap, opener(snap, field_now)):
                return None
            continue
        year, month, node = head
        diff = (day.year * 12 + day.month) - (year * 12 + month)
        if diff != 0:
            pair = arrows(snap, node)
            if pair is None or not await _press(runner, snap, pair[1] if diff > 0 else pair[0], quiet=True):
                return None
            after = await look()
            moved = heading(after, field_now) if after is not None else None
            if moved is None or (moved[0] * 12 + moved[1]) - (year * 12 + month) != (1 if diff > 0 else -1):
                return None  # not one month the right way: not this picker's arrows
            continue
        cell = day_cell(snap, node, day)
        if cell is None or not await _press(runner, snap, cell, quiet=True):
            return None
        return await _confirm(runner, field, day, look)
    return None


def _months(head: tuple[int, int, Any], day: dt.date) -> int:
    return (day.year * 12 + day.month) - (head[0] * 12 + head[1])


def selects(snap: MapResultBody, field: MapElement) -> tuple[MapElement, MapElement] | None:
    """(month, year): the picker's two selects near the field, named with "month" and "year"."""
    near_field = [e for e in snap.elements if e.role == "AXPopUpButton" and e.enabled and e.label
                  and 0 <= e.y - field.y <= NEAR_Y
                  and abs(_cx(e) - _cx(field)) <= NEAR_X + field.w]  # fmt: skip
    month = [e for e in near_field if "month" in (e.label or "").casefold().split()]
    year = [e for e in near_field if "year" in (e.label or "").casefold().split()]
    return (month[0], year[0]) if len(month) == 1 and len(year) == 1 else None


async def _by_selects(runner: Any, field: MapElement, day: dt.date, pair: tuple[MapElement, MapElement],
                      look: Look) -> Finish | None:  # fmt: skip
    month = dates.MONTHS[day.month - 1].title()
    for target, value in ((pair[1], str(day.year)), (pair[0], month)):
        snap = await look()
        e = _same(snap, target) if snap is not None else None
        if snap is None or e is None:
            return None
        got = await map_run._act(
            runner, f"{TOOL}_{runner.state.steps + 1}", None, snap, e, "choose", "control", value
        )
        _check(runner, got)
        outcome = getattr(runner.last_sent, "map", None)
        if outcome is None or outcome.outcome != "confirmed":
            return None  # a custom list there: the planner's (its option would need its own gate step)
    snap = await look()
    anchor = _same(snap, pair[1]) if snap is not None else None
    cell = day_cell(snap, anchor, day) if snap is not None and anchor is not None else None
    if snap is None or cell is None or not await _press(runner, snap, cell, quiet=True):
        return None
    return await _confirm(runner, field, day, look)


async def _confirm(runner: Any, field: MapElement, day: dt.date, look: Look) -> Finish | None:
    snap = await look()
    target = _same(snap, field) if snap is not None else None
    if snap is None or target is None:
        return None
    got = await map_run._act(
        runner, f"{TOOL}_check", None, snap, target, "choose", "control", day.isoformat()
    )
    _check(runner, got)
    outcome = getattr(runner.last_sent, "map", None)
    if outcome is not None and outcome.outcome == "confirmed":
        month = dates.MONTHS[day.month - 1].title()
        return Finish(Verb.DONE, f"Set the date to {day.day} {month} {day.year}.")
    return None


__all__ = ["arrows", "calendar", "day_cell", "heading", "opener"]

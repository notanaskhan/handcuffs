"""Extremes past the visible part (docs/engine/plan.md § 10.4, Release 2): "the cheapest" compares the whole
list, not only what shows. While the chosen list runs past the bottom of the visible part, scroll most of a
page and read on (items keep their identity by text across scrolls); then compare every item seen, scroll
back to the winner and press it. Caps: MAX_SCROLLS scrolls down, MAX_ITEMS items, MAX_BACK scrolls back.
Pure over map bodies and the sweep's own state; the caller scrolls, maps again and presses. Two lists that
score within 15 % still ask first (hc.engine.items).

Positions are tracked in page coordinates: how far a scroll really moved is measured from the visible,
uniquely labelled elements both maps share (a page at its end moves less than asked), else the asked units
times the learnt pixels per unit.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from hc.engine import extremes, items, resolve
from hc.engine.lists import Found, Item
from hc.wire.map import MapResultBody

MAX_SCROLLS: Final = 3
MAX_ITEMS: Final = 60
MAX_BACK: Final = 2
PAGE: Final = 0.8  # one scroll down moves this much of the visible height
PX_PER_UNIT: Final = 120.0  # one scroll unit before it is measured (hc.cu.reflex_target's start too)
STUCK_PX: Final = 4  # a scroll that moved less than this reached the end of the page


@dataclass(frozen=True, slots=True)
class Step:
    """Scroll, map again and call `advance` again."""

    direction: str  # up | down
    amount: int  # scroll units (1-15)
    key: str


@dataclass(frozen=True, slots=True)
class Press:
    item: Item  # in the current map
    why: str
    confidence: float


@dataclass
class Sweep:
    extreme: str
    seen: dict[str, tuple[Item, float]] = field(default_factory=dict)  # identity -> (item, top in page px)
    keys: set[str] = field(default_factory=set)  # the items' text keys (to find the same list again)
    offset: float = 0.0  # px scrolled down since the first map
    per: float = PX_PER_UNIT
    scrolls: int = 0
    back: int = 0
    asked: int = 0  # the last scroll's signed units, until the next map measured it
    anchors: dict[tuple[str, str], int] = field(default_factory=dict)
    done: bool = False


def anchors(snap: MapResultBody) -> dict[tuple[str, str], int]:
    """Visible, uniquely labelled elements and their tops (to measure a scroll)."""
    seen: dict[tuple[str, str], list[int]] = {}
    for x in snap.elements:
        if x.label and resolve.shown(x, snap.view):
            seen.setdefault((x.role, x.label), []).append(x.y)
    return {k: ys[0] for k, ys in seen.items() if len(ys) == 1}


def _measure(s: Sweep, now: dict[tuple[str, str], int]) -> None:
    if s.asked == 0:
        return
    moved = sorted(s.anchors[k] - y for k, y in now.items() if k in s.anchors)
    px = float(moved[len(moved) // 2]) if moved else s.asked * s.per
    if moved and px * s.asked > 0:
        s.per = max(20.0, min(400.0, abs(px) / abs(s.asked)))
    if abs(px) < STUCK_PX and s.asked > 0:
        s.done = True  # the end of the page
    s.offset += px
    s.asked = 0


def _ident(it: Item, labels: dict[int, str]) -> str:
    """An item's identity across scrolls: its text and its main action's label (two cards may share a price
    and stock line but not a title link)."""
    return f"{it.key}|{labels.get(it.action, '') if it.action is not None else ''}"


def _list(s: Sweep, found: Sequence[Found]) -> Found | None:
    """The list to read: after the first map, the one sharing the most items with what was seen."""
    lists = items.positional(found)
    if s.seen:
        best = max(lists, key=lambda f: sum(i.key in s.keys for i in f.real()), default=None)
        if best is not None and any(i.key in s.keys for i in best.real()):
            return best
    got = items.for_extreme(found, s.extreme)
    if isinstance(got, items.Chosen):
        return got.found
    kind = extremes.KINDS.get(s.extreme, ("", False))[0]
    return next((f for f in lists if any(extremes.value(kind, i.text) is not None for i in f.real())), None)


def _scroll(s: Sweep, units: float, key: str, now: dict[tuple[str, str], int]) -> Step:
    n = max(1, min(15, round(abs(units))))
    s.asked = n if units > 0 else -n
    s.anchors = now
    return Step("down" if units > 0 else "up", n, key)


def advance(s: Sweep, snap: MapResultBody, found: Sequence[Found]) -> Step | Press | None:
    """The next step of the sweep on a fresh map: a scroll, the press, or None (no answer: the planner's)."""
    now = anchors(snap)
    _measure(s, now)
    top = _list(s, found)
    if top is None:
        return None
    real = [i for i in top.real() if i.action is not None]
    labels = {e.id: e.label or "" for e in snap.elements}
    new = 0
    for it in real:
        ident = _ident(it, labels)
        if it.key and ident not in s.seen and len(s.seen) < MAX_ITEMS:
            s.seen[ident] = (it, it.box.y + s.offset)
            s.keys.add(it.key)
            new += 1
    view = snap.view
    if not s.done and view is not None and real:
        bottom = view.y + view.h
        tall = max(i.box.h for i in real)
        runs_on = max(i.box.y + i.box.h for i in real) >= bottom - tall
        more = s.scrolls == 0 or new > 0
        if runs_on and more and s.scrolls < MAX_SCROLLS and len(s.seen) < MAX_ITEMS:
            s.scrolls += 1
            return _scroll(s, PAGE * view.h / s.per, "the rest of the list", now)
    s.done = True
    idents = list(s.seen)
    winner, why = extremes.pick(s.extreme, [it for it, _ in s.seen.values()])
    if winner is None:
        return None
    win = next(k for k in idents if s.seen[k][0] is winner)
    if s.scrolls:
        why = f"{why} (read over {s.scrolls + 1} screens)"
    here = next((i for i in real if _ident(i, labels) == win), None)
    element = next((e for e in snap.elements if here is not None and e.id == here.action), None)
    if here is not None and element is not None and resolve.shown(element, view):
        return Press(here, why, top.confidence)
    if s.back >= MAX_BACK or view is None:
        return None
    s.back += 1
    _, page_y = s.seen[win]
    d = page_y + winner.box.h / 2 - s.offset - (view.y + view.h / 2)
    return _scroll(s, d / s.per, "the winner", now)


__all__ = ["MAX_BACK", "MAX_ITEMS", "MAX_SCROLLS", "Press", "Step", "Sweep", "advance", "anchors"]

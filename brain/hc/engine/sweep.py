"""Extremes past the visible part (docs/engine/plan.md § 10.4, Release 2): "the cheapest" compares the whole
list, not only what shows. While the chosen list runs past the bottom of the visible part, scroll most of a
page and read on (items keep their identity by text across scrolls); then compare every item seen, scroll
back to the winner and press it (2026-12-26: never while it is clipped at the view's edge: a clipped item's
main action may be another control). Caps: MAX_SCROLLS scrolls down, MAX_ITEMS items, MAX_BACK scrolls back.
Pure over map bodies and the sweep's own state; the caller scrolls, maps again and presses. Two lists that
score within 15 % still ask first (hc.engine.items).

Positions are tracked in page coordinates: how far a scroll really moved is measured from the visible,
uniquely labelled elements both maps share (a page at its end moves less than asked), else the asked units
times the learnt pixels per unit.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from hc.engine import extremes, items, resolve
from hc.engine.lists import Found, Item
from hc.wire.map import MapResultBody

MAX_SCROLLS: Final = 3
MAX_ITEMS: Final = 60
MAX_BACK: Final = 2
PAGE: Final = 0.8  # one scroll down moves this much of the visible height
PX_PER_UNIT: Final = 120.0  # one scroll unit before it is measured (hc.cu.reflex_target's start too)
EDGE_PX: Final = 2  # an item's frame this close to the view's edge may be clipped there
CLIPPED: Final = 0.9  # ... when it is shorter than this share of the list's tallest item
STUCK_PX: Final = 4  # a settled scroll that moved less than this reached the end of the page
STILL_PX: Final = 2  # two looks this close: the page stopped moving
MIN_STILL: Final = 3  # ... but only after this many looks (Chrome's frames lag a scroll by ~0.55 s)
MAX_WAITS: Final = 5
WAIT_S: Final = 0.15


@dataclass(frozen=True, slots=True)
class Step:
    """Scroll, map again and call `advance` again."""

    direction: str  # up | down
    amount: int  # scroll units (1-15)
    key: str


@dataclass(frozen=True, slots=True)
class Wait:
    """The last scroll hasn't moved the page yet: wait WAIT_S, map again and call `advance` again."""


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
    waits: int = 0  # looks again since the last scroll
    learnt: bool = False  # `per` was measured once
    last_px: float | None = None  # how far the last look saw the page moved (while waiting)


def anchors(snap: MapResultBody) -> dict[tuple[str, str], int]:
    """Visible, uniquely labelled elements and their tops (to measure a scroll)."""
    seen: dict[tuple[str, str], list[int]] = {}
    for x in snap.elements:
        if x.label and resolve.shown(x, snap.view):
            seen.setdefault((x.role, x.label), []).append(x.y)
    return {k: ys[0] for k, ys in seen.items() if len(ys) == 1}


def _measure(s: Sweep, now: dict[tuple[str, str], int]) -> bool:
    """False: the map doesn't show the last scroll yet, so look again. Chrome moves its accessibility frames
    only ~0.55 s after a wheel scroll (measured live: frozen, then at once), so a look right after one sees
    the old places. Settled when it moved at least half as far as asked; or, after MIN_STILL looks, when two
    in a row agree (the end of the page); or after MAX_WAITS looks."""
    if s.asked == 0:
        return True
    moved = sorted(s.anchors[k] - y for k, y in now.items() if k in s.anchors)
    px = float(moved[len(moved) // 2]) if moved else s.asked * s.per
    asked = s.asked * s.per
    full = moved and abs(px) >= 0.5 * abs(asked)
    still = s.waits >= MIN_STILL and s.last_px is not None and abs(px - s.last_px) < STILL_PX
    if moved and not full and not still and s.waits < MAX_WAITS:
        s.waits += 1
        s.last_px = px
        return False
    if moved and px * s.asked > 0:
        # a scroll that hit the end of the page moves less than asked: after the first, only grow
        est = max(20.0, min(400.0, abs(px) / abs(s.asked)))
        s.per = est if not s.learnt else max(s.per, est)
        s.learnt = True
    if abs(px) < STUCK_PX and s.asked > 0:
        s.done = True  # the end of the page
    s.offset += px
    s.asked = 0
    s.waits = 0
    s.last_px = None
    return True


def _kind(s: Sweep) -> str:
    return extremes.KINDS.get(s.extreme, ("", False))[0]


def _list(s: Sweep, found: Sequence[Found]) -> Found | None:
    """The list to read: after the first map, the one sharing the most items with what was seen (any list:
    items clipped at the view's edge can make the same list look unfit for positions)."""
    if s.keys:
        best = max(found, key=lambda f: sum(i.key in s.keys for i in f.real()), default=None)
        if best is not None and any(i.key in s.keys for i in best.real()):
            return best
    got = items.for_extreme(found, s.extreme)
    if isinstance(got, items.Chosen):
        return got.found
    kind = _kind(s)
    lists = items.positional(found)
    return next((f for f in lists if any(extremes.value(kind, i.text) is not None for i in f.real())), None)


def _same(s: Sweep, a: Item, a_y: float, b: Item, b_y: float) -> bool:
    """The same item seen twice: the same text, or the same value where the two overlap on the page (an
    item clipped at the view's edge loses part of its text)."""
    if a.key == b.key and abs(a_y - b_y) < max(a.box.h, b.box.h):
        return True
    va, vb = extremes.value(_kind(s), a.text), extremes.value(_kind(s), b.text)
    return va is not None and va == vb and a_y < b_y + b.box.h and b_y < a_y + a.box.h


def _reanchor(s: Sweep, real: Sequence[Item]) -> None:
    """Items seen before give the offset outright (their page position is known): the median of what the
    once-seen, unclipped ones say. A scroll measured on no shared element otherwise drifts."""
    once = {}
    for k, (it, y) in s.seen.items():
        base = k.split("#", 1)[0]
        once[base] = None if base in once else (it, y)
    says = sorted(y - i.box.y for i in real if (hit := once.get(i.key)) is not None
                  for it, y in [hit] if abs(it.box.h - i.box.h) < 2)  # fmt: skip
    if says:
        s.offset = says[len(says) // 2]


def _scroll(s: Sweep, units: float, key: str, now: dict[tuple[str, str], int]) -> Step:
    n = max(1, min(15, round(abs(units))))
    s.asked = n if units > 0 else -n
    s.anchors = now
    return Step("down" if units > 0 else "up", n, key)


def _whole(item: Item, real: Sequence[Item], view: Any) -> bool:
    """The item isn't clipped at the view's edge: Chrome cuts a frame there, so an item at an edge and
    shorter than the list's tallest is partly hidden (and its main action can be another control, its
    "Add to basket" button when its picture and title link are cut off)."""
    at_edge = item.box.y <= view.y + EDGE_PX or item.box.y + item.box.h >= view.y + view.h - EDGE_PX
    return not at_edge or item.box.h >= CLIPPED * max(i.box.h for i in real)


def advance(s: Sweep, snap: MapResultBody, found: Sequence[Found]) -> Step | Wait | Press | None:
    """The next step of the sweep on a fresh map: a scroll, a look again, the press, or None (no answer: the
    planner's)."""
    now = anchors(snap)
    if not _measure(s, now):
        return Wait()
    top = _list(s, found)
    if top is None:
        return None
    real = [i for i in top.real() if i.action is not None]
    _reanchor(s, real)
    new = 0
    for it in real:
        y = it.box.y + s.offset
        if not it.key or any(_same(s, it, y, o, oy) for o, oy in s.seen.values()):
            continue
        if len(s.seen) < MAX_ITEMS:
            n = sum(1 for k in s.seen if k.split("#", 1)[0] == it.key)
            s.seen[f"{it.key}#{n}"] = (it, y)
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
    winner, why = extremes.pick(s.extreme, [it for it, _ in s.seen.values()])
    if winner is None:
        return None
    win_y = next(y for it, y in s.seen.values() if it is winner)
    if s.scrolls:
        why = f"{why} (read over {s.scrolls + 1} screens)"
    here = next((i for i in real if _same(s, i, i.box.y + s.offset, winner, win_y)), None)
    element = next((e for e in snap.elements if here is not None and e.id == here.action), None)
    whole = here is not None and (view is None or _whole(here, real, view))
    if here is not None and element is not None and resolve.shown(element, view) and (
            whole or s.back >= MAX_BACK):  # fmt: skip
        return Press(here, why, top.confidence)
    if s.back >= MAX_BACK or view is None:
        return None
    s.back += 1
    d = win_y + winner.box.h / 2 - s.offset - (view.y + view.h / 2)
    return _scroll(s, d / s.per, "the winner", now)


__all__ = ["MAX_BACK", "MAX_ITEMS", "MAX_SCROLLS", "Press", "Step", "Sweep", "Wait", "advance", "anchors"]

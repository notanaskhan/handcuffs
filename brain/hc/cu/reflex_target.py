"""Reflex targets (docs/engine/plan.md § 10.3-10.4): a parsed reflex and a live map -> the one element to act
on, the action kind and its expected effect, or None (the planner's). Uses Lists for positions and extremes,
the Resolver for names, and the fast model only for an unclear choice among listed ids. Never acts.

List memory: per agent, app and site, the item keys seen in reading order across scrolls (items are matched
on their text, not the element), so "the first one" means the list's first item even when it is scrolled out
(the caller scrolls back to it).
"""

import asyncio
import datetime as dt
import re
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from hc.cu import hints
from hc.engine import dates, items, lists, pick, resolve, sweep
from hc.engine.resolve import Reflex
from hc.wire.map import MapElement, MapResultBody

MEMORY_MAX: Final = 32
EXPECT_BY_ROLE: Final = {"AXLink": "page", "AXCheckBox": "control", "AXRadioButton": "control",
                         "AXSwitch": "control", "AXToggle": "control", "AXTab": "control",
                         "AXPopUpButton": "menu", "AXMenuButton": "menu", "AXComboBox": "menu"}  # fmt: skip


# v1.28 forms (plan § 5 R2.3): what `set` and `choose` act on
STATES: Final = frozenset({"AXCheckBox", "AXRadioButton", "AXSwitch", "AXToggle"})
DROPDOWNS: Final = frozenset({"AXPopUpButton", "AXComboBox", "AXMenuButton"})
TYPED: Final = frozenset({"AXTextField", "AXComboBox"})  # typed through `choose` (suggestions)
DATES: Final = frozenset({"AXDateField", "AXTextField", "AXComboBox"})
CHOOSABLE: Final = DROPDOWNS | TYPED | {"AXDateField"}
SLIDERS: Final = frozenset({"AXSlider", "AXIncrementor"})  # v1.29: set to a number, a percent, min or max
SLIDE_VALUE: Final = re.compile(r"\d{1,7}(?:\.\d{1,3})?\s?%?|min(?:imum)?|max(?:imum)?")


@dataclass(frozen=True, slots=True)
class Plan:
    element: MapElement
    kind: str  # click | focus | type | choose | set
    expected: str
    text: str | None
    why: str
    confidence: float | None = None  # the list's, for a position or an extreme
    snap: MapResultBody | None = None  # the map `element` belongs to when choosing mapped again (a sweep)


@dataclass(frozen=True, slots=True)
class Scroll:
    """The wanted item is above the visible part of its list, or the named target is outside the visible part
    (found by a `beyond` search): scroll, then look again."""

    key: str
    direction: str = "up"
    amount: int = 10  # the planner's scroll units (1-15)


PX_PER_UNIT: Final = 120  # one scroll unit (3 wheel lines) moves a page about this far; corrected live


@dataclass
class Memory:
    keys: list[str]
    last: tuple[str, str] | None = None  # the last target's (role, label), for "that"
    # the last scroll toward a named target: (the visible tops then, signed units)
    toward: tuple[dict[tuple[str, str], int], int] | None = None


_memory: OrderedDict[tuple[str, str, str], Memory] = OrderedDict()


def memory(agent: str, snap: MapResultBody) -> Memory:
    key = (agent, snap.app.bundle_id if snap.app else "", snap.site or "")
    got = _memory.pop(key, None) or Memory(keys=[])
    _memory[key] = got
    while len(_memory) > MEMORY_MAX:
        _memory.popitem(last=False)
    return got


def merge(seen: list[str], now: Sequence[str]) -> list[str]:
    """The list's keys in reading order across scrolls (`now` is what is visible)."""
    now = [k for k in now if k]
    if not seen or not set(seen) & set(now):
        return list(now)
    if now[0] in seen:
        p = seen.index(now[0])
        return seen[:p] + list(now) + [k for k in seen[p + len(now) :] if k not in now]
    return list(now) + [k for k in seen if k not in now]


def expected(e: MapElement) -> str:
    return EXPECT_BY_ROLE.get(e.role, "any")


def by_id(snap: MapResultBody, eid: int | None) -> MapElement | None:
    return next((e for e in snap.elements if e.id == eid), None)


def _where(e: MapElement, snap: MapResultBody) -> str:
    ys = [x.y for x in snap.elements] or [0]
    lo, hi = min(ys), max(ys) or 1
    third = (e.y - lo) / max(1, hi - lo)
    return "top" if third < 0.34 else "middle" if third < 0.67 else "bottom"


async def _ask(runner: Any, settings: Any, said: str, snap: MapResultBody,
               options: Sequence[tuple[MapElement, str]]) -> MapElement | None:  # fmt: skip
    reader = getattr(settings, "asked_reader", None)
    if reader is None or not options:
        return None
    cands = [pick.Candidate(e.id, e.role, e.label or "", group, _where(e, snap)) for e, group in options[:12]]
    got = await pick.ask(reader, said, cands, agent=runner.session.agent.id, tag=runner.session.tag,
                         app=runner.session.target.name, title=snap.title)  # fmt: skip
    if got is None or not got.usable or got.action not in ("press", "focus", "type"):
        return None
    return by_id(snap, got.target)


async def choose(runner: Any, settings: Any, said: str, reflex: Reflex,
                 snap: MapResultBody) -> Plan | Scroll | None:  # fmt: skip
    mem = memory(str(runner.session.agent.id), snap)
    if reflex.kind == "set" and reflex.name and reflex.text in ("on", "off"):
        return await _set(runner, settings, said, reflex, snap)
    if reflex.kind == "choose" and reflex.name and reflex.text:
        return await _choose(runner, settings, said, reflex.name, reflex.text, snap)
    if reflex.kind == "menu" and len(reflex.parts) >= 2:
        return await _menu(runner, settings, said, reflex.parts, snap)
    if reflex.kind == "press" and reflex.name:
        m = resolve.match(reflex.name, snap.elements, view=snap.view)
        if reflex.pick and m.winner is None and not m.candidates:  # "choose economy": a dropdown's value
            return await _value(runner, settings, said, reflex.name, snap)
        e = m.winner or await _ask(runner, settings, said, snap, [(c.element, "page") for c in m.candidates])
        if e is not None and not resolve.shown(e, snap.view):
            return toward(e, snap, mem)
        return Plan(e, "click", expected(e), None, m.reason) if e is not None else None
    if reflex.kind == "that":
        if mem.last is None:
            return None
        same = [e for e in snap.elements if (e.role, e.label) == mem.last and resolve.pressable(e)]
        return Plan(same[0], "click", expected(same[0]), None, "the last target") if len(same) == 1 else None
    if reflex.kind in ("focus", "type"):
        fields = [e for e in snap.elements if resolve.typeable(e) and e.enabled]
        if reflex.name:
            m = resolve.match(reflex.name, snap.elements, fields=True)
            options = [(c.element, "page") for c in m.candidates]
            e = m.winner or await _ask(runner, settings, said, snap, options)
        else:
            focused = [f for f in fields if f.focused]
            e = focused[0] if focused else fields[0] if len(fields) == 1 else None
        if e is None:
            return None
        if reflex.kind == "focus":
            return Plan(e, "focus", "any", None, "the named field")
        if reflex.name and e.role in TYPED and not searchy(e):  # a list may follow: choose its match
            return Plan(e, "choose", "control", reflex.text, "the named field (suggestions)")
        return Plan(e, "type", "text", reflex.text, "the named field" if reflex.name else "the focused field")
    if reflex.kind in ("press_item", "extreme"):
        return await _item(runner, settings, said, reflex, snap, mem)
    return None


async def _menu(runner: Any, settings: Any, said: str, parts: Sequence[str],
                snap: MapResultBody) -> Plan | None:  # fmt: skip
    """v1.29 "File > New": the menu bar command named last, inside the menu named before it (its `near`);
    pressed through accessibility. No such command (a web page's "the Cabin menu" is a dropdown): the
    dropdown choice of the same words."""
    menu, name = parts[-2], parts[-1]
    commands = [e for e in snap.elements if e.menu and e.role == "AXMenuItem" and not e.sensitive]
    inside = [e for e in commands if e.near and resolve.score(menu, e.near) is not None]
    m = resolve.match(name, inside or commands, view=snap.view, accept=lambda e: True)
    if m.winner is None and not m.candidates:
        if not commands and len(parts) == 2:
            return await _choose(runner, settings, said, menu, name, snap)
        return None
    e = m.winner or await _ask(runner, settings, said, snap, [(c.element, "menu") for c in m.candidates])
    if e is None or not e.menu:
        return None
    return Plan(e, "click", "any", None, f"the menu command ({m.reason})")


def searchy(e: MapElement) -> bool:
    """A search box (its name says so): typed plainly, its suggestions never pressed by a reflex."""
    words = set(lists.norm(e.label or "").split())
    return e.role == "AXSearchField" or bool(words & set(hints.words("forms", "search")))


async def _set(runner: Any, settings: Any, said: str, reflex: Reflex, snap: MapResultBody) -> Plan | None:
    """tick / untick: the checkbox, radio or switch named (the client presses only when its state differs)."""
    assert reflex.name is not None
    m = resolve.match(reflex.name, snap.elements, view=snap.view,
                      accept=lambda e: e.role in STATES and not e.sensitive)  # fmt: skip
    e = m.winner or await _ask(runner, settings, said, snap, [(c.element, "page") for c in m.candidates])
    if e is None or e.role not in STATES or not resolve.shown(e, snap.view):
        return None
    return Plan(e, "set", "control", reflex.text, m.reason)


def today() -> dt.date:
    return dt.date.today()


async def _choose(runner: Any, settings: Any, said: str, name: str, value: str,
                  snap: MapResultBody) -> Plan | None:  # fmt: skip
    """choose / set: the control named, set to the value (a date becomes ISO for the client)."""
    day = dates.spoken(value, today())
    roles = DATES if day is not None else CHOOSABLE
    if day is None and SLIDE_VALUE.fullmatch(value.strip().casefold()):
        roles = roles | SLIDERS  # "volume to 30%": a slider (a dropdown or field may still hold such a value)
    pool = [e for e in snap.elements if e.role in roles and not e.sensitive and e.enabled]
    m = resolve.match(name, pool, view=snap.view, accept=lambda e: True)
    e = m.winner
    if e is None and day is not None and lists.norm(name) in ("date", "the date", "day"):
        native = [x for x in pool if x.role == "AXDateField"]
        e = native[0] if len(native) == 1 else None  # "set the date": the page's one date field
    e = e or await _ask(runner, settings, said, snap, [(c.element, "page") for c in m.candidates])
    if e is None or e.role not in roles or not resolve.shown(e, snap.view):
        return None
    text = day.isoformat() if day is not None else value
    if e.role in SLIDERS:
        return Plan(e, "slide", "control", text, "the named slider")
    return Plan(e, "choose", "control", text, "the named control")


async def _value(runner: Any, settings: Any, said: str, value: str, snap: MapResultBody) -> Plan | None:
    """For "choose economy" with nothing named so: the page's one dropdown, else the fast model's pick."""
    drops = [e for e in snap.elements if e.role in DROPDOWNS - TYPED and e.enabled and not e.sensitive
             and resolve.shown(e, snap.view)]  # fmt: skip
    options = [(d, "page") for d in drops]
    e = drops[0] if len(drops) == 1 else await _ask(runner, settings, said, snap, options)
    return Plan(e, "choose", "control", value, "the page's dropdown") if e in drops and e else None


async def _item(runner: Any, settings: Any, said: str, reflex: Reflex, snap: MapResultBody,
                mem: Memory) -> Plan | Scroll | None:  # fmt: skip
    found = lists.find(snap, advert=hints.words("lists", "advert"))
    swept: sweep.Sweep | None = getattr(runner, "sweep", None)  # this attempt's sweep (Release 2)
    if reflex.kind == "extreme" and swept is not None and swept.extreme == (reflex.extreme or ""):
        return await _swept(runner, swept, snap, found, reflex.name)
    if reflex.kind == "extreme":
        got = items.for_extreme(found, reflex.extreme or "")
        if not isinstance(got, items.Ask):  # two close lists still ask first; else read the whole list
            runner.sweep = sweep.Sweep(reflex.extreme or "")
            return await _swept(runner, runner.sweep, snap, found, reflex.name)
    else:
        got = items.for_position(found, reflex.index or 1)
    if got is None:
        return None
    if isinstance(got, items.Ask):
        options = []
        for n, (_, it) in enumerate(got.options, start=1):
            e = by_id(snap, it.action)
            if e is not None:
                options.append((e, f"list {n}, item {it.index}"))
        e = await _ask(runner, settings, said, snap, options)
        if e is None:
            return None
        return Plan(e, "click", expected(e), None, "the fast model chose the list", 0.5)
    top = got.found
    if got.item is not None:  # an extreme
        e = by_id(snap, got.item.action)
        if e is None:
            return None
        e = inside(runner, snap, got.item.box, reflex.name, e)
        return Plan(e, "click", expected(e), None, got.why, top.confidence)
    items_ = top.real()
    mem.keys = merge(mem.keys, [i.key for i in items_])
    index = reflex.index or 1
    if index > 0 and index <= len(mem.keys):
        wanted = mem.keys[index - 1]
        visible = [i.key for i in items_]
        if wanted not in visible:
            first = mem.keys.index(visible[0]) if visible and visible[0] in mem.keys else 0
            return Scroll(wanted) if index - 1 < first else None
        item = items_[visible.index(wanted)]
    else:
        at = resolve.item_index(index, len(items_))
        if at is None:
            return None
        item = items_[at]
    e = by_id(snap, item.action)
    if e is None:
        return None
    e = inside(runner, snap, item.box, reflex.name, e)
    return Plan(e, "click", expected(e), None, f"item {item.index}: {item.why}", top.confidence)


async def _swept(runner: Any, s: sweep.Sweep, snap: MapResultBody, found: Sequence[lists.Found],
                 within: str | None = None) -> Plan | Scroll | None:  # fmt: skip
    """An extreme over the whole list: read on past the view, then back to the winner (hc.engine.sweep).
    A scroll Chrome hasn't landed yet is waited for with fresh maps (gated looks, like every map)."""
    from hc.cu import reflex  # the reflex's own look (it imports this module)

    got = sweep.advance(s, snap, found)
    while isinstance(got, sweep.Wait):
        await asyncio.sleep(sweep.WAIT_S)
        fresh = await reflex.look(runner)
        if fresh is None:
            return None
        snap = fresh
        got = sweep.advance(s, snap, lists.find(snap, advert=hints.words("lists", "advert")))
    if isinstance(got, sweep.Step):
        return Scroll(got.key, got.direction, got.amount)
    if got is None:
        return None
    e = by_id(snap, got.item.action)
    if e is None:
        return None
    e = inside(runner, snap, got.item.box, within, e)
    return Plan(e, "click", expected(e), None, got.why, got.confidence, snap)


def inside(runner: Any, snap: MapResultBody, item_box: Any, name: str | None, main: MapElement) -> MapElement:
    """2026-12-26: "add the cheapest to the basket": the item's own control with that name (exactly, or
    starting so), when it has one, instead of its main action; `runner.state.within` says it was used."""
    if not name:
        return main
    pool = [e for e in snap.elements if resolve.pressable(e) and e.enabled and e.label
            and item_box.x <= e.x + e.w / 2 <= item_box.x + item_box.w
            and item_box.y <= e.y + e.h / 2 <= item_box.y + item_box.h]  # fmt: skip
    m = resolve.match(name, pool, view=snap.view)
    if m.winner is None or m.candidates[0].how not in ("exact", "starts"):
        return main
    runner.state.within = True
    return m.winner


def toward(e: MapElement, snap: MapResultBody, mem: Memory) -> Scroll:
    """A scroll that brings `e` toward the middle of the visible part. The page's units are learnt from how
    far the visible elements moved on the last scroll (an off-screen frame is clipped to the edge, so the
    target itself tells nothing until it shows)."""
    view = snap.view
    assert view is not None  # shown() is True without a view
    per: float = PX_PER_UNIT
    now = _anchors(snap)
    if mem.toward is not None and mem.toward[1] != 0:
        before, units = mem.toward
        moved = sorted(before[k] - y for k, y in now.items() if k in before)
        if moved and moved[len(moved) // 2] * units > 0:
            per = abs(moved[len(moved) // 2]) / abs(units)
    per = max(20.0, min(400.0, per))
    d = (e.y + e.h / 2) - (view.y + view.h / 2)
    if e.w <= 0 or e.h <= 0:  # clipped to the visible edge (its real place unknown): most of a page that way
        d = (0.8 * view.h) * (1 if e.y + e.h / 2 >= view.y + view.h / 2 else -1)
    units = max(1, min(15, round(abs(d) / per)))
    mem.toward = (now, units if d > 0 else -units)
    return Scroll(f"{e.role}:{e.label}", "down" if d > 0 else "up", units)


def _anchors(snap: MapResultBody) -> dict[tuple[str, str], int]:
    """Visible, uniquely labelled elements and their tops (to measure a scroll)."""
    seen: dict[tuple[str, str], list[int]] = {}
    for x in snap.elements:
        if x.label and resolve.shown(x, snap.view):
            seen.setdefault((x.role, x.label), []).append(x.y)
    return {k: ys[0] for k, ys in seen.items() if len(ys) == 1}


def remember(runner: Any, snap: MapResultBody, e: MapElement) -> None:
    if e.label:
        memory(str(runner.session.agent.id), snap).last = (e.role, e.label)

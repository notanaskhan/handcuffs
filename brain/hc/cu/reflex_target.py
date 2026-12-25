"""Reflex targets (docs/engine/plan.md § 10.3-10.4): a parsed reflex and a live map -> the one element to act
on, the action kind and its expected effect, or None (the planner's). Uses Lists for positions and extremes,
the Resolver for names, and the fast model only for an unclear choice among listed ids. Never acts.

List memory: per agent, app and site, the item keys seen in reading order across scrolls (items are matched
on their text, not the element), so "the first one" means the list's first item even when it is scrolled out
(the caller scrolls back to it).
"""

from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from hc.cu import hints
from hc.engine import extremes, lists, pick, resolve
from hc.engine.resolve import Reflex
from hc.wire.map import MapElement, MapResultBody

MEMORY_MAX: Final = 32
EXPECT_BY_ROLE: Final = {"AXLink": "page", "AXCheckBox": "control", "AXRadioButton": "control",
                         "AXSwitch": "control", "AXToggle": "control", "AXTab": "control",
                         "AXPopUpButton": "menu", "AXMenuButton": "menu", "AXComboBox": "menu"}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Plan:
    element: MapElement
    kind: str  # click | focus | type
    expected: str
    text: str | None
    why: str
    confidence: float | None = None  # the list's, for a position or an extreme


@dataclass(frozen=True, slots=True)
class Scroll:
    """The wanted item is above the visible part of its list: scroll up, then look again."""

    key: str


@dataclass
class Memory:
    keys: list[str]
    last: tuple[str, str] | None = None  # the last target's (role, label), for "that"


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
    if reflex.kind == "press" and reflex.name:
        m = resolve.match(reflex.name, snap.elements)
        e = m.winner or await _ask(runner, settings, said, snap, [(c.element, "page") for c in m.candidates])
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
        return Plan(e, "type", "text", reflex.text, "the named field" if reflex.name else "the focused field")
    if reflex.kind in ("press_item", "extreme"):
        return await _item(runner, settings, said, reflex, snap, mem)
    return None


async def _item(runner: Any, settings: Any, said: str, reflex: Reflex, snap: MapResultBody,
                mem: Memory) -> Plan | Scroll | None:  # fmt: skip
    found = lists.find(snap, advert=hints.words("lists", "advert"))
    if not found:
        return None
    top = found[0]
    if top.confidence <= 0.5 and len(found) > 1 and reflex.kind == "press_item" and reflex.index:
        options = []
        for n, f in enumerate(found[:2], start=1):
            at = resolve.item_index(reflex.index, len(f.real()))
            e = by_id(snap, f.real()[at].action) if at is not None else None
            if e is not None:
                options.append((e, f"list {n}, item {at + 1 if at is not None else 0}"))
        e = await _ask(runner, settings, said, snap, options)
        if e is None:
            return None
        return Plan(e, "click", expected(e), None, "the fast model chose the list", 0.5)
    items = top.real()
    if reflex.kind == "extreme":
        item, why = extremes.pick(reflex.extreme or "", items)
        e = by_id(snap, item.action) if item is not None else None
        return Plan(e, "click", expected(e), None, why, top.confidence) if e is not None else None
    mem.keys = merge(mem.keys, [i.key for i in items])
    index = reflex.index or 1
    if index > 0 and index <= len(mem.keys):
        wanted = mem.keys[index - 1]
        visible = [i.key for i in items]
        if wanted not in visible:
            first = mem.keys.index(visible[0]) if visible and visible[0] in mem.keys else 0
            return Scroll(wanted) if index - 1 < first else None
        item = items[visible.index(wanted)]
    else:
        at = resolve.item_index(index, len(items))
        if at is None:
            return None
        item = items[at]
    e = by_id(snap, item.action)
    if e is None:
        return None
    return Plan(e, "click", expected(e), None, f"item {item.index}: {item.why}", top.confidence)


def remember(runner: Any, snap: MapResultBody, e: MapElement) -> None:
    if e.label:
        memory(str(runner.session.agent.id), snap).last = (e.role, e.label)

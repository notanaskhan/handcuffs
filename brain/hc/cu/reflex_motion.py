"""Release 3 reflexes (docs/engine/plan.md § 5 R3.3): hover menus and drags on the live map, no planner call.

- "hover over Products": the named element (pass B with plain hits: a menu trigger is often a plain text)
  gets a gated `hover` map action that expects a menu;
- "open the Products menu and click Pricing": that hover (a menu already open reads no effect: fine), then a
  fresh map searched for the item, and the
  item pressed as its own gated `click` (the client's § 10.5 re-checks: the pressed element is the judged
  one, the same role, label and secure flag, and it answers at the point). An item that was already on the
  map before the hover counts only when no new one has the name (the opened menu's item wins);
- "drag Alpha onto Delta": one map searched for both names, the source and the drop target resolved (a drop
  target is never the source, never a field), then one gated `drag` (judged on where it lands).
The first step that isn't `confirmed` hands over to the planner, except an unconfirmed effectful step, which
stops (§ 9). Nothing here reads or logs page text beyond the map lines the Resolver matches.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Final

from hc.core.action import Verb
from hc.cu import map_run, reflex_target, unchanged
from hc.engine import resolve
from hc.session.task_loop import Finish
from hc.wire.map import MapElement, MapResultBody

KINDS: Final = frozenset({"hover", "hover_menu", "drag"})
OPENED: Final = "The menu is open."
DRAGGED: Final = "Dragged it."
Look = Callable[..., Awaitable[MapResultBody | None]]


def targetable(e: MapElement) -> bool:
    """Something a hover or a drag may name: labelled, enabled, never a field or a secure element."""
    return bool(e.label) and e.enabled and not e.sensitive and not resolve.typeable(e)


def named(name: str, snap: MapResultBody, *, besides: MapElement | None = None) -> MapElement | None:
    """The one element `name` names (exact > starts > contains > close, a clear winner only), shown."""
    m = resolve.match(name, snap.elements, view=snap.view,
                      accept=lambda e: targetable(e) and (besides is None or e.id != besides.id))  # fmt: skip
    e = m.winner
    return e if e is not None and resolve.shown(e, snap.view) else None


async def run(runner: Any, reflex: Any, trace: Any, look: Look) -> Finish | None:
    if reflex.kind == "drag":
        return await _drag(runner, reflex, trace, look)
    snap = await look(runner, text=reflex.name, plain=True)
    if snap is None or reflex.name is None:
        trace.end = "no_map"
        return None
    trigger = named(reflex.name, snap)
    if trigger is None:
        trace.end = "no_target"
        return None
    # a menu already open under the pointer (an earlier hover) changes nothing: its item is still looked for
    got = await _step(runner, snap, trigger, "hover", "menu", trace, quiet_ok=reflex.kind == "hover_menu")
    if got is not None:
        return got if isinstance(got, Finish) else None
    if reflex.kind == "hover":
        trace.end = "done"
        return Finish(Verb.DONE, OPENED)
    before = {(e.role, e.label) for e in snap.elements}
    menu = await look(runner, text=reflex.text)
    item = _item(reflex.text or "", menu, before) if menu is not None else None
    if menu is None or item is None:
        trace.end = "no_item"
        return None
    got = await _step(runner, menu, item, "click", reflex_target.expected(item), trace)
    if got is not None:
        return got if isinstance(got, Finish) else None
    trace.end = "done"
    reflex_target.remember(runner, menu, item)
    return Finish(Verb.DONE, "Done.")


def _item(name: str, snap: MapResultBody, before: set[tuple[str, str | None]]) -> MapElement | None:
    """The menu item: a pressable element named `name`, preferring one the hover brought."""
    fresh = [e for e in snap.elements if (e.role, e.label) not in before]
    for pool in (fresh, snap.elements):
        m = resolve.match(name, pool, view=snap.view)
        if m.winner is not None and resolve.shown(m.winner, snap.view):
            return m.winner
    return None


async def _drag(runner: Any, reflex: Any, trace: Any, look: Look) -> Finish | None:
    if not reflex.name or not reflex.text:
        trace.end = "no_target"
        return None
    snap = await look(runner, text=reflex.name, plain=True, also=reflex.text)
    if snap is None:
        trace.end = "no_map"
        return None
    source = named(reflex.name, snap)
    drop = named(reflex.text, snap, besides=source) if source is not None else None
    if source is None or drop is None:
        trace.end = "no_target"
        return None
    got = await _step(runner, snap, source, "drag", "any", trace, drop=drop)
    if got is not None:
        return got if isinstance(got, Finish) else None
    trace.end = "done"
    return Finish(Verb.DONE, DRAGGED)


async def _step(runner: Any, snap: MapResultBody, e: MapElement, kind: str, expected: str, trace: Any,
                drop: MapElement | None = None, quiet_ok: bool = False) -> Finish | bool | None:  # fmt: skip
    """One gated map action: None when confirmed (or, with `quiet_ok`, when it changed nothing); a Finish that
    ends the task (refused, or an unconfirmed effectful step); False when the planner should take over."""
    got = await map_run._act(runner, f"reflex_{runner.state.steps + 1}", None, snap, e, kind, expected, None,
                             drop=drop)  # fmt: skip
    outcome = getattr(runner.last_sent, "map", None)
    trace.outcome = outcome.outcome if outcome is not None else None
    if got.text == unchanged.UNSURE:
        trace.end = "unsure_effectful"
        return Finish(Verb.FAIL, unchanged.UNSURE)
    if got.is_error and runner.last_sent is None:  # denied, declined or held: that answer ends the task
        trace.end = "refused"
        return Finish(Verb.FAIL, got.text)
    done = outcome is not None and outcome.outcome == "confirmed"
    if done or (quiet_ok and outcome is not None and outcome.outcome == "no_effect"):
        return None
    trace.end = "handed_over"
    return False

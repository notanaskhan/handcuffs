"""2026-12-26 (launch test): a simple compound runs as its reflexes in order (hc.engine.chain), with no
planner call.

- An opening part ("go to <host>") is the same one step the early clause builds from the words
  (hc.cu.early_clause.quick_batch: `open_url` to the host's front page, gated), then a wait for that site's
  map.
- Every other part is one reflex (hc.cu.reflex.one) on the page as it is then; before each part after the
  first, the map is waited for (a press that opened a page may still be loading).
- A part that ends the task other than done (refused, unsure) ends it there. A part that hands over (nothing
  clear to act on, no effect) gives the planner the whole request, with a note of the parts already done (in
  the user's words, never page text) so it goes on from there.
"""

import asyncio
from typing import Any, Final

from hc.core.action import Verb
from hc.cu import early_clause
from hc.cu.calls import Runner, capture
from hc.engine.resolve import Reflex
from hc.session.task_loop import Finish
from hc.wire.map import MapResultBody

READY_LOOKS: Final = 12
READY_GAP_S: Final = 0.25
NOTE_HEAD: Final = ("Before this screenshot I already did these parts of the request myself, in order (the "
                    "screenshot shows the screen now). Don't repeat them; go on with the rest:")  # fmt: skip


def done_line(r: Reflex) -> str:
    """What a finished part did, from the user's words only."""
    if r.kind == "open":
        return f"opened {r.name}"
    if r.kind == "extreme":
        return f"pressed the {(r.extreme or '').replace('_', ' ')} item of the list"
    if r.kind == "press_item":
        return f"pressed item {r.index} of the list" if (r.index or 0) > 0 else "pressed the last item"
    if r.kind in ("set", "choose"):
        return f'set "{r.name}" to "{r.text}"'
    if r.kind == "that":
        return "pressed it again"
    return f'pressed "{r.name}"'


async def run(session: Any, task: str, io: Any, settings: Any, client: Any, state: Any,
              parts: tuple[Reflex, ...], one: Any, *, diag: Any = None, run: str = "",
              vision_spend: Any = None) -> Finish | None:  # fmt: skip
    done: list[Reflex] = []
    last: Finish | None = None
    skip = False
    for n, part in enumerate(parts):
        if session.stopped:
            return None
        if skip:  # the item's own "Add to basket" was the press this part names
            skip = False
            continue
        if part.kind == "open":
            if not await open_site(session, io, settings, client, state, part):
                _hand_over(state, done)
                return None
            done.append(part)
            continue
        if n > 0 and not await page_ready(session, io, settings, client, state):
            _hand_over(state, done)
            return None
        state.within = False
        got: Finish | None = await one(session, task, part, io, settings, client, state, diag=diag,
                                       run=run, vision_spend=vision_spend)  # fmt: skip
        if got is None:
            _hand_over(state, done)
            return None
        if got.verb is not Verb.DONE:
            return got
        done.append(part)
        last = got
        skip = part.kind in ("press_item", "extreme") and state.within
    return last if last is not None else Finish(Verb.DONE, "Done.")


def _hand_over(state: Any, done: list[Reflex]) -> None:
    if done:
        state.ran_note = "\n".join([NOTE_HEAD, *(f"- {done_line(r)}" for r in done)])


async def open_site(session: Any, io: Any, settings: Any, client: Any, state: Any, part: Reflex) -> bool:
    """The opening step to the host's front page, then its map; False when it didn't run or never showed."""
    batch = early_clause.quick_batch(part.name or "", part.name)
    if batch is None:
        return False
    runner = _runner(session, io, settings, client, state)
    shot, _ = await capture(client, state)
    if shot is None:
        return False
    got = await runner.run(batch[0])
    if got.is_error:
        return False
    return await page_ready(session, io, settings, client, state, site=part.name)


async def page_ready(session: Any, io: Any, settings: Any, client: Any, state: Any, *,
                 site: str | None = None) -> bool:  # fmt: skip
    """The front page's map is readable (and on `site`, when given) within READY_LOOKS looks."""
    from hc.cu import reflex  # the reflex's own gated look (it imports this module)

    runner = _runner(session, io, settings, client, state)
    for _ in range(READY_LOOKS):
        snap: MapResultBody | None = await reflex.look(runner)
        if snap is not None and (site is None or _on(snap.site, site)):
            return True
        if session.stopped:
            return False
        await asyncio.sleep(READY_GAP_S)
    return False


def _on(seen: str | None, site: str) -> bool:
    if seen is None:
        return False
    want = site.casefold().removeprefix("www.")
    return seen == want or seen.removeprefix("www.") == want or seen.endswith("." + want)


def _runner(session: Any, io: Any, settings: Any, client: Any, state: Any) -> Runner:
    from hc.core.ids import TurnId

    return Runner(session, io, client, state, TurnId.new(), cap=settings.max_steps)


__all__ = ["done_line", "run"]

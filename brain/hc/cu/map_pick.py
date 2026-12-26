"""2026-12-26 (launch test): the planner's `pick` tool. The engine's list abilities (hc.engine.lists, items,
sweep, extremes, through hc.cu.reflex_target) choose one item of the page's main list by its place or by a
value, reading the whole list (scrolling down and back as needed, every scroll a gated step); the answer is
the item's element id in the latest map, or with `open: true` the item pressed at once (hc.cu.map_run, the
same gate and checks as `press`). The model never reads prices off screenshots or scrolls to compare.

Page text in the answer is fenced; errors are fixed text, never input echoed back.
"""

from typing import Any, Final

from hc.cu import map_run, reflex, reflex_target
from hc.engine.resolve import Reflex
from hc.observe.fence import fence
from hc.providers.computer_use import CuResult

PLACES: Final = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1}
EXTREMES: Final = ("cheapest", "priciest", "earliest", "latest", "shortest", "longest", "best_rated",
                   "worst_rated")  # fmt: skip
WHICH: Final = [*PLACES, "nth", *EXTREMES]
TRIES: Final = reflex.SCROLLS + 3
NO_LIST: Final = ("No list with that item was found on this page (or two lists fit equally); use map and the "
                  "screenshot.")  # fmt: skip
NO_MAP: Final = "Error: the page's map couldn't be read; use the screenshot."
BAD: Final = "Error: which is one of " + ", ".join(WHICH) + "; nth needs n (1-based, negative from the end)."


def wanted(data: dict[str, Any]) -> Reflex | None:
    which, n = data.get("which"), data.get("n")
    if which in PLACES:
        return Reflex("press_item", index=PLACES[which])
    if which == "nth" and type(n) is int and n != 0 and -50 <= n <= 200:
        return Reflex("press_item", index=n)
    if which in EXTREMES:
        return Reflex("extreme", extreme=which)
    return None


def said(r: Reflex) -> str:
    """The words the fast model hears when two lists fit about equally (fixed, from the tool input)."""
    if r.kind == "extreme":
        return f"the {(r.extreme or '').replace('_', ' ')} one"
    return f"item number {r.index}" if (r.index or 0) > 0 else "the last one"


async def run(runner: Any, tool_id: str, toolset: str | None, data: dict[str, Any]) -> CuResult:
    want = wanted(data)
    if want is None:
        return CuResult(tool_id, toolset, text=BAD, is_error=True)
    runner.sweep = None  # this pick's own sweep over the whole list
    settings = getattr(runner, "settings", None)
    snap = await reflex.look(runner)
    for _ in range(TRIES):
        if snap is None:
            return CuResult(tool_id, toolset, text=NO_MAP, is_error=True)
        plan = await reflex_target.choose(runner, settings, said(want), want, snap)
        if isinstance(plan, reflex_target.Scroll):
            if not await reflex.scroll_up(runner, plan.direction, plan.amount):
                return CuResult(tool_id, toolset, text="Error: the list couldn't be scrolled.", is_error=True)
            snap = await reflex.look(runner)
            continue
        if plan is None:
            return CuResult(tool_id, toolset, text=NO_LIST)
        snap = plan.snap or snap
        runner.state.map = snap  # the id belongs to this map (press checks it against the latest)
        runner.state.picked = (snap.map_version, plan.element.id)  # its press is remembered as a pick
        line = fence("screen", map_run._line(plan.element), tag=runner.session.tag)
        if data.get("open") is True:
            got: CuResult = await map_run._act(runner, tool_id, toolset, snap, plan.element, "click",
                                               plan.expected, None)  # fmt: skip
            head = "Picked and pressed this item"
            return CuResult(tool_id, toolset, text=f"{head} ({plan.why}):\n{line}\n{got.text}",
                            is_error=got.is_error)  # fmt: skip
        return CuResult(
            tool_id,
            toolset,
            text=(f"Picked this item ({plan.why}); press it by its id (expect {plan.expected}):\n{line}"),
        )
    return CuResult(tool_id, toolset, text=NO_LIST)


__all__ = ["WHICH", "run", "wanted"]

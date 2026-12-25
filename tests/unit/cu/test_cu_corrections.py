"""Release 2 item 3: corrections ("no, the second one", "instead, the cheapest"), "back", and "instead"
replacing the running task. The resolver reads the correction; the reflex runs it on the current map, going
back first when the corrected press opened another page."""

import dataclasses
from typing import Any

import pytest

from hc.cu import reflex_back, reflex_target
from hc.engine import resolve
from hc.session.follow_ups import carry, replaces, said
from unit.cu.cu_support import FakeCu, play, rig
from unit.cu.test_cu_reflex import outcome, page


def labels(run: Any) -> list[str]:
    out = []
    for m in run.link.of("input"):
        if m.body.member == "map_act":
            out.append(f"press:{m.body.args.map.judged.label}")
        else:
            out.append(f"{m.body.member}:{m.body.args.text}")
    return out


async def go(task: str, effect: str = "address", inputs: list[Any] | None = None) -> tuple[Any, FakeCu]:
    provider = FakeCu()
    run = rig(provider, inputs=inputs or [("done", None, outcome(effect=effect))])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    await play(run, task)
    return run, provider


@pytest.fixture(autouse=True)
def fresh() -> None:
    reflex_target._memory.clear()
    reflex_back._last.clear()


@pytest.mark.parametrize(("said_", "kind", "index", "extreme"), [
    ("no, the second one", "press_item", 2, None),
    ("not that one, the third", "press_item", 3, None),
    ("sorry, I meant the last one", "press_item", -1, None),
    ("instead, the cheapest", "extreme", None, "cheapest"),
    ("the cheapest instead", "extreme", None, "cheapest"),
])  # fmt: skip
def test_the_resolver_reads_a_correction(said_: str, kind: str, index: int | None,
                                         extreme: str | None) -> None:  # fmt: skip
    got = resolve.heard(said_)
    assert got is not None and got.correction and (got.kind, got.index, got.extreme) == (kind, index, extreme)


@pytest.mark.parametrize("said_", ["no", "no thanks", "no, don't send it", "instead",
                                   "no, search for cats and then open the first"])  # fmt: skip
def test_a_bare_or_compound_correction_is_the_planners(said_: str) -> None:
    assert resolve.heard(said_) is None


def test_a_carried_follow_up_is_read_by_its_own_words() -> None:
    text = carry(["no, the second one"], "select the first option", "Done.")
    assert said(text) == "no, the second one" and said("click Continue") == "click Continue"
    assert replaces("instead, the cheapest") and replaces("the cheapest one instead")
    assert not replaces("install it")


@pytest.mark.asyncio
async def test_back_is_a_gated_browser_back_with_no_planner_call() -> None:
    run, provider = await go("go back")
    assert provider.sent == []
    assert labels(run) == ["key:cmd+left"]
    assert run.code == 0


@pytest.mark.asyncio
async def test_back_that_changes_nothing_hands_over_to_the_planner() -> None:
    run, provider = await go("back", inputs=[("done", None, None, False)])
    assert labels(run) == ["key:cmd+left"] and len(provider.sent) == 1


@pytest.mark.asyncio
async def test_a_correction_after_a_press_that_opened_a_page_goes_back_then_presses_the_second() -> None:
    first, _ = await go("select the first option", effect="address")
    assert labels(first) == ["press:Select"]
    text = carry(["no, the second one"], "select the first option", "Done.")
    run, provider = await go(text, inputs=[("done", None), ("done", None, outcome())])
    assert provider.sent == []
    assert labels(run) == ["key:cmd+left", "press:Select"]
    second = next(m for m in run.link.of("input") if m.body.member == "map_act")
    firsts = next(m for m in first.link.of("input") if m.body.member == "map_act")
    assert second.body.args.map.element_id != firsts.body.args.map.element_id  # another card's Select


@pytest.mark.asyncio
async def test_a_correction_after_a_press_that_stayed_on_the_page_runs_on_the_current_map() -> None:
    await go("select the first option", effect="control")
    run, provider = await go("instead, the cheapest", inputs=[("done", None, outcome())])
    assert provider.sent == [] and labels(run) == ["press:Select"]


@pytest.mark.asyncio
async def test_a_correction_that_cannot_get_back_to_the_page_hands_over() -> None:
    await go("select the first option", effect="address")
    agent, last = next(iter(reflex_back._last.items()))
    reflex_back._last[agent] = dataclasses.replace(last, title="Another page")  # back never shows it
    run, provider = await go("no, the second one", inputs=[("done", None)])
    assert labels(run)[0] == "key:cmd+left" and len(provider.sent) == 1  # the planner took over

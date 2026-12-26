"""2026-12-26 launch test: "no, the second one" after the PLANNER opened the first result. The correction
refers to the list the last pick came from: the reflex goes back until that page is in front (title / site),
then presses the second item; when it can't get back, the planner gets the request with a note."""

from typing import Any

import pytest

from hc.cu import reflex_back, reflex_target
from unit.cu.cu_support import FakeCu, call, play, rig
from unit.cu.test_cu_reflex import outcome, page

pytestmark = pytest.mark.asyncio

RESULTS = ("www.youtube.com", "YouTube")  # the page the planner clicked on (cu_support's screen context)
OPENED = ("shedd.example", "Eight facts about octopuses")


@pytest.fixture(autouse=True)
def fresh() -> None:
    reflex_target._memory.clear()
    reflex_back._last.clear()


def tool(name: str, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}_1", "name": name, "input": data}


def labels(run: Any) -> list[str]:
    out = []
    for m in run.link.of("input"):
        out.append(f"press:{m.body.args.map.judged.label}" if m.body.member == "map_act" else
                   f"{m.body.member}:{m.body.args.text}")  # fmt: skip
    return out


def pages_after_backs(run: Any, *pages: tuple[str, str]) -> None:
    """Each posted back (key) shows the next page."""
    sent, left = run.link.send, list(pages)

    async def send(message: Any) -> None:
        await sent(message)
        if message.type == "input" and message.body.member == "key" and left:
            run.link.map_page = left.pop(0)

    run.link.send = send
    assert run.link.sender is not None
    run.link.sender._send = send


async def correct(start: tuple[str, str], *backs: tuple[str, str], turns: tuple[Any, ...] = (),
                  inputs: list[Any] | None = None) -> tuple[Any, FakeCu, Any]:  # fmt: skip
    provider = FakeCu(*turns)
    run = rig(provider, inputs=inputs or [("done", None)] * len(backs) + [("done", None, outcome())])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    run.link.map_page = start
    pages_after_backs(run, *backs)
    await play(run, "no, the second one")
    return run, provider, b


async def planner_clicked() -> None:
    first = rig(FakeCu((call("left_click", coordinate=[640, 400]),), "Opened the first result."))
    await play(first, "Google octopus facts and open the first result")
    assert [m.body.member for m in first.link.of("input")] == ["left_click"]


async def test_after_a_planner_click_the_correction_goes_back_then_presses_the_second() -> None:
    await planner_clicked()
    run, provider, b = await correct(OPENED, RESULTS)
    assert provider.sent == []  # no planner call
    assert labels(run) == ["key:cmd+left", "press:Select"]
    second = [e for e in b.elements if e.label == "Select"][1]
    assert run.link.of("input")[-1].body.args.map.element_id == second.id


async def test_it_backs_again_past_a_page_in_between() -> None:
    await planner_clicked()
    run, provider, _ = await correct(OPENED, ("shedd.example", "Visit us"), RESULTS)
    assert provider.sent == [] and labels(run) == ["key:cmd+left", "key:cmd+left", "press:Select"]


async def test_on_the_list_page_already_it_presses_with_no_back() -> None:
    await planner_clicked()
    run, provider, _ = await correct(RESULTS)
    assert provider.sent == [] and labels(run) == ["press:Select"]


async def test_when_it_cannot_get_back_the_planner_gets_a_note() -> None:
    await planner_clicked()
    run, provider, _ = await correct(OPENED, inputs=[("done", None)], turns=("stop",))
    assert labels(run)[0] == "key:cmd+left" and len(provider.sent) == 1
    assert "couldn't get back to the page that list was on" in (provider.sent[0].text or "")


async def test_typing_after_the_click_forgets_it() -> None:
    first = rig(FakeCu((call("left_click", coordinate=[640, 400]), call("type", 2, text="cats")), "Typed."))
    await play(first, "search for cats")
    assert reflex_back._last == {}


async def test_after_a_planner_map_press_of_a_link_the_correction_goes_back() -> None:
    first = rig(FakeCu((tool("map"),), (tool("press", element_id=1, expect="page"),), "Opened it."),
                inputs=[("done", None, outcome())])  # fmt: skip
    b = page()
    first.link.map_elements, first.link.map_groups, first.link.map_texts = b.elements, b.groups, b.texts
    first.link.map_page = RESULTS
    await play(first, "Google octopus facts and open the first result")
    assert labels(first) == ["press:Home"]  # a link that opened a page: remembered
    run, provider, _ = await correct(OPENED, RESULTS)
    assert provider.sent == [] and labels(run) == ["key:cmd+left", "press:Select"]


async def test_after_a_planner_pick_the_correction_goes_back() -> None:
    b = page()
    first = rig(FakeCu((tool("pick", which="first", open=True),), "Opened it."),
                inputs=[("done", None, outcome())])  # fmt: skip
    first.link.map_elements, first.link.map_groups, first.link.map_texts = b.elements, b.groups, b.texts
    first.link.map_page = RESULTS
    await play(first, "Google octopus facts and open the first result")
    assert labels(first) == ["press:Select"]  # a button, but the item pick chose
    run, provider, _ = await correct(OPENED, RESULTS)
    assert provider.sent == [] and labels(run) == ["key:cmd+left", "press:Select"]

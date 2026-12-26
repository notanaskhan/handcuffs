"""2026-12-26 launch test: the planner's `pick` tool. The engine's lists choose an item by place or value
(reading the whole list), the answer is its id in the latest map, and `open: true` presses it through the
same gate as `press`."""

from typing import Any

import pytest

from hc.cu import map_pick, reflex_back, reflex_target
from hc.cu.prompt import SYSTEM
from hc.providers.map_tools import PICKS, SCHEMAS
from unit.cu.cu_support import FakeCu, play, rig
from unit.cu.test_cu_reflex import outcome, page
from unit.engine.maps import MapBuilder, article

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def fresh() -> None:
    reflex_target._memory.clear()
    reflex_back._last.clear()


def tool(name: str, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}_1", "name": name, "input": data}


async def go(b: MapBuilder, *turns: Any, inputs: list[Any] | None = None) -> tuple[Any, FakeCu]:
    provider = FakeCu(*turns)
    run = rig(provider, inputs=inputs or [("done", None, outcome())])
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    await play(run)
    return run, provider


async def test_the_schema_offers_the_engines_places_and_values() -> None:
    (schema,) = [s for s in SCHEMAS if s["name"] == "pick"]
    assert schema["input_schema"]["properties"]["which"]["enum"] == PICKS == map_pick.WHICH
    assert "`pick`" in SYSTEM and "instead of scrolling and reading the list yourself" in SYSTEM


async def test_pick_the_cheapest_answers_its_id_and_press_acts_on_it() -> None:
    b = page()
    cheapest = [e for e in b.elements if e.label == "Select"][1].id  # $310
    run, provider = await go(b, (tool("pick", which="cheapest"),),
                             (tool("press", element_id=cheapest, expect="any"),), "done")  # fmt: skip
    answer = provider.sent[1].results[0].text or ""
    assert f"#{cheapest} button" in answer and "the price of 4 items" in answer
    assert run.session.tag in answer  # the label is fenced page text
    (sent,) = run.link.of("input")
    assert sent.body.member == "map_act" and sent.body.args.map.element_id == cheapest


async def test_pick_with_open_presses_the_item_at_once() -> None:
    b = page()
    second = [e for e in b.elements if e.label == "Select"][1].id
    run, provider = await go(b, (tool("pick", which="nth", n=2, open=True),), "done")
    (sent,) = run.link.of("input")
    assert sent.body.args.map.element_id == second
    assert "Picked and pressed this item" in (provider.sent[1].results[0].text or "")
    assert "Done: the address changed" in (provider.sent[1].results[0].text or "")


async def test_no_list_says_so_and_presses_nothing() -> None:
    b = MapBuilder()
    article(b)
    run, provider = await go(b, (tool("pick", which="first", open=True),), "done")
    assert run.link.of("input") == []
    assert (provider.sent[1].results[0].text or "").startswith("No list with that item")


@pytest.mark.parametrize("data", [{"which": "nth"}, {"which": "nth", "n": 0}, {"which": "biggest"}, {}])
async def test_a_bad_pick_is_an_error(data: dict[str, Any]) -> None:
    run, provider = await go(page(), (tool("pick", **data),), "done")
    got = provider.sent[1].results[0]
    assert got.is_error and run.link.of("input") == []

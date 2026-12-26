"""2026-12-26 launch test: a simple compound ("add the cheapest to the basket") runs as its reflexes in order
with no planner call (hc.engine.chain, hc.cu.reflex_chain); a part that hands over gives the planner the
request with a note of what already ran."""

from typing import Any

import pytest

from hc.cu import reflex_back, reflex_target
from hc.engine.chain import chain
from unit.cu.cu_support import FakeCu, play, rig
from unit.cu.test_cu_reflex import outcome, page
from unit.engine.maps import MapBuilder


@pytest.fixture(autouse=True)
def fresh() -> None:
    reflex_target._memory.clear()
    reflex_back._last.clear()


@pytest.mark.parametrize(("said", "kinds"), [
    ("add the cheapest to basket", [("extreme", "cheapest"), ("press", "add to basket")]),
    ("add the cheapest one to my basket", [("extreme", "cheapest"), ("press", "add to basket")]),
    ("open the cheapest and add it to the basket", [("extreme", "cheapest"), ("press", "add to basket")]),
    ("Go to books.toscrape.com, find the cheapest book on the first page, open it and add it to the basket",
     [("open", "books.toscrape.com"), ("extreme", "cheapest"), ("press", "add to basket")]),
    ("click the first result then click Sign in", [("press_item", 1), ("press", "Sign in")]),
    ("open the second one and click Add to cart", [("press_item", 2), ("press", "Add to cart")]),
])  # fmt: skip
def test_a_simple_compound_is_its_reflexes(said: str, kinds: list[tuple[str, Any]]) -> None:
    got = chain(said)
    assert got is not None
    assert [(r.kind, r.extreme or r.index or r.name) for r in got] == kinds


@pytest.mark.parametrize("said", [
    "click Continue",  # one part: the reflex itself
    "Google octopus facts and open the first result",  # a search is the planner's
    "search for cats and open the first",
    "no, the second one and click Next",  # a correction never chains
    "open the first one and tell me what it says",
    "add milk to my shopping list",  # not a list item
    "click A, click B, click C, click D and click E",  # too many parts
])  # fmt: skip
def test_anything_else_is_the_planners(said: str) -> None:
    assert chain(said) is None


def product() -> MapBuilder:
    b = MapBuilder()
    b.element("AXHeading", "A book", 100, 200, 400, 40, group=None, press=False)
    b.element("AXButton", "Add to basket", 100, 400, 160, 40, group=None)
    return b


def labels(run: Any) -> list[str]:
    out = []
    for m in run.link.of("input"):
        out.append(f"press:{m.body.args.map.judged.label}" if m.body.member == "map_act" else m.body.member)
    return out


def switch_after_first_press(run: Any, after: MapBuilder) -> None:
    sent = run.link.send

    async def send(message: Any) -> None:
        await sent(message)
        if message.type == "input" and message.body.member == "map_act":
            run.link.map_elements, run.link.map_groups, run.link.map_texts = after.elements, after.groups, []

    run.link.send = send
    assert run.link.sender is not None
    run.link.sender._send = send  # the ActSender writes inputs through the link


@pytest.mark.asyncio
async def test_add_the_cheapest_to_the_basket_presses_the_cheapest_then_add_to_basket() -> None:
    provider = FakeCu()
    run = rig(provider, inputs=[("done", None, outcome()), ("done", None, outcome(effect="layout"))])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    switch_after_first_press(run, product())
    await play(run, "add the cheapest to the basket")
    assert provider.sent == []  # no planner call
    assert labels(run) == ["press:Select", "press:Add to basket"]
    first = run.link.of("input")[0].body.args.map.element_id
    assert first == [e for e in b.elements if e.label == "Select"][1].id  # $310
    assert run.code == 0


@pytest.mark.asyncio
async def test_go_to_a_site_first_opens_its_front_page() -> None:
    provider = FakeCu()
    run = rig(provider, inputs=[("done", None), ("done", None, outcome()), ("done", None, outcome())])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    await play(run, "go to example.test, open the first option and click Continue")
    assert provider.sent == []
    assert labels(run) == ["open_url", "press:Select", "press:Continue"]
    assert run.link.of("input")[0].body.args.text == "https://example.test/"


@pytest.mark.asyncio
async def test_a_part_that_hands_over_tells_the_planner_what_already_ran() -> None:
    provider = FakeCu("stop")
    run = rig(provider, inputs=[("done", None, outcome()), ("done", None, outcome("no_effect", "none"))])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    await play(run, "open the second option and click Continue")
    assert labels(run)[:2] == ["press:Select", "press:Continue"]
    assert len(provider.sent) == 1
    first = provider.sent[0].text or ""
    assert (
        "already did these parts of the request myself" in first and "- pressed item 2 of the list" in first
    )
    assert "Task: open the second option and click Continue" in first


@pytest.mark.asyncio
async def test_an_item_with_its_own_add_to_basket_is_added_from_the_list() -> None:
    from unit.engine.maps import cards

    b = MapBuilder()
    selects = cards(b)
    for n, sid in enumerate(selects):  # each card also has its own "Add to basket"
        card = next(e for e in b.elements if e.id == sid).group
        b.element("AXButton", "Add to basket", 700, 260 + 140 * n, 140, 30, group=card)
    provider = FakeCu()
    run = rig(provider, inputs=[("done", None, outcome(effect="control"))])
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    await play(run, "add the cheapest to the basket")
    assert provider.sent == [] and labels(run) == ["press:Add to basket"]
    pressed = run.link.of("input")[0].body.args.map.element_id
    second_card = next(e for e in b.elements if e.id == selects[1]).group  # $310
    assert next(e for e in b.elements if e.id == pressed).group == second_card

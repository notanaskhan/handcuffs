"""v1.25 live map tools in the computer-use loop: `map` (a fenced element list), `press` / `type_into` by id
through the real gate (send, spend and password rules unchanged) and the ticketed `input` member `map_act`."""

from typing import Any

import pytest

from hc.wire.map import MapElement, MapOutcome, MapTimings
from unit.cu.cu_support import FakeCu, facts, play, rig

pytestmark = pytest.mark.asyncio


def el(i: int, role: str, label: str | None, **kw: Any) -> MapElement:
    base: dict[str, Any] = {"id": i, "role": role, "label": label, "inferred": False, "x": 100,
                            "y": 100 + 40 * i, "w": 200, "h": 30, "enabled": True, "focused": False,
                            "selected": None, "press": True, "sensitive": False, "window": 0,
                            "group": None}  # fmt: skip
    return MapElement(**(base | kw))


def tool(name: str, n: int = 1, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}_{n}", "name": name, "input": data}


def outcome(result: str = "confirmed", effect: str = "address") -> MapOutcome:
    return MapOutcome(outcome=result, effect_seen=effect, route_used="click",  # type: ignore[arg-type]
                      timings=MapTimings(find_ms=1, check_ms=50, act_ms=31, verify_ms=200))  # fmt: skip


PAGE = [el(1, "AXLink", "First result"), el(2, "AXButton", "Continue"), el(3, "AXTextField", "Search"),
        el(4, "AXSecureTextField", "Password", sensitive=True, press=False), el(5, "AXButton", "Send"),
        el(6, "AXButton", "Pay $25.00 now")]  # fmt: skip


async def run_with(*turns: Any, inputs: list[Any] | None = None, hits: list[Any] | None = None) -> Any:
    provider = FakeCu(*turns)
    run = rig(provider, inputs=inputs, hits=hits)
    run.link.map_elements = PAGE
    await play(run)
    return run, provider


async def test_map_lists_fenced_elements_and_press_acts_by_id_with_a_ticket() -> None:
    run, provider = await run_with((tool("map"),), (tool("press", element_id=2, expect="page"),), "done",
                                   inputs=[("done", None, outcome())])  # fmt: skip
    listing = provider.sent[1].results[0].text or ""
    assert '#2 button "Continue"' in listing and "#4 secure text field" in listing and "password" in listing
    assert run.session.tag in listing  # page text is fenced
    (sent,) = run.link.of("input")
    assert sent.body.member == "map_act" and sent.body.args.point is None
    assert sent.body.args.map.element_id == 2 and sent.body.args.map.map_version == 3
    assert sent.body.args.map.judged.label == "Continue" and sent.body.args.map.expected == "page"
    assert sent.body.app.bundle_id == "com.apple.Safari" and sent.body.app.pid == 4242
    assert "Done: the address changed" in (provider.sent[2].results[0].text or "")


async def test_a_send_class_button_is_held_for_the_users_ok() -> None:
    run, provider = await run_with((tool("map"),), (tool("press", element_id=5, expect="any"),), "stop")
    assert run.link.of("input") == []
    result = provider.sent[2].results[0]
    assert result.is_error and "OK" in (result.text or "")


async def test_a_spend_button_is_held_for_the_users_ok() -> None:
    run, provider = await run_with((tool("map"),), (tool("press", element_id=6, expect="page"),), "stop")
    assert run.link.of("input") == []
    assert "user's OK" in (provider.sent[2].results[0].text or "")


async def test_typing_into_a_password_field_is_denied() -> None:
    run, provider = await run_with((tool("map"),), (tool("type_into", element_id=4, text="hunter2"),), "stop")
    assert run.link.of("input") == []
    assert provider.sent[2].results[0].is_error


async def test_type_into_then_return_goes_through_the_gate_on_the_real_focus() -> None:
    typed = MapOutcome(outcome="confirmed", effect_seen="text", route_used="type",
                       timings=MapTimings(find_ms=1, check_ms=0, act_ms=40, verify_ms=100))  # fmt: skip
    search_box = facts("AXTextField", "Search")
    search_box = search_box.model_copy(update={"in_search": True})
    run, provider = await run_with(
        (tool("map"),),
        (tool("type_into", element_id=3, text="lo-fi music", submit=True),),
        "done",
        inputs=[("done", None, typed), ("done", None)],
        hits=[search_box],
    )
    sent = run.link.of("input")
    assert [m.body.member for m in sent] == ["map_act", "key"]
    assert sent[0].body.args.text == "lo-fi music" and sent[0].body.args.map.kind == "type"
    assert sent[1].body.args.text == "return"
    assert "Then pressed Return" in (provider.sent[2].results[0].text or "")


async def test_no_effect_and_unknown_ids_are_said_plainly() -> None:
    run, provider = await run_with(
        (tool("map"),),
        (tool("press", element_id=1, expect="page"), tool("press", 2, element_id=99, expect="any")),
        "stop",
        inputs=[("done", None, outcome("no_effect", "none"))],
    )
    results = provider.sent[2].results
    assert "No effect" in (results[0].text or "")
    assert len(run.link.of("input")) == 1


async def test_press_before_any_map_is_refused() -> None:
    run, provider = await run_with((tool("press", element_id=2, expect="page"),), "stop")
    assert run.link.of("input") == [] and "call map first" in (provider.sent[1].results[0].text or "")


async def test_a_blocked_map_act_is_explained() -> None:
    _, provider = await run_with((tool("map"),), (tool("press", element_id=2, expect="page"),), "stop",
                                   inputs=[("refused", "covered")])  # fmt: skip
    assert "covers that element" in (provider.sent[2].results[0].text or "")

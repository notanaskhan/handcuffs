"""v1.25 live map tools in the computer-use loop: `map` (a fenced element list), `press` / `type_into` by id
through the real gate (send, spend and password rules unchanged) and the ticketed `input` member `map_act`."""

from typing import Any

import pytest

from hc.wire.map import MapElement, MapOutcome, MapTimings
from unit.cu.cu_support import FakeCu, call, facts, play, rig

pytestmark = pytest.mark.asyncio


def el(i: int, role: str, label: str | None, **kw: Any) -> MapElement:
    base: dict[str, Any] = {"id": i, "role": role, "subrole": None, "label": label, "near": None,
                            "inferred": False, "x": 100,
                            "y": 100 + 40 * i, "w": 200, "h": 30, "enabled": True, "focused": False,
                            "selected": None, "press": True, "sensitive": False, "window": 0,
                            "group": None, "keys": None, "menu": False, "in_frame": False}  # fmt: skip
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


async def test_no_effect_after_an_effectful_press_is_never_a_try_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security review H1: a step the gate judged a send / spend / delete that the verifier saw no change for
    may still have gone out: the model is told it may have been sent, never to try another way."""
    from hc.cu import unchanged

    monkeypatch.setattr(unchanged, "effectful", lambda decision: True)
    run, provider = await run_with((tool("map"),), (tool("press", element_id=2, expect="any"),), "stop",
                                   inputs=[("done", None, outcome("no_effect", "none"))])  # fmt: skip
    assert len(run.link.of("input")) == 1
    assert len(provider.sent) == 2  # the task stops: no model turn to "try another way"
    assert any(unchanged.UNSURE in line for line in run.out + run.printed)


async def test_a_final_button_beside_a_price_asks_exactly_as_on_the_vision_path() -> None:
    """Security review H4 (F188's money rule): "Confirm" whose nearest named ancestor reads $49.99."""
    confirm = [el(1, "AXButton", "Confirm", near="Order total $49.99")]
    provider = FakeCu((tool("map"),), (tool("press", element_id=1, expect="page"),), "stop")
    run = rig(provider)
    run.link.map_elements = confirm
    await play(run)
    vision = FakeCu((call("left_click", coordinate=[5, 5]),), "stop")
    seen = await play(rig(vision, hits=[facts("AXButton", "Confirm", near="Order total $49.99")]))
    assert run.link.of("input") == [] and seen.link.of("input") == []
    assert "user's OK" in (provider.sent[2].results[0].text or "")
    assert "user's OK" in (vision.sent[1].results[0].text or "")


async def test_an_inferred_label_is_near_text_not_a_name() -> None:
    from hc.cu.map_view import target_info

    info = target_info(el(1, "AXLink", "Pay $25.00", inferred=True))
    assert info.label is None and info.near == "Pay $25.00"
    _, provider = await run_with((tool("map"),), (tool("press", element_id=7, expect="page"),), "stop")
    assert provider.sent[2].results[0].is_error  # id 7 isn't on the page: nothing is pressed


class _Overlay:
    def __init__(self) -> None:
        from hc.act.overlay_state import OverlayState

        self.state, self.shown = OverlayState(), []  # type: ignore[var-annotated]

    async def notice(self, agent: str, notice: str | None) -> bool:
        self.shown.append(notice)
        self.state.noticed(agent, notice)
        return True


def _runner(overlay: Any) -> Any:
    from types import SimpleNamespace

    agent = SimpleNamespace(id="agent_1", name="Housefly")
    return SimpleNamespace(session=SimpleNamespace(acts=SimpleNamespace(overlay=overlay), agent=agent))


async def test_a_slow_page_shows_the_waiting_label_then_the_step_label_again() -> None:
    import asyncio

    from hc.cu.map_run import waiting

    overlay = _Overlay()
    overlay.state.noticed("agent_1", "Housefly · Clicking")

    async def slow() -> str:
        await asyncio.sleep(0.05)
        return "answer"

    assert await waiting(_runner(overlay), slow(), after_s=0.01) == "answer"
    assert overlay.shown == ["Housefly · Waiting for the page", "Housefly · Clicking"]
    fast = _Overlay()

    async def quick() -> str:
        return "answer"

    assert await waiting(_runner(fast), quick(), after_s=0.5) == "answer"
    assert fast.shown == []  # a page that came at once never shows it
    assert await waiting(_runner(None), quick()) == "answer"  # no overlay (a test rig, the CLI)


async def test_a_slider_set_to_money_is_held_for_the_users_ok() -> None:
    # security review MEDIUM (v1.29): the slider's value is the item the money rules read
    provider = FakeCu((tool("map"),), (tool("choose", element_id=7, value="$500"),), "stop")
    run = rig(provider)
    run.link.map_elements = [*PAGE, el(7, "AXSlider", "Tip")]
    await play(run)
    assert run.link.of("input") == []
    assert "user's OK" in (provider.sent[2].results[0].text or "")
    plain = FakeCu((tool("map"),), (tool("choose", element_id=7, value="30%"),), "done")
    ok = rig(plain, inputs=[("done", None, outcome(effect="control"))])
    ok.link.map_elements = [*PAGE, el(7, "AXSlider", "Volume")]
    await play(ok)
    (sent,) = ok.link.of("input")
    assert sent.body.args.map.kind == "slide" and sent.body.args.text == "30%"


async def test_menu_commands_show_their_menu_and_shortcut() -> None:
    from hc.cu.map_run import _line

    line = _line(el(4, "AXMenuItem", "New Window", near="File", keys="cmd+n", menu=True, w=0, h=0))
    assert line == '#4 menu item "New Window" in menu "File" (shortcut cmd+n)'
    assert _line(el(5, "AXButton", "New")) == '#5 button "New"'


async def test_effectful_menu_commands_never_show_their_shortcut() -> None:
    from hc.cu.map_run import _line

    for label in ("Quit Notes", "Delete Note", "Send", "Close Window", "Log Out", "Empty Trash"):
        line = _line(el(4, "AXMenuItem", label, near="File", keys="cmd+q", menu=True, w=0, h=0))
        assert "shortcut" not in line, label
    assert "shortcut cmd+d" in _line(el(5, "AXMenuItem", "Duplicate", keys="cmd+d", menu=True))


async def test_type_into_at_end_appends_through_the_gate_without_replacing() -> None:
    """2026-12-26 launch test (appending failed 5/5): `at_end` is the v1.32 `append` map action, judged as
    typing at the end; `new_line` only in a text area."""
    typed = MapOutcome(outcome="confirmed", effect_seen="text", route_used="type",
                       timings=MapTimings(find_ms=1, check_ms=0, act_ms=40, verify_ms=100))  # fmt: skip
    appended = tool("type_into", element_id=3, text=" more", at_end=True)
    run, provider = await run_with((tool("map"),), (appended,), "done", inputs=[("done", None, typed)])
    (sent,) = run.link.of("input")
    assert sent.body.args.map.kind == "append" and sent.body.args.text == " more"
    assert "the field shows the text" in (provider.sent[2].results[0].text or "")
    run, provider = await run_with(
        (tool("map"),), (tool("type_into", element_id=3, text="x", at_end=True, new_line=True),), "stop"
    )
    assert run.link.of("input") == []
    assert "new_line works in a text area" in (provider.sent[2].results[0].text or "")

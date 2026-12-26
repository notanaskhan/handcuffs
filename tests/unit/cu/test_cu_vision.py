"""Release 3 (plan § 5 R3.2-3, § 10.7): the vision route of a reflex and the hover / drag / slider reflexes,
end to end through the gate, the ticketed input and the fake client."""

import json
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.cu import reflex, reflex_target
from hc.cu.calls import State
from hc.cu.client import CuClient
from hc.cu.loop import _begin
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuImage, CuTurn, CuUsage
from hc.session.run_once import RunSettings, TurnIO
from hc.telemetry.steps_log import StepsLog
from hc.wire.map import MapOutcome, MapTimings
from unit.cu.cu_support import FakeCu, facts, play, rig
from unit.engine.maps import MapBuilder, cards, nav

pytestmark = pytest.mark.asyncio


class VisionCu(FakeCu):
    """A computer-use provider whose point request answers `reply` (or raises)."""

    def __init__(self, reply: Any, *turns: Any) -> None:
        super().__init__(*turns)
        self.reply, self.asked = reply, []  # type: Any, list[tuple[str, str, CuImage]]

    async def point(self, system: str, text: str, image: CuImage) -> CuTurn:
        self.asked.append((system, text, image))
        if isinstance(self.reply, Exception):
            raise self.reply
        return CuTurn(calls=(), text=json.dumps(self.reply),
                      usage=CuUsage(input_tokens=900, output_tokens=20), model_ms=700)  # fmt: skip


def outcome(result: str = "confirmed", effect: str = "dialog", route: str = "click") -> MapOutcome:
    return MapOutcome(outcome=result, effect_seen=effect, route_used=route,  # type: ignore[arg-type]
                      timings=MapTimings(find_ms=1, check_ms=50, act_ms=31, verify_ms=200))  # fmt: skip


def page() -> MapBuilder:
    b = MapBuilder()
    nav(b)
    cards(b)
    return b


POINT = {"x": 640, "y": 400, "confidence": 0.9, "found": True}


async def go(task: str, b: MapBuilder, provider: FakeCu, *, hits: list[Any] | None = None,
             inputs: list[Any] | None = None, queue: list[MapBuilder] = ()) -> Any:  # type: ignore[assignment]  # fmt: skip
    reflex_target._memory.clear()
    run = rig(provider, hits=hits, inputs=inputs)
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    run.link.map_queue = [(q.elements, q.groups, q.texts) for q in queue]
    await play(run, task)
    return run


async def test_an_unlabelled_canvas_target_is_found_by_vision_and_clicked_through_the_gate() -> None:
    provider = VisionCu(POINT)
    canvas = facts("AXImage", None)
    run = await go("click the Launch button", page(), provider, hits=[canvas, canvas],
                   inputs=[("done", None, None, True)])  # fmt: skip
    assert provider.sent == []  # no planner turn
    ((_, text, image),) = provider.asked
    assert "TRANSCRIPT" in text and image.media_type == "image/jpeg"
    zooms = [m for m in run.link.of("screen") if m.body.purpose == "zoom"]
    assert len(zooms) == 2 and (zooms[0].body.region.x0, zooms[0].body.region.y0) == (0, 80)  # + still check
    clicks = [m for m in run.link.of("input") if m.body.member == "left_click"]
    assert len(clicks) == 1 and (clicks[0].body.args.point.x, clicks[0].body.args.point.y) == (640, 441)
    assert [(h.body.point.x, h.body.point.y) for h in run.link.of("hit_test")] == [(640, 441), (640, 441)]
    assert any("vision: cost" in line for line in run.out)  # its own cost line


async def test_a_point_on_a_differently_named_control_is_never_clicked() -> None:
    provider = VisionCu(POINT, "I couldn't find it.")
    run = await go("click the Launch button", page(), provider, hits=[facts("AXButton", "Delete account")])
    assert run.link.of("input") == [] and len(provider.asked) == 1
    assert len(provider.sent) == 1  # the planner's turn


@pytest.mark.parametrize("reply", [
    {"x": 640, "y": 400, "confidence": 0.3, "found": True},
    {"x": 0, "y": 0, "confidence": 0, "found": False},
    ProviderError("down"),
])  # fmt: skip
async def test_no_sure_point_hands_over_with_nothing_clicked(reply: Any) -> None:
    provider = VisionCu(reply, "I couldn't find it.")
    run = await go("click the Launch button", page(), provider)
    assert run.link.of("input") == [] and run.link.of("hit_test") == []
    assert len(provider.sent) == 1


async def test_a_click_that_changed_nothing_hands_over() -> None:
    provider = VisionCu(POINT, "Nothing there.")
    canvas = facts("AXImage", None)
    run = await go("click the Launch button", page(), provider, hits=[canvas, canvas],
                   inputs=[("done", None, None, False)])  # fmt: skip
    assert len([m for m in run.link.of("input") if m.body.member == "left_click"]) == 1
    assert len(provider.sent) == 1  # the same crop came back: no effect seen, the planner's
    first = provider.sent[0].text or ""  # seam review M(d): the planner hears it was pressed already
    assert "already pressed this once at the point" in first and "no visible effect" in first
    assert "Launch" in first.split("already pressed", 1)[1]


async def test_a_late_redraw_is_seen_by_looking_again_not_by_a_fixed_wait() -> None:
    """Engine R3 item 4: the crop is looked at again until its pixels change (here on the second look)."""
    reflex_target._memory.clear()
    provider = VisionCu(POINT)
    canvas = facts("AXImage", None)
    run = rig(provider, hits=[canvas, canvas], inputs=[("done", None, None, False)])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    send = run.link.send

    async def redraws(message: Any) -> None:
        if message.type == "screen" and run.link.screens >= 4:  # turn shot, crop, still check, first look
            run.link.image = "BBBB"
        await send(message)

    run.link.send = redraws  # type: ignore[method-assign]
    await play(run, "click the Launch button")
    zooms = [m for m in run.link.of("screen") if m.body.purpose == "zoom"]
    assert len(zooms) == 4 and provider.sent == []  # two before the click, two after; no planner turn


async def test_open_a_hover_menu_then_press_its_item() -> None:
    b = page()
    b.element("AXStaticText", "Products", 300, 90, 60, 18, group=None, press=False)
    menu = page()
    menu.element("AXStaticText", "Products", 300, 90, 60, 18, group=None, press=False)
    menu.element("AXLink", "Pricing", 300, 120, 100, 30, group=None)
    run = await go("open the Products menu and click Pricing", b, FakeCu(), queue=[b, menu],
                   inputs=[("done", None, outcome()), ("done", None, outcome(effect="address"))])  # fmt: skip
    acts = [m.body.args.map for m in run.link.of("input")]
    assert [(a.kind, a.judged.label, a.expected) for a in acts] == [
        ("hover", "Products", "menu"),
        ("click", "Pricing", "page"),
    ]
    assert run.link.map_maps[0].plain is True and run.link.map_maps[0].text == "Products"


async def test_drag_one_item_onto_another_judges_where_it_lands() -> None:
    b = page()
    b.element("AXStaticText", "Alpha task", 600, 300, 80, 20, group=None, press=False)
    b.element("AXStaticText", "Delta task", 600, 400, 80, 20, group=None, press=False)
    run = await go("drag Alpha task onto Delta task", b, FakeCu(),
                   inputs=[("done", None, outcome(effect="layout", route="drag"))])  # fmt: skip
    (m,) = run.link.of("input")
    a = m.body.args.map
    assert a.kind == "drag" and a.judged.label == "Alpha task" and a.drop is not None
    assert a.drop.judged.label == "Delta task"
    assert run.link.map_maps[0].also == "Delta task" and run.link.map_maps[0].plain is True


async def test_a_slider_is_set_by_its_value() -> None:
    b = page()
    b.element("AXSlider", "Volume", 700, 600, 130, 16, group=None)
    run = await go("set the volume to 30%", b, FakeCu(),
                   inputs=[("done", None, outcome(effect="control", route="keys"))])  # fmt: skip
    (m,) = run.link.of("input")
    assert m.body.args.map.kind == "slide" and m.body.args.text == "30%"


async def test_a_menu_already_open_still_presses_its_item_and_a_failed_hover_hands_over() -> None:
    b = page()
    b.element("AXStaticText", "Products", 300, 90, 60, 18, group=None, press=False)
    b.element("AXLink", "Pricing", 300, 120, 100, 30, group=None)
    run = await go("open the Products menu and click Pricing", b, FakeCu(),
                   inputs=[("done", None, outcome("no_effect", "none")),
                           ("done", None, outcome(effect="address"))])  # fmt: skip
    assert [m.body.args.map.kind for m in run.link.of("input")] == ["hover", "click"]
    provider = FakeCu("Done.")
    unsure = [("done", None, outcome("uncertain", "focus"))]
    blocked = await go("hover over Products", b, provider, inputs=unsure)
    assert [m.body.args.map.kind for m in blocked.link.of("input")] == ["hover"] and len(provider.sent) == 1


async def test_the_reflex_record_keeps_closed_values(tmp_path: Any) -> None:
    provider = VisionCu(POINT)
    canvas = facts("AXImage", None)
    reflex_target._memory.clear()
    run = rig(provider, hits=[canvas, canvas], inputs=[("done", None, None, True)])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    log = StepsLog(tmp_path, FakeClock())
    settings = RunSettings(acting="vision", cu_provider=provider, loop=True, max_steps=30)
    io = TurnIO(send=run.link.send, inbox=run.link.inbox, lost=run.link.lost, clock=FakeClock(), timing=None,
                out=run.out.append, err=run.err.append, confirm=None)  # fmt: skip
    client = CuClient(run.link.send, run.link.inbox.cu, str(run.session.agent.id), FakeClock(), lambda: False)
    _begin(run.session)
    ended = await reflex.attempt(run.session, "click the Launch button", io, settings, client, State(),
                                 diag=log, run="0123456789abcdef")  # fmt: skip
    assert ended is not None and ended.text == "Done."
    lines = [json.loads(x) for p in tmp_path.rglob("*.jsonl") for x in p.read_text().splitlines()]
    (rec,) = [x for x in lines if x.get("kind") == "reflex"]
    assert rec["end"] == "done" and rec["outcome"] == "confirmed" and "vision_ms" in rec
    assert not any("Launch" in json.dumps(x) for x in lines)  # never the words or a label


@pytest.mark.parametrize("said", ["click the Buy now button", "click the Delete icon", "click Send",
                                  "click the $25 button"])  # fmt: skip
async def test_effectful_words_never_run_from_vision(said: str) -> None:
    # security review HIGH 2: an unlabelled point gives the gate nothing to read
    provider = VisionCu(POINT, "I'll look.")
    canvas = facts("AXImage", None)
    run = await go(said, page(), provider, hits=[canvas, canvas], inputs=[("done", None, None, True)])
    assert provider.asked == [] and run.link.of("input") == [] and len(provider.sent) == 1


async def test_several_named_candidates_are_never_left_to_vision() -> None:
    # security review HIGH 3: two "Launch" buttons with no clear winner: the planner's, not the model's guess
    b = page()
    b.element("AXButton", "Launch", 100, 600, 80, 30, group=None)
    b.element("AXButton", "Launch", 700, 600, 80, 30, group=None)
    provider = VisionCu(POINT, "Which one?")
    run = await go("click Launch", b, provider)
    assert provider.asked == [] and run.link.of("input") == []


async def test_the_second_hit_must_agree_too() -> None:
    # security review MEDIUM: the facts the gate judges are re-checked before the click
    provider = VisionCu(POINT, "Not there.")
    run = await go("click the Launch button", page(), provider,
                   hits=[facts("AXImage", None), facts("AXButton", "Delete account")])  # fmt: skip
    assert run.link.of("input") == [] and len(provider.sent) == 1

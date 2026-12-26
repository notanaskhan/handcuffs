"""Engine reflexes (plan § 10.4, § 10.7): a simple command on the current page runs on the live map with no
planner call, through the gate; anything unclear hands over to the planner loop."""

import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.cu import reflex_target
from hc.engine import sweep
from hc.telemetry import steps_log
from hc.telemetry.steps_log import StepsLog
from hc.wire.map import MapOutcome, MapTimings
from unit.cu.cu_support import FakeCu, play, rig
from unit.engine.maps import MapBuilder, article, cards, nav, shop, story_table

pytestmark = pytest.mark.asyncio


def outcome(result: str = "confirmed", effect: str = "address") -> MapOutcome:
    return MapOutcome(outcome=result, effect_seen=effect, route_used="click",  # type: ignore[arg-type]
                      timings=MapTimings(find_ms=1, check_ms=50, act_ms=31, verify_ms=200))  # fmt: skip


def page() -> MapBuilder:
    b = MapBuilder()
    nav(b)
    cards(b)
    b.element("AXButton", "Continue", 500, 900, 120, 40, group=None)
    return b


async def go(task: str, b: MapBuilder, *, inputs: list[Any] | None = None, turns: tuple[Any, ...] = (),
             queue: list[MapBuilder] = ()) -> Any:  # type: ignore[assignment]  # fmt: skip
    reflex_target._memory.clear()
    provider = FakeCu(*turns)
    run = rig(provider, inputs=inputs or [("done", None, outcome())])
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    run.link.map_queue = [(q.elements, q.groups, q.texts) for q in queue]
    await play(run, task)
    return run, provider


def pressed(run: Any) -> list[str | None]:
    return [m.body.args.map.judged.label for m in run.link.of("input") if m.body.member == "map_act"]


async def test_click_a_named_button_runs_without_the_planner() -> None:
    run, provider = await go("click Continue", page())
    assert provider.sent == []  # no planner call
    assert pressed(run) == ["Continue"]
    assert run.link.map_maps[0].lists is True and run.link.screens == 0
    assert run.link.of("input")[0].body.args.map.expected == "any"


async def test_the_first_option_presses_the_first_cards_select() -> None:
    b = page()
    run, provider = await go("select the first option", b)
    assert provider.sent == []
    (sent,) = run.link.of("input")
    first_select = next(e for e in b.elements if e.label == "Select")
    assert sent.body.args.map.element_id == first_select.id


async def test_the_cheapest_reads_the_prices() -> None:
    b = page()
    run, _ = await go("the cheapest", b)
    (sent,) = run.link.of("input")
    second_select = [e for e in b.elements if e.label == "Select"][1]
    assert sent.body.args.map.element_id == second_select.id  # $310


async def test_the_second_story_opens_its_title_not_the_byline() -> None:
    b = MapBuilder()
    titles = story_table(b)
    run, provider = await go("open the second one", b)
    assert provider.sent == [] and run.link.of("input")[0].body.args.map.element_id == titles[1]


async def test_the_cheapest_on_a_shop_page_reads_the_products_not_the_sidebar(
        monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(sweep, "WAIT_S", 0.0)
    b = MapBuilder()
    pictures = shop(b)
    run, _ = await go("the cheapest", b)
    # the product row reaches the bottom of the view: one scroll reads on (this fake page doesn't move: it
    # is looked at a few more times, still, then taken as the end of the page)
    assert [m.body.member for m in run.link.of("input")] == ["scroll", "map_act"]
    assert len(run.link.map_maps) == 2 + sweep.MIN_STILL
    assert run.link.of("input")[-1].body.args.map.element_id == pictures[3]  # £47.82
    assert run.link.of("input")[-1].body.args.map.map_version == 3


async def test_the_first_result_on_an_article_hands_over() -> None:
    b = MapBuilder()
    article(b)
    run, provider = await go("click the first result", b, turns=("done",))
    assert pressed(run) == [] and len(provider.sent) == 1


async def test_click_next_below_the_fold_scrolls_down_to_it_then_presses() -> None:
    before = page()
    before.element("AXLink", "Next →", 600, 1080, 80, 0, group=None)  # beyond: clipped to the bottom edge
    after = page()
    after.element("AXLink", "Next →", 600, 700, 80, 24, group=None)
    provider = FakeCu("stop")
    reflex_target._memory.clear()
    run = rig(provider, inputs=[("done", None), ("done", None, outcome())])
    run.link.map_queue = [(q.elements, q.groups, q.texts) for q in (before, after)]
    await play(run, "click Next")
    asked = run.link.map_maps[0]
    assert asked.text == "Next" and asked.beyond is True and asked.lists is True
    kinds = [m.body.member for m in run.link.of("input")]
    assert kinds == ["scroll", "map_act"] and provider.sent == []
    scroll = run.link.of("input")[0].body.args
    assert scroll.direction == "down" and 1 <= scroll.amount <= 15
    assert pressed(run) == ["Next →"]


async def test_a_stale_press_looks_again_once_and_presses() -> None:
    inputs = [("refused", "stale", None, None, "judged_gone_no_twin"), ("done", None, outcome())]
    run, provider = await go("click Continue", page(), inputs=inputs)
    assert pressed(run) == ["Continue", "Continue"] and provider.sent == []
    assert len(run.link.map_maps) == 2


async def test_no_effect_hands_over_to_the_planner() -> None:
    run, provider = await go("click Continue", page(), inputs=[("done", None, outcome("no_effect", "none"))],
                             turns=("stop",))  # fmt: skip
    assert len(provider.sent) == 1 and run.link.screens >= 1
    first = provider.sent[0].text or ""  # seam review M(d): the planner hears it already pressed Continue
    assert "already pressed this once on the page; it had no visible effect" in first
    note = first.split("already pressed", 1)[1]
    assert "AXButton Continue" in note and "UNTRUSTED SCREEN DATA" in note  # the label is fenced page text


async def test_an_uncertain_press_says_so_to_the_planner() -> None:
    _, provider = await go("click Continue", page(), inputs=[("done", None, outcome("uncertain", "none"))],
                           turns=("stop",))  # fmt: skip
    assert "the outcome was uncertain" in (provider.sent[0].text or "")


async def test_a_bigger_request_never_reads_the_map_first() -> None:
    run, provider = await go("Search YouTube for lo-fi music", page(), turns=("done",))
    assert run.link.map_maps == [] and len(provider.sent) == 1


async def test_an_unknown_name_hands_over() -> None:
    run, provider = await go("click Checkout now", page(), turns=("done",))
    assert pressed(run) == [] and len(provider.sent) == 1


async def test_a_consent_banner_over_the_target_is_rejected_first() -> None:
    b = page()
    g = b.group(0, 850, 1200, 150)
    b.text("We use cookies on this site.", 10, 860, 400, 20, group=g)
    b.element("AXButton", "Accept all", 900, 900, 120, 40, group=g)
    b.element("AXButton", "Reject all", 1040, 900, 120, 40, group=g)
    b.elements[-3:] = [*b.elements[-2:], b.elements[-3]]  # keep ids; order doesn't matter
    after = page()
    inputs = [("done", None, outcome("confirmed", "layout")), ("done", None, outcome())]
    run, provider = await go("click Continue", b, inputs=inputs, queue=[b, after])
    assert pressed(run) == ["Reject all", "Continue"] and provider.sent == []


async def test_the_first_one_scrolls_back_when_the_list_moved() -> None:
    first = page()
    run, _ = await go("select the first option", first)
    scrolled = MapBuilder()
    cards(
        scrolled,
        prices=("$385", "$510", "$99"),
        titles=("Evening flight", "Night flight", "Late flight"),
        first=2,
    )  # the same agent and site remember the list: Morning is above the visible part now
    provider = FakeCu("stop")
    again = rig(provider, inputs=[("done", None), ("done", None, outcome())])
    again.link.map_queue = [(scrolled.elements, scrolled.groups, scrolled.texts),
                            (first.elements, first.groups, first.texts)]  # fmt: skip
    assert again.session.agent.id == run.session.agent.id
    await play(again, "select the first option")
    kinds = [m.body.member for m in again.link.of("input")]
    assert kinds[0] == "scroll" and kinds[-1] == "map_act"
    morning = next(e for e in first.elements if e.label == "Select")
    assert again.link.of("input")[-1].body.args.map.element_id == morning.id


async def test_the_reflex_trace_goes_to_the_steps_log(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    log = StepsLog(tmp_path, FakeClock())
    monkeypatch.setattr(steps_log, "beside", lambda _timing: log)
    await go("the cheapest", page())
    log.close()
    files = [f for f in tmp_path.rglob("*") if f.is_file()]
    records = [json.loads(line) for f in files for line in f.read_text().splitlines()]
    (rec,) = [r for r in records if r["kind"] == "reflex"]
    assert rec["reflex"] == "extreme" and rec["end"] == "done" and rec["outcome"] == "confirmed"
    assert rec["confidence"] in ("high", "medium", "low") and "total_ms" in rec and "map_ms" in rec
    assert "Select" not in json.dumps(records) and "$310" not in json.dumps(records)
    assert any(r["kind"] == "cu_step" and r.get("map", {}).get("outcome") == "confirmed" for r in records)


def _banner_page(accept: str, *, text: str = "We use cookies on this site.") -> MapBuilder:
    b = page()
    g = b.group(0, 850, 1200, 150, subrole="AXApplicationDialog")
    b.text(text, 10, 860, 400, 20, group=g)
    b.element("AXButton", accept, 900, 900, 120, 40, group=g)
    return b


async def test_a_consent_accept_held_by_the_gate_is_not_posted() -> None:
    b = _banner_page("Accept")
    run, _ = await go("click Continue", b, turns=("stop",))
    assert "Accept" not in pressed(run)  # always_confirm.grant holds it; nothing is posted


async def test_a_held_or_declined_banner_press_ends_the_task() -> None:
    b = _banner_page("Accept")
    run, provider = await go("click Continue", b, inputs=[("done", None, outcome())], turns=("stop",))
    assert pressed(run) == [] and provider.sent == []  # never on to Continue, never to the planner


async def test_an_effectful_accept_in_a_privacy_modal_is_never_pressed() -> None:
    b = _banner_page("Accept and send", text="Your privacy matters. Share this with your team?")
    run, _ = await go("click Continue", b, turns=("stop",))
    assert "Accept and send" not in pressed(run)


async def test_an_uncertain_consent_press_ends_the_task() -> None:
    b = _banner_page("Reject all")
    inputs = [("done", None, outcome("uncertain", "layout")), ("done", None, outcome())]
    run, provider = await go("click Continue", b, inputs=inputs, queue=[b, page()], turns=("stop",))
    assert pressed(run) == ["Reject all"] and provider.sent == []  # no Continue, no planner hand-over
    assert "not sure" in " ".join(run.out + run.err + run.printed)


async def test_a_held_reflex_press_ends_with_the_gate_answer() -> None:
    b = page()
    b.element("AXButton", "Send", 500, 960, 120, 40, group=None)
    run, provider = await go("click Send", b, turns=("stop",))
    assert run.link.of("input") == [] and provider.sent == []  # not handed to the planner to ask again


async def test_scroll_units_are_learnt_from_how_far_the_page_moved() -> None:
    from hc.wire.map import MapView

    def snap(shift: int) -> Any:
        b = MapBuilder()
        b.view = MapView(x=0, y=100, w=1000, h=800)
        for i in range(5):
            b.element("AXLink", f"Anchor {i}", 100, 300 + 100 * i - shift, 80, 20, group=None)
        b.element("AXLink", "Next", 100, 900, 60, 0, group=None)  # clipped at the bottom
        return b.body()

    mem = reflex_target.Memory(keys=[])
    first = reflex_target.toward(snap(0).elements[-1], snap(0), mem)
    assert first.direction == "down" and first.amount == round(640 / reflex_target.PX_PER_UNIT)
    moved = snap(first.amount * 40)  # this page moves 40 pt per unit
    again = reflex_target.toward(moved.elements[-1], moved, mem)
    assert again.amount == 15  # 640 pt at 40 pt per unit, capped


async def test_the_cheapest_reads_past_the_visible_part_and_scrolls_back_to_the_winner() -> None:
    from unit.engine.test_sweep import VIEW_H, VIEW_Y, screen

    reflex_target._memory.clear()
    prices = ["$420", "$15", "$385", "$510", "$99", "$450", "$330", "$600"]
    shots = [screen(prices, o) for o in (0, 560, 600, 0)]  # down, down (the end of the page), back up
    run = rig(FakeCu("stop"), inputs=[("done", None)] * 3 + [("done", None, outcome())])
    run.link.map_view = {"x": 0, "y": VIEW_Y, "w": 1200, "h": VIEW_H}
    first = shots[0]
    run.link.map_elements, run.link.map_groups, run.link.map_texts = first.elements, first.groups, first.texts
    run.link.map_queue = [(s.elements, s.groups, s.texts) for s in shots]
    await play(run, "the cheapest")
    kinds = [m.body.member for m in run.link.of("input")]
    assert kinds[-1] == "map_act" and kinds.count("scroll") >= 2
    pressed_id = run.link.of("input")[-1].body.args.map.element_id
    last = shots[min(len(shots) - 1, len(run.link.map_maps) - 1)]
    flight = next(e for e in last.elements if e.label == "Flight 2")
    assert pressed_id in {e.id for e in last.elements if e.group == flight.group}  # the $15 card


def menus() -> MapBuilder:
    """v1.29: a native window's map with the menu bar listed (closed menus: empty frames)."""
    b = MapBuilder()
    b.element("AXButton", "New", 10, 10, 30, 30, group=None)
    b.element("AXMenuBarItem", "File", 40, 0, 40, 24, group=None, menu=True)
    b.element("AXMenuItem", "New Window", 0, 0, 0, 0, group=None, menu=True, near="File", keys="cmd+n")
    b.element("AXMenuItem", "Duplicate", 0, 0, 0, 0, group=None, menu=True, near="File", keys="cmd+shift+s")
    b.element("AXMenuBarItem", "Edit", 80, 0, 40, 24, group=None, menu=True)
    b.element("AXMenuItem", "Duplicate", 0, 0, 0, 0, group=None, menu=True, near="Edit")
    return b


async def test_a_menu_path_presses_that_menus_command_without_the_planner() -> None:
    b = menus()
    run, provider = await go("click Edit > Duplicate", b)
    assert provider.sent == [] and run.link.map_maps[0].menus is True
    (sent,) = run.link.of("input")
    assert sent.body.args.map.element_id == b.elements[5].id and sent.body.args.map.judged.near == "Edit"
    run, _ = await go("choose Duplicate from the File menu", menus())
    assert run.link.of("input")[0].body.args.map.element_id == b.elements[3].id


async def test_a_menu_path_with_no_such_command_is_the_planners() -> None:
    run, _ = await go("click View > Zoom", menus(), turns=("done",))
    assert [m for m in run.link.of("input") if m.body.member == "map_act"] == []

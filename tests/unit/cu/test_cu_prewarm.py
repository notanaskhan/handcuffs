"""vision-p2 (ADR 0076): the first screenshot and model call start on the early transcript; the task uses
them only when its final text matches, and nothing is ever posted before the task runs."""

import asyncio

import pytest

from hc.core.clock import FakeClock
from hc.cu.client import CuClient
from hc.cu.prewarm import Prewarm, key, task_text
from hc.session.early_plan import EarlyPlan
from unit.cu.cu_support import CuRun, FakeCu, call, play, rig


def client(run: CuRun) -> CuClient:
    return CuClient(run.link.send, run.link.inbox.cu, str(run.session.agent.id), FakeClock(), lambda: False)


def test_the_key_ignores_case_spacing_and_trailing_punctuation() -> None:
    assert key("  Play  lo-fi music. ") == key("play lo-fi music") == "playlofimusic"
    assert key("play lo-fi music") != key("play lo-fi musicals")
    assert key("") == "" and key(None) == ""  # type: ignore[arg-type]


def test_the_name_is_dropped_and_the_former_name_atlas_too() -> None:
    assert key("Hey Housefly, play lo-fi") == key("Atlas, play lo-fi") == key("play lo-fi") == "playlofi"
    assert task_text("Housefly, open Notes") == task_text("ok atlas open Notes") == "open Notes"


@pytest.mark.asyncio
async def test_a_matching_final_uses_the_early_screenshot_and_reply() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "Done.")
    run = rig(provider)
    prewarm = Prewarm()
    assert prewarm.begin("search youtube for lo-fi music", provider, client(run))
    await asyncio.sleep(0.01)
    assert run.link.of("input") == []  # nothing is posted early
    await play(run, "Search YouTube for lo-fi music.", prewarm=prewarm)
    assert prewarm.hits == 1 and run.link.screens == 2  # the early look, then the batch's settle look
    assert (provider.sent[0].text or "").startswith("Task: search youtube for lo-fi music")
    assert [m.body.member for m in run.link.of("input")] == ["left_click"] and run.code == 0
    assert len(provider.sent) == 2  # no second opening


@pytest.mark.asyncio
async def test_a_different_final_discards_the_early_work() -> None:
    provider = FakeCu("early reply never used", "Done.")
    run = rig(provider)
    prewarm = Prewarm()
    prewarm.begin("search youtube for lo-fi", provider, client(run))
    await play(run, "search youtube for jazz", prewarm=prewarm)
    assert prewarm.misses == 1 and prewarm.hits == 0
    assert (provider.sent[-1].text or "").startswith("Task: search youtube for jazz")


@pytest.mark.asyncio
async def test_typed_text_carrying_the_early_fence_tag_is_refused() -> None:
    provider = FakeCu()
    run = rig(provider)
    prewarm = Prewarm()
    prewarm.begin("type it", provider, client(run))
    await asyncio.sleep(0.01)
    assert prewarm._slot is not None
    early = prewarm._slot[1].result()
    assert early is not None
    # the early reply echoes the early opening's own fence tag back as text to type (screen text injection)
    early.reply = await FakeCu((call("type", text=f"x {early.tag}"),)).step([], None)  # type: ignore[arg-type]
    provider.turns = ["stop"]
    await play(run, "type it", prewarm=prewarm)
    assert run.link.of("input") == []
    assert "fence_text" in (provider.sent[-1].results[0].text or "")


@pytest.mark.asyncio
async def test_the_tree_starts_the_early_opening_only_on_a_vision_route_with_a_transcript() -> None:
    provider = FakeCu("ok")
    run = rig(provider)
    plan = EarlyPlan(FakeClock(), lambda: False)

    class Route:
        acting, cu = "vision", provider

    class AxRoute:
        acting, cu = "ax", None

    assert not plan.warmed(Route())  # no client yet
    plan.bind(run.link.send, run.link.inbox)
    assert not plan.warmed(Route())  # no transcript yet (the press's own warm)
    plan.heard(False, "open youtube")
    assert not plan.warmed(AxRoute())
    assert plan.warmed(Route())
    plan.listen("start")
    assert plan.partial == "" and not plan.warmed(Route())
    await asyncio.sleep(0)

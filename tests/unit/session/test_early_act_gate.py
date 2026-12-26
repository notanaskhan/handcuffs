"""ADR 0086 security pass (HIGH): partials are raw (Housefly's own voice, room sound, one word), so an early
ACTION starts only from the settle timer (never the relay's `warmed`), only on a settled partial of at least 3
real words with no hold or stop word, and never while Housefly speaks or within 1.5 s after (app channel
1.15)."""

import asyncio
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.session.early_plan import QUIET_AFTER_S, EarlyPlan, act_ok
from unit.cu.cu_support import FakeCu, rig

pytestmark = pytest.mark.asyncio
LAUNCH = {"type": "tool_use", "id": "toolu_launch_1", "name": "launch", "input": {"app": "Netflix"}}


class Route:
    acting = "vision"
    decisions = None

    def __init__(self, cu: Any) -> None:
        self.cu = cu


def rigged() -> tuple[EarlyPlan, list[Any], list[Any], FakeClock, Any]:
    provider = FakeCu(*[(LAUNCH,)] * 5)
    run = rig(provider)
    timers: list[Any] = []
    acted: list[Any] = []
    clock = FakeClock()
    plan = EarlyPlan(clock, lambda: False, later=lambda delay, cb: timers.append(cb))

    async def act(state: Any, client: Any, batch: Any, cancel: Any, decisions: Any) -> Any:
        acted.append(batch)
        return None

    plan.bind(run.link.send, run.link.inbox, act=act)
    plan._route = Route(provider)
    return plan, timers, acted, clock, run


async def settle(plan: EarlyPlan, timers: list[Any], text: str) -> None:
    plan.heard(False, text)
    if timers:
        timers.pop()()
    await asyncio.sleep(0.05)


async def test_three_settled_words_act_from_the_settle_timer() -> None:
    plan, timers, acted, _, _ = rigged()
    await settle(plan, timers, "open netflix please")
    assert len(acted) == 1


async def test_the_speech_pause_warm_never_acts() -> None:
    plan, _, acted, _, _ = rigged()
    plan.partial = "open netflix please"
    assert plan.warmed(plan._route)
    await asyncio.sleep(0.05)
    assert acted == [] and plan.prewarm._slot is not None  # the read-only opening still starts


@pytest.mark.parametrize("text", ["Netflix", "open netflix", "stop listening now", "don't open netflix",
                                  "wait open netflix", "no open netflix"])  # fmt: skip
async def test_short_or_held_partials_never_act(text: str) -> None:
    plan, timers, acted, _, _ = rigged()
    await settle(plan, timers, text)
    assert acted == [] and not act_ok(text)


async def test_never_while_atlas_speaks_or_just_after() -> None:
    plan, timers, acted, clock, _ = rigged()
    plan.spoke(True)
    await settle(plan, timers, "open netflix please")  # Housefly's own answer heard back
    assert acted == []
    plan.listen("start")
    plan.spoke(False)
    clock.advance(int(QUIET_AFTER_S * 1e9) - 1)
    await settle(plan, timers, "open the news")
    assert acted == []
    plan.listen("start")
    clock.advance(2)
    await settle(plan, timers, "open netflix now")
    assert len(acted) == 1


async def test_atlas_starting_to_speak_mid_run_stops_further_steps() -> None:
    plan, *_ = rigged()
    phase = plan.prewarm._phase
    plan.spoke(True)
    assert phase.cancelled


async def test_an_esc_cancels_an_early_run_between_steps() -> None:
    """Security pass M1: the cancel is checked before every step; the scope's hook runs at once."""
    from hc.cu import early_act

    halted: list[int] = []
    cancel = early_act.Cancel()
    cancel.on_cancel(lambda: halted.append(1))
    cancel.acting = True
    plan = EarlyPlan(FakeClock(), lambda: False)
    plan.prewarm._phase = cancel
    plan.listen("cancel")
    assert cancel.cancelled and halted == [1]

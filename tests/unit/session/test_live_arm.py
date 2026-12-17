"""F036: arm_live, the run's one arm site, and LiveRun, its disarm duty (docs/sprints/F036.md § 1.3-1.5,
Rev 2).

Fakes only: the F136 FakeClient and fake sleep; TapWatch fed by hand. Nothing here waits on real time.
"""

import asyncio
import threading
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.session import live_text, tap_watch
from hc.session.arming import ARM_RESULT_TIMEOUT_S, DISARM_SEND_TIMEOUT_S, ArmExchange
from hc.session.live import LiveState
from hc.session.live_arm import LiveRun, LiveVerdict, arm_live, refusal_text
from hc.session.stop import StopSwitch
from hc.session.tap_watch import TapWatch
from unit.session.arming_support import FakeClient, Peer, result
from unit.session.support import FakeAsyncClock, settle

pytestmark = pytest.mark.usefixtures("no_lost_tasks")


class Spans:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def span(self, **row: Any) -> None:
        self.rows.append(row)


class Rig:
    def __init__(self, tap_state: str = "ok") -> None:
        self.switch = StopSwitch()
        self.live = LiveState()
        self.tap = TapWatch(self.switch, live=self.live)
        self.tap.hello(["stop_tap"] if tap_state == "ok" else [])
        if tap_state == "unhealthy":
            self.tap.beat("unhealthy")
        self.sleeper = FakeAsyncClock()
        self.exchange = ArmExchange(
            clock=FakeClock(), sleep=self.sleeper.sleep, stopped=self.switch.is_stopped
        )
        self.client = FakeClient()
        self.spans = Spans()
        self.run = LiveRun(self.exchange, self.live, self.switch, self.client.send)
        self.run.install()

    async def arm(self, peer: Peer | None = None) -> LiveVerdict:
        return await arm_live(self.run, peer or Peer(), self.tap, clock=FakeClock(), timing=self.spans,
                              app="com.apple.Notes")  # fmt: skip

    def answer(self, status: str = "armed", reason: str | None = None) -> None:
        self.client.on_arm = lambda arm: self.exchange.deliver(result(arm.id, status, reason))

    async def drain(self) -> None:
        await settle()
        self.sleeper.advance(DISARM_SEND_TIMEOUT_S)
        await self.exchange.drain()


@pytest.mark.asyncio
async def test_armed_sets_live_and_tapwatch_reads_it() -> None:
    rig = Rig()
    rig.answer()
    assert await rig.arm() == LiveVerdict(True, None, None)
    assert rig.live.armed and len(rig.client.arms()) == 1
    assert [r["outcome"] for r in rig.spans.rows] == ["armed"]
    rig.tap.beat("unhealthy")  # TapWatch's live predicate is the LiveState: a bad tap stops the run
    assert rig.switch.stopped and rig.switch.source == "permission_lost"
    assert not rig.live.armed
    await rig.drain()
    assert rig.client.disarms() == ["stop"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "text"), [("absent", tap_watch.NO_TAP), ("unhealthy", tap_watch.TAP_UNHEALTHY)]
)
async def test_tap_refusal_sends_no_arm(state: str, text: str) -> None:
    rig = Rig(state)
    assert await rig.arm() == LiveVerdict(False, "stop_tap_unhealthy", text)
    assert rig.client.sent == [] and not rig.live.armed


@pytest.mark.asyncio
async def test_already_stopped_sends_nothing() -> None:
    rig = Rig()
    rig.switch.stop("signal")
    assert await rig.arm() == LiveVerdict(False, "stopped", None)
    assert rig.client.sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reason", "text"),
    [("stop_tap_unhealthy", tap_watch.TAP_UNHEALTHY), ("secure_input", live_text.LIVE_SECURE_INPUT),
     ("not_trusted", live_text.LIVE_NOT_TRUSTED), ("unavailable", live_text.LIVE_UNAVAILABLE)],
)  # fmt: skip
async def test_client_refusals_map_to_fixed_text(reason: str, text: str) -> None:
    rig = Rig()
    rig.answer("refused", reason)
    assert await rig.arm() == LiveVerdict(False, reason, text)
    assert not rig.live.armed and rig.client.disarms() == []


@pytest.mark.asyncio
async def test_client_stopped_without_brain_stop() -> None:
    """Rev 2 item 6: the client says `stopped` but our switch is clear: LIVE_UNAVAILABLE, rehearse."""
    rig = Rig()
    rig.answer("refused", "stopped")
    verdict = await rig.arm()
    assert verdict.text == live_text.LIVE_UNAVAILABLE and not verdict.armed and not rig.switch.stopped
    assert [r["outcome"] for r in rig.spans.rows] == ["refused"]


@pytest.mark.parametrize("reason", ["timeout", "send_failed"])
def test_no_answer_texts(reason: str) -> None:
    assert refusal_text(reason, stopped=False) == live_text.LIVE_NO_ANSWER


def test_unknown_reason_is_never_echoed() -> None:
    """Mutant (k): an unknown reason selects LIVE_UNAVAILABLE, never the reason text itself."""
    assert refusal_text("<script>evil", stopped=False) == live_text.LIVE_UNAVAILABLE
    assert refusal_text("secure_input", stopped=True) is None


@pytest.mark.asyncio
async def test_timeout_is_refused_with_no_answer_text_and_disarm_error() -> None:
    rig = Rig()
    task = asyncio.ensure_future(rig.arm())
    await settle()
    rig.sleeper.advance(ARM_RESULT_TIMEOUT_S)
    assert await task == LiveVerdict(False, "timeout", live_text.LIVE_NO_ANSWER)
    await rig.drain()
    assert rig.client.disarms() == ["error"]
    assert [r["outcome"] for r in rig.spans.rows] == ["timeout"]


@pytest.mark.asyncio
async def test_stop_during_arm_wait_returns_at_once_and_disarms() -> None:
    """F136 Rev 2 item 7: the stop hook calls ArmExchange.on_stop: no wait for the 1 s deadline."""
    rig = Rig()
    task = asyncio.ensure_future(rig.arm())
    await settle()
    assert rig.exchange.pending
    rig.switch.stop("gesture")
    await settle()
    assert task.done()  # the fake clock never moved
    assert await task == LiveVerdict(False, "stopped", None)
    await rig.drain()
    assert rig.client.disarms() == ["stop"] and not rig.live.armed
    assert [r["outcome"] for r in rig.spans.rows] == ["stopped"]


@pytest.mark.asyncio
async def test_stop_between_request_and_begin_never_arms() -> None:
    """F136 security review c: the answer is `armed`, but a stop landed as it came back."""
    rig = Rig()
    real = rig.exchange.request

    async def request(send: Any, peer: Any) -> Any:
        rig.answer()
        outcome = await real(send, peer)
        rig.switch.stop("button")  # after the exchange decided `armed`
        return outcome

    rig.exchange.request = request  # type: ignore[method-assign]
    assert await rig.arm() == LiveVerdict(False, "stopped", None)
    assert not rig.live.armed
    await rig.drain()
    assert rig.client.disarms() == ["stop"]


@pytest.mark.asyncio
async def test_tap_check_runs_right_after_arming() -> None:
    """Mutant (c): a tap that went bad during the wait (heartbeat recorded, not yet Live) ends Live at
    once."""
    rig = Rig()

    def arm_then_bad_tap(arm: Any) -> None:
        rig.tap.beat("unhealthy")  # while waiting: not Live yet, so only recorded
        rig.exchange.deliver(result(arm.id))

    rig.client.on_arm = arm_then_bad_tap
    verdict = await rig.arm()
    assert verdict.armed  # the client did arm …
    assert rig.switch.stopped and rig.switch.source == "permission_lost"  # … and the check ended it at once
    assert not rig.live.armed
    await rig.drain()
    assert rig.client.disarms() == ["stop"]


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["gesture", "button", "permission_lost", "signal", "peer_lost"])
async def test_every_stop_source_while_live_disarms_once_with_stop(source: str) -> None:
    rig = Rig()
    rig.answer()
    assert (await rig.arm()).armed
    rig.switch.stop(source)
    rig.switch.stop(source)  # a repeat is a no-op
    await rig.drain()
    assert rig.client.disarms() == ["stop"] and not rig.live.armed


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["quit", "error"])
async def test_finish_disarms_once(reason: str) -> None:
    """Mutant (d): the run's normal end (`quit`) and a failure (`error`) each owe a disarm."""
    rig = Rig()
    rig.answer()
    assert (await rig.arm()).armed
    rig.run.finish(reason)  # type: ignore[arg-type]
    rig.run.finish(reason)  # type: ignore[arg-type]
    rig.switch.stop("signal")  # a later stop owes nothing more
    await rig.drain()
    assert rig.client.disarms() == [reason]


@pytest.mark.asyncio
async def test_finish_without_live_sends_nothing() -> None:
    rig = Rig()
    rig.run.finish("quit")
    await rig.drain()
    assert rig.client.sent == []


@pytest.mark.asyncio
async def test_no_rearm_after_the_live_period_ended() -> None:
    rig = Rig()
    rig.answer()
    assert (await rig.arm()).armed
    rig.run.finish("quit")
    await rig.drain()
    verdict = await rig.arm()
    assert not verdict.armed and not rig.live.armed
    await rig.drain()


@pytest.mark.asyncio
async def test_stop_hook_runs_on_the_loop_thread_when_stopped_from_another() -> None:
    """Rev 2 item 9: StopSwitch.stop from another thread schedules the hooks on the loop's thread."""
    switch = StopSwitch()
    seen: list[int] = []
    switch.add_stop_hook(lambda: seen.append(threading.get_ident()))
    other = threading.Thread(target=lambda: switch.stop("signal"))
    other.start()
    other.join()
    assert seen == []  # not run on the stopping thread
    await asyncio.sleep(0)
    await settle()
    assert seen == [threading.get_ident()]


@pytest.mark.asyncio
async def test_a_hook_added_after_the_stop_runs_at_once_and_a_raising_hook_never_blocks() -> None:
    switch = StopSwitch()
    calls: list[str] = []

    def boom() -> None:
        raise RuntimeError("x")

    switch.add_stop_hook(boom)
    switch.add_stop_hook(lambda: calls.append("second"))
    assert switch.stop("button").first
    assert calls == ["second"]
    switch.add_stop_hook(lambda: calls.append("late"))
    assert calls == ["second", "late"]

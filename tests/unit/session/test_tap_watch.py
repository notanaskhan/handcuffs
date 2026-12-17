"""F035: the brain's mirror of the client's stop tap (contract "Brain", ADR 0020). Fakes only."""

import json
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.session.observe_once import Inbox
from hc.session.router import Router
from hc.session.stop import StopSwitch
from hc.session.tap_watch import NO_TAP, TAP_UNHEALTHY, TapWatch
from hc.wire.codec import Heartbeat, parse

pytestmark = pytest.mark.usefixtures("no_lost_tasks")


class Halt:
    """A registered Session stand-in: records the halt."""

    def __init__(self) -> None:
        self.halted = 0

    @property
    def agent(self) -> Any:
        return None

    @property
    def target(self) -> Any:
        return None

    def halt(self) -> None:
        self.halted += 1


def names_both(text: str | None) -> bool:
    return text is not None and "Input Monitoring" in text and "Accessibility" in text


def heartbeat(tap: str | None, agent: str = "agt_session") -> Heartbeat:
    message = parse(json.dumps({"agent": agent, "body": {"seq": 1, "tap": tap}, "id": "msg_beat0001",
                                "ts_ns": 1, "type": "heartbeat", "v": 1}))  # fmt: skip
    assert isinstance(message, Heartbeat)
    return message


# --- test step 1: no tap -> Live refused, naming both permissions -------------------------------------------


def test_before_any_hello_the_tap_is_absent_and_live_is_refused() -> None:
    watch = TapWatch(StopSwitch(), live=lambda: False)
    assert watch.state == "absent"
    assert names_both(watch.refusal())


def test_a_hello_without_stop_tap_refuses_live_naming_both_permissions() -> None:
    watch = TapWatch(StopSwitch(), live=lambda: False)
    watch.hello(frozenset())
    assert watch.refusal() == NO_TAP and names_both(NO_TAP)


def test_a_hello_with_stop_tap_allows_arming() -> None:
    watch = TapWatch(StopSwitch(), live=lambda: False)
    watch.hello(frozenset({"stop_tap", "ax"}))
    assert watch.state == "ok" and watch.refusal() is None


@pytest.mark.parametrize(
    ("tap", "text"), [("absent", NO_TAP), ("unhealthy", TAP_UNHEALTHY), (None, TAP_UNHEALTHY)]
)
def test_a_heartbeat_that_is_not_ok_refuses_again(tap: str | None, text: str) -> None:
    watch = TapWatch(StopSwitch(), live=lambda: False)
    watch.hello(frozenset({"stop_tap"}))
    watch.beat(tap)
    assert watch.refusal() == text and names_both(text)


def test_a_heartbeat_is_newer_than_the_hello() -> None:
    watch = TapWatch(StopSwitch(), live=lambda: False)
    watch.beat("unhealthy")
    watch.hello(frozenset({"stop_tap"}))
    assert watch.state == "unhealthy"


def test_texts_are_fixed_and_name_the_gesture() -> None:
    assert NO_TAP.startswith("hc: Live needs the stop gesture (Esc twice)")
    assert TAP_UNHEALTHY.startswith("hc: Live needs the stop gesture (Esc twice)")
    assert "quit and reopen" in NO_TAP
    assert "secure keyboard entry" in TAP_UNHEALTHY


# --- test step 3: while Live, a heartbeat that isn't ok stops everything -----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("tap", ["unhealthy", "absent", None])
async def test_live_and_a_bad_heartbeat_stops_with_permission_lost(tap: str | None) -> None:
    switch = StopSwitch()
    session = Halt()
    switch.register(session)  # type: ignore[arg-type]
    watch = TapWatch(switch, live=lambda: True)
    watch.hello(frozenset({"stop_tap"}))
    assert not switch.stopped
    watch.beat(tap)
    assert switch.stopped and switch.source == "permission_lost"
    assert session.halted == 1
    watch.beat("unhealthy")  # a repeat is a no-op
    assert session.halted == 1


@pytest.mark.asyncio
async def test_live_and_an_ok_heartbeat_does_not_stop() -> None:
    switch = StopSwitch()
    watch = TapWatch(switch, live=lambda: True)
    watch.hello(frozenset({"stop_tap"}))
    for _ in range(5):
        watch.beat("ok")
    assert not switch.stopped


@pytest.mark.asyncio
async def test_live_without_a_tap_at_hello_stops() -> None:
    switch = StopSwitch()
    watch = TapWatch(switch, live=lambda: True)
    watch.hello(frozenset())
    assert switch.stopped and switch.source == "permission_lost"


# --- test step 4: Rehearsal ignores tap health -------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("tap", ["unhealthy", "absent", None])
async def test_rehearsal_never_stops_on_tap_health(tap: str | None) -> None:
    switch = StopSwitch()
    watch = TapWatch(switch, live=lambda: False)
    watch.hello(frozenset())
    watch.beat(tap)
    watch.check()
    assert not switch.stopped


# --- the Router feeds heartbeats to the watch ---------------------------------------------------------------


def routed(live: bool) -> tuple[Router, StopSwitch, TapWatch]:
    switch = StopSwitch()
    watch = TapWatch(switch, live=lambda: live)
    watch.hello(frozenset({"stop_tap"}))
    return Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock(), tap=watch), switch, watch


@pytest.mark.asyncio
async def test_the_router_stops_on_an_unhealthy_heartbeat_while_live() -> None:
    router, switch, watch = routed(live=True)
    session = Halt()
    switch.register(session)  # type: ignore[arg-type]
    await router.handle(heartbeat("ok"))
    assert not switch.stopped
    await router.handle(heartbeat("unhealthy"))
    assert switch.stopped and switch.source == "permission_lost" and session.halted == 1
    assert watch.state == "unhealthy"


@pytest.mark.asyncio
async def test_the_router_only_records_in_rehearsal() -> None:
    router, switch, watch = routed(live=False)
    await router.handle(heartbeat("unhealthy"))
    assert watch.state == "unhealthy" and not switch.stopped


@pytest.mark.asyncio
async def test_a_router_without_a_watch_ignores_heartbeats() -> None:
    switch = StopSwitch()
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock())
    await router.handle(heartbeat("unhealthy"))
    assert not switch.stopped

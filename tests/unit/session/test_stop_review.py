"""F034 security review fixes: required stop wiring, halt order, a failing log, repeat stops, wire sources."""

import asyncio
import inspect
import json
from typing import Any

import pytest

from e2e.support import fixture
from hc.act.dispatcher import Dispatcher
from hc.cli.link import Link
from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.session import router as router_mod
from hc.session.observe_once import Inbox
from hc.session.router import Router
from hc.session.session import Session, build_session
from hc.session.stop import StopSwitch
from hc.wire.codec import Stop, parse
from unit.session.run_support import NOTES, Spans, new_session

pytestmark = pytest.mark.usefixtures("no_lost_tasks")


async def hang() -> None:
    await asyncio.Event().wait()


def stop_message(source: str = "gesture") -> Stop:
    message = parse(json.dumps(fixture(f"stop--{source.replace('_', '-')}")))
    assert isinstance(message, Stop)
    return message


class Rec:
    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, message: Any) -> None:
        self.sent.append(message)


# --- MEDIUM 1: the run's switch is required everywhere ------------------------------------------------------


@pytest.mark.parametrize(
    ("factory", "name"),
    [
        (Session, "stop"),
        (build_session, "stop"),
        (Link, "switch"),
        (Dispatcher, "stopped"),
        (Inbox, "stopped"),
    ],
)
@pytest.mark.asyncio
async def test_the_stop_wiring_has_no_default(factory: Any, name: str) -> None:
    param = inspect.signature(factory).parameters[name]
    assert param.default is inspect.Parameter.empty, f"{factory.__name__}({name}=...) must be required"


# --- MEDIUM 2: halt revokes first; each later step on its own -----------------------------------------------


class Issuer:
    def __init__(self) -> None:
        self.revoked = 0

    def revoke_on_stop(self) -> None:
        self.revoked += 1


@pytest.mark.asyncio
async def test_halt_revokes_even_when_releasing_the_claim_raises() -> None:
    issuer = Issuer()
    switch = StopSwitch()
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, tickets=issuer,  # type: ignore[arg-type]
                      stop=switch)  # fmt: skip
    session.claim_target()

    def broken() -> None:
        raise RuntimeError("claims broken")

    session.release_target = broken  # type: ignore[method-assign]
    cleared: list[int] = []
    real_clear = session.resolver.clear
    session.resolver.clear = lambda: (cleared.append(1), real_clear())[1]  # type: ignore[method-assign]
    switch.stop("button")
    assert issuer.revoked == 1 and session.stopped and not session.held and cleared == [1]


@pytest.mark.asyncio
async def test_halt_revokes_before_it_releases_the_claim_or_clears_the_view() -> None:
    """Call order (evaluator: the one surviving mutant): latch, then revoke, then release, then clear."""
    switch = StopSwitch()
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, stop=switch)
    assert session.claim_target() is None
    order: list[str] = []
    real_release, real_clear = session.release_claims, session.resolver.clear

    def revoke() -> None:
        order.append(f"revoke latched={session.stopped} held={session.holds_target()}")

    def release() -> None:
        order.append("release")
        real_release()

    def clear() -> None:
        order.append("clear")
        real_clear()

    session._dispatcher.revoke_tickets = revoke  # type: ignore[method-assign]
    session.release_claims = release  # type: ignore[method-assign]  # F193 D11: every claim of the task
    session.resolver.clear = clear  # type: ignore[method-assign]
    switch.stop("button")
    assert order == ["revoke latched=True held=True", "release", "clear"]


@pytest.mark.asyncio
async def test_halt_still_releases_and_clears_when_revoking_raises() -> None:
    class Broken:
        def revoke_on_stop(self) -> None:
            raise RuntimeError("ledger broken")

    switch = StopSwitch()
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, tickets=Broken(),  # type: ignore[arg-type]
                      stop=switch)  # fmt: skip
    assert session.claim_target() is None
    switch.stop("button")
    assert session.stopped and not session.holds_target()


# --- MEDIUM 3: a broken cancelled request never escapes the stop --------------------------------------------


@pytest.mark.asyncio
async def test_a_cancelled_request_that_cannot_be_rendered_never_escapes_the_stop() -> None:
    class Queue:
        def cancel_all(self, reason: Any) -> list[Any]:
            return [object()]  # no agent, no app: building its log line raises

    switch = StopSwitch()
    switch.register_queue(Queue(), lambda _: None)  # type: ignore[arg-type]
    task = asyncio.ensure_future(hang())
    switch.track(AgentId("agt_a"), task)
    report = switch.stop("gesture")
    assert report.first and report.cancelled == 2
    await asyncio.wait({task})
    assert task.cancelled()


# --- LOW (a): spans once; repeats answered, but only a bounded number of times ------------------------------


@pytest.mark.asyncio
async def test_repeat_stops_write_no_span_and_stop_being_answered_after_the_cap() -> None:
    switch = StopSwitch()
    new_session(stop=switch)  # registers itself with the switch
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock())
    rec, spans = Rec(), Spans()
    router.bind(rec.send, spans)
    cap = getattr(router_mod, "MAX_REPEAT_REPLIES", None)
    assert cap == 8
    for _ in range(cap + 3):
        await router.handle(stop_message())
    assert len(rec.sent) == 1 + cap
    assert [m.body.cancelled for m in rec.sent[1:]] == [0] * cap
    assert len(spans.rows) == 1


# --- LOW (b): a client may only claim gesture, button or permission_lost ------------------------------------


@pytest.mark.parametrize(("wire", "kept"), [("gesture", "gesture"), ("button", "button"),
                                            ("permission_lost", "permission_lost"), ("peer_lost", "button"),
                                            ("signal", "button")])  # fmt: skip
@pytest.mark.asyncio
async def test_the_router_keeps_only_client_sources(wire: str, kept: str) -> None:
    switch = StopSwitch()
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock())
    await router.handle(stop_message(wire))
    assert switch.source == kept

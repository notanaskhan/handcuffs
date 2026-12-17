"""F034: the Dispatcher's stop checks, in Live with a real issuer (armed): right after `decide` returns,
before any branching, and as the first step of `_ready` (so the confirmed path is covered too)."""

import asyncio
import json
from typing import Any

import pytest

from hc.act.dispatcher import Dispatcher
from hc.core.action import Action
from hc.safety.gate import Gate, GateContext, Mode, Outcome, StageResult
from hc.safety.stopped import STOPPED
from hc.safety.tickets import ConfirmedDecision, TicketKeys
from hc.session.confirm import ConfirmQueue, ConfirmRequest
from unit.safety.binding import ARM_ID
from unit.safety.ticket_support import AGENT, NOTES, TURN, Fixed, act, claims_for, live_ctx
from unit.session.support import ScriptedPrompter

pytestmark = pytest.mark.usefixtures("no_lost_tasks")


class SpyIssuer:
    """Wraps the real issuer and counts issue() calls."""

    def __init__(self, keys: TicketKeys) -> None:
        self.real, self.calls = keys.issuer(), 0

    def issue(self, *args: Any, **kw: Any) -> Any:
        self.calls += 1
        return self.real.issue(*args, **kw)


class Slow:
    """An async gate stage (like a decision model) that waits until released."""

    def __init__(self) -> None:
        self.entered, self.go = asyncio.Event(), asyncio.Event()

    async def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        self.entered.set()
        await self.go.wait()
        return StageResult(Outcome.ALLOW, ())


def harness(stages: list[Any]) -> tuple[Dispatcher, SpyIssuer, list[bool], list[str]]:
    keys = TicketKeys()
    keys.new_session()
    issuer = SpyIssuer(keys)
    stopped = [False]
    lines: list[str] = []
    d = Dispatcher(Gate(stages), emit=lines.append, tickets=issuer, armed=lambda: True,  # type: ignore[arg-type]
                   stopped=lambda: stopped[0], arm_id=lambda: ARM_ID)  # fmt: skip
    return d, issuer, stopped, lines


def denied_stopped(lines: list[str]) -> bool:
    records = [json.loads(line) for line in lines if line.startswith("{")]
    return bool(records) and records[-1]["event"] == "denied" and records[-1]["rule_ids"][0] == STOPPED


@pytest.mark.asyncio
async def test_live_ready_with_a_ticket_before_the_stop_and_denied_after_with_no_issue() -> None:
    d, issuer, stopped, lines = harness([Fixed(Outcome.ALLOW)])
    before = await d.dispatch(act(), live_ctx())
    assert before.event == "ready" and before.ticket is not None and before.act is not None
    assert issuer.calls == 1
    stopped[0] = True
    after = await d.dispatch(act(), live_ctx())
    assert after.event == "denied" and after.act is None and after.ticket is None
    assert issuer.calls == 1 and denied_stopped(lines)
    assert lines[-2].startswith(f"denied: {STOPPED}  [Ada · Notes] tap")


@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REHEARSAL])
@pytest.mark.asyncio
async def test_a_stop_while_the_gate_decides_denies_before_branching(mode: Mode) -> None:
    """Rehearsal shows the post-decide check (not only _ready): the event is denied, never planned."""
    slow = Slow()
    d, issuer, stopped, lines = harness([slow])
    task = asyncio.ensure_future(d.dispatch(act(), live_ctx(mode=mode)))
    await slow.entered.wait()
    stopped[0] = True
    slow.go.set()
    result = await task
    assert result.event == "denied" and result.act is None and result.decision is not None
    assert issuer.calls == 0 and denied_stopped(lines)
    assert not any(line.startswith(("planned:", "ready:")) for line in lines)


@pytest.mark.asyncio
async def test_a_raising_stop_check_fails_closed() -> None:
    keys = TicketKeys()
    keys.new_session()
    issuer = SpyIssuer(keys)
    lines: list[str] = []

    def broken() -> bool:
        raise RuntimeError("no")

    d = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=lines.append, tickets=issuer,  # type: ignore[arg-type]
                   armed=lambda: True, stopped=broken)  # fmt: skip
    result = await d.dispatch(act(), live_ctx())
    assert result.event == "denied" and issuer.calls == 0 and denied_stopped(lines)


async def confirmed_grant() -> tuple[ConfirmedDecision, Action, GateContext]:
    claims = claims_for()
    ctx = live_ctx(claims)
    a = act()
    decision = await Gate([Fixed(Outcome.CONFIRM_MUST)]).decide(a, ctx)
    request = ConfirmRequest(agent=AGENT, app=NOTES, target_label="Send", action=a,
                             action_id=decision.action_id, decision_id=decision.decision_id,
                             rule_ids=decision.rule_ids,
                             turn_id=TURN)  # fmt: skip
    grant = await ConfirmQueue(ScriptedPrompter([b"y\n"])).confirm(
        decision, request, claims, waited=lambda: None
    )
    assert type(grant) is ConfirmedDecision
    return grant, a, ctx


@pytest.mark.asyncio
async def test_the_confirmed_path_is_stopped_at_ready_with_no_issue() -> None:
    keys = TicketKeys()
    keys.new_session()
    grant, a, ctx = await confirmed_grant()
    issuer = SpyIssuer(keys)
    lines: list[str] = []
    d = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=lines.append, tickets=issuer,  # type: ignore[arg-type]
                   armed=lambda: True, stopped=lambda: True)  # fmt: skip
    result = await d.dispatch_confirmed(grant, a, ctx)
    assert result.event == "denied" and result.act is None and issuer.calls == 0 and denied_stopped(lines)


@pytest.mark.asyncio
async def test_the_confirmed_path_is_ready_when_not_stopped() -> None:
    keys = TicketKeys()
    keys.new_session()
    grant, a, ctx = await confirmed_grant()
    issuer = SpyIssuer(keys)
    d = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=lambda _: None, tickets=issuer,  # type: ignore[arg-type]
                   armed=lambda: True, stopped=lambda: False, arm_id=lambda: ARM_ID)  # fmt: skip
    result = await d.dispatch_confirmed(grant, a, ctx)
    assert result.event == "ready" and issuer.calls == 1


@pytest.mark.asyncio
async def test_default_is_never_stopped() -> None:
    d = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=lambda _: None, stopped=lambda: False)
    assert d._is_stopped() is False

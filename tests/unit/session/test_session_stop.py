"""F034: Session.halt() and the stop checks of both action paths (Live with a real issuer, armed)."""

import ast
import asyncio
import dataclasses
import inspect
import json
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Mode
from hc.safety.stopped import STOPPED
from hc.safety.tickets import TicketError, TicketKeys
from hc.session import session as session_mod
from hc.session.session import CLI_RUN_PROFILE, Session
from hc.session.stop import StopSwitch
from unit.safety.binding import BIND
from unit.session.run_support import NOTES, action, new_session, steady
from unit.session.test_session_submit import TABLE, spy_decide

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
LIVE_NOTES = AppRef(bundle_id="com.apple.Notes", pid=42, name="Notes")  # a verified pid: ticketable


class SpyIssuer:
    def __init__(self, keys: TicketKeys) -> None:
        self.real, self.calls = keys.issuer(), 0

    def issue(self, *args: Any, **kw: Any) -> Any:
        self.calls += 1
        return self.real.issue(*args, **kw)

    def revoke_on_stop(self) -> None:
        self.real.revoke_on_stop()


def live(lines: list[str], issuer: Any = None, switch: StopSwitch | None = None) -> Session:
    """A session in Live, armed, with a real ticket issuer (the stop checks must hold there)."""
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lines.append, tickets=issuer,
                      ui_language="en", stop=switch or StopSwitch())  # fmt: skip
    session.ctx = dataclasses.replace(session.ctx, mode=Mode.LIVE)
    session._dispatcher._armed = lambda: True
    session._dispatcher._arm_id = lambda: "msg_testarm00001"  # F049
    assert session.claim_target() is None
    session.begin_turn(TABLE, frozenset({"e1"}), language="en")
    steady(session, TABLE)  # F051: the step observe before each Live act sees the same screen
    return session


def records(lines: list[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in lines if line.startswith("{")]


def issuer() -> SpyIssuer:
    keys = TicketKeys()
    keys.new_session()
    return SpyIssuer(keys)


@pytest.mark.asyncio
async def test_live_submit_is_ready_before_the_stop_and_refused_after_without_the_gate() -> None:
    lines: list[str] = []
    spy = issuer()
    session = live(lines, spy)
    before = await session.submit(action(Verb.TAP, "e1", app=LIVE_NOTES))
    assert before.event == "ready" and before.act is not None and spy.calls == 1
    calls = spy_decide(session)
    session.stop_switch.stop("button")
    after = await session.submit(action(Verb.TAP, "e1", n=2, app=LIVE_NOTES))
    assert after.event == "denied" and after.decision is None and after.act is None
    assert spy.calls == 1 and calls == []  # the gate is never asked
    assert records(lines)[-1]["rule_ids"] == [STOPPED]
    assert lines[-2].startswith(f"denied: {STOPPED}  [cli · Notes] tap")


@pytest.mark.asyncio
async def test_submit_confirmed_after_the_stop_never_reaches_the_dispatcher() -> None:
    lines: list[str] = []
    session = live(lines, issuer())
    reached: list[Any] = []

    async def spy(*args: Any) -> Any:
        reached.append(args)
        raise AssertionError("dispatcher reached")

    session._dispatcher.dispatch_confirmed = spy  # type: ignore[method-assign]
    session.stop_switch.stop("gesture")
    result = await session.submit_confirmed(object(), action(Verb.TAP, "e1"))  # type: ignore[arg-type]
    assert result.event == "denied" and result.decision is None and reached == []
    assert records(lines)[-1]["rule_ids"] == [STOPPED]


@pytest.mark.asyncio
async def test_a_submit_waiting_on_hold_is_woken_and_refused_by_the_stop() -> None:
    lines: list[str] = []
    session = live(lines, issuer())
    calls = spy_decide(session)
    session.hold()
    waiting = asyncio.ensure_future(session.submit(action(Verb.TAP, "e1")))
    await asyncio.sleep(0)
    assert not waiting.done()
    session.stop_switch.stop("gesture")
    result = await asyncio.wait_for(waiting, 2)
    assert result.event == "denied" and calls == []
    assert records(lines)[-1]["rule_ids"] == [STOPPED]


@pytest.mark.asyncio
async def test_halt_latches_releases_clears_and_never_holds_again() -> None:
    session = live([], issuer())
    assert session.holds_target() and session.resolver.knows("e1")
    session.stop_switch.stop("button")
    assert session.stopped and not session.holds_target() and not session.resolver.knows("e1")
    session.hold()
    assert not session.held  # a stopped session never holds: waiters must reach the stop check
    session.begin_turn(TABLE, frozenset({"e1"}), language="en")
    assert not session.resolver.knows("e1")  # a stopped session loads nothing


@pytest.mark.asyncio
async def test_a_decision_made_before_the_stop_can_never_be_ticketed_after_it() -> None:
    keys = TicketKeys()
    keys.new_session()
    session = live([], SpyIssuer(keys))
    a = action(Verb.TAP, "e1", app=LIVE_NOTES)
    decision = await session.gate.decide(a, session.ctx)
    session.stop_switch.stop("gesture")
    with pytest.raises(TicketError):
        keys.issuer().issue(decision, a, binding=BIND)


@pytest.mark.asyncio
async def test_a_halt_while_the_gate_decides_ends_as_a_deny_never_an_exception() -> None:
    lines: list[str] = []
    session = live(lines, issuer())
    real = session.gate.decide
    entered, go = asyncio.Event(), asyncio.Event()

    async def slow(act: Any, ctx: Any) -> Any:
        entered.set()
        await go.wait()
        return await real(act, ctx)  # the resolver was cleared meanwhile

    session.gate.decide = slow  # type: ignore[method-assign]
    task = asyncio.ensure_future(session.submit(action(Verb.TAP, "e1")))
    await entered.wait()
    session.stop_switch.stop("gesture")
    go.set()
    result = await task
    assert result.event == "denied" and result.act is None
    assert records(lines)[-1]["rule_ids"][0] == STOPPED


@pytest.mark.asyncio
async def test_two_agents_share_one_switch_with_the_same_profile_rebound() -> None:
    switch = StopSwitch()
    bo = AgentRef(id=AgentId("agt_bo"), name="Bo")
    a = new_session()
    b = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, agent=bo, stop=switch)
    assert b.labels == dataclasses.replace(CLI_RUN_PROFILE, agent=bo) and b.ctx.labels is b.labels
    assert a.stop_switch is not switch  # its own switch by default
    switch.stop("button")
    assert b.stopped and not a.stopped
    with pytest.raises(TypeError):
        Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, agent="agt_x", stop=switch)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_a_session_built_on_a_stopped_switch_is_stopped_at_once() -> None:
    switch = StopSwitch()
    switch.stop("button")
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, stop=switch)
    assert session.stopped
    assert (await session.submit(action(Verb.TAP, "e1"))).event == "denied"


@pytest.mark.asyncio
async def test_a_non_action_is_refused_quietly_once_stopped() -> None:
    session = new_session()
    session.stop_switch.stop("button")
    assert (await session.submit("tap e1")).event == "denied"  # type: ignore[arg-type]


def test_nothing_in_session_ever_clears_the_stop() -> None:
    """Only a new session clears a stop: no method but __init__ assigns `_halted` False."""
    tree = ast.parse(inspect.getsource(session_mod))
    bad = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "Session"):
        for fn in (n for n in cls.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Attribute) and t.attr == "_halted" for t in node.targets
                ):
                    value = node.value
                    if fn.name != "__init__" and not (
                        isinstance(value, ast.Constant) and value.value is True
                    ):
                        bad.append(fn.name)
    assert bad == []
    assert not any(hasattr(Session, name) for name in ("reset", "resume", "unhalt", "clear_stop"))

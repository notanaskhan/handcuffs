"""F185 on the armed Live rig (step_support.live_rig: real Gate, Dispatcher, ticket issuer and ActSender;
contract § 0.2, § 0.4, Rev 2 R3/R5, Rev 2.1 M39): a scope cancel writes no act of the task after its instant,
not even one already built (the sender reads the session's halt), never ends Live, suppresses the turn-end
`bring_back` (the client owns the hold), and every ticket carries its task's `task_seq`."""

from dataclasses import replace
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.session.session import Session
from hc.session.session_focus import Hold
from hc.session.task_scope import TaskScope
from unit.session.run_support import NOTES
from unit.session.step_support import ARM, SENDS_ON, LiveRun, live_rig, play

pytestmark = pytest.mark.asyncio
THREE = ["tap e8", "tap e9", "tap e12"]


def scoped(run: LiveRun) -> TaskScope:
    scope = TaskScope(AgentId("agt_cli"), err=lambda _: None)
    scope.register(run.session)
    return scope


async def test_no_act_after_the_cancel_instant() -> None:  # step 1 (Live seam), I1, M3/M4
    run = live_rig()
    scope = scoped(run)
    run.link.after_act[0] = scope.cancel
    await play(run, THREE)
    assert len(run.link.act_messages()) == 1 and run.link.sender is not None
    assert len(run.link.sender.outbox) == 0


async def test_an_act_built_before_the_halt_is_never_written() -> None:  # Rev 2 R5, M37
    run = live_rig()
    scope = scoped(run)
    assert run.link.sender is not None
    run.link.sender.show_overlay(True)
    real = run.link.send

    async def send(message: Any) -> None:
        if getattr(message, "type", None) == "overlay" and run.link.acts == 1:
            scope.cancel()  # during the second act's cursor move: its act is already minted
        await real(message)

    run.link.send = send  # type: ignore[method-assign]
    run.link.sender.bind(send)
    await play(run, THREE)
    assert len(run.link.act_messages()) == 1


async def test_every_ticket_carries_its_task_seq_and_live_continues() -> None:  # step 6, M39
    run = live_rig()
    hooks: list[str] = []
    run.session.stop_switch.add_stop_hook(lambda: hooks.append("disarm"))
    scope = scoped(run)
    run.link.after_act[0] = scope.cancel
    await play(run, THREE)
    a_acts = run.link.act_messages()
    assert [a.body.task_seq for a in a_acts] == [1] and a_acts[0].body.arm_id == ARM
    assert not run.session.stop_switch.stopped and hooks == []
    b = Session(target=NOTES, self_bundle_ids=frozenset(), emit=run.printed.append, tickets=run.keys.issuer(),
                clock=FakeClock(), ui_language="en", stop=run.session.stop_switch, timing=run.spans,
                live=lambda: True, acts=run.link.sender, task_seq=2)  # fmt: skip
    b.ctx = replace(b.ctx, labels=SENDS_ON)
    b.printed = run.printed  # type: ignore[attr-defined]
    run.session = b
    await play(run, ["tap e9"])
    b_acts = run.link.act_messages()[1:]
    assert [a.body.task_seq for a in b_acts] == [2] and b_acts[0].body.arm_id == ARM


async def test_no_turn_end_bring_back_after_a_scope_cancel() -> None:  # Rev 2 R3, M36
    run = live_rig()
    scope = scoped(run)

    def hold_then_cancel() -> None:
        run.session.focus.hold = Hold(agent="agt_cli", action_id="act_x", app_name="Notes",
                                      bundle_id="com.apple.Notes", since_ns=0)  # fmt: skip
        scope.cancel()

    run.link.after_act[0] = hold_then_cancel
    await play(run, THREE)
    assert "bring_back" not in run.link.types() and run.session.focus.hold is None


async def test_without_a_cancel_the_turn_end_still_brings_back() -> None:  # the control for M36
    run = live_rig()

    def hold() -> None:
        run.session.focus.hold = Hold(agent="agt_cli", action_id="act_x", app_name="Notes",
                                      bundle_id="com.apple.Notes", since_ns=0)  # fmt: skip

    run.link.after_act[0] = hold
    await play(run, ["tap e8"], grace=0.05)
    assert "bring_back" in run.link.types()


async def test_switch_stop_during_handoff_disarms() -> None:  # step 5: the global stop still ends Live
    run = live_rig()
    hooks: list[str] = []
    run.session.stop_switch.add_stop_hook(lambda: hooks.append("disarm"))
    scoped(run).cancel()
    assert hooks == []
    run.session.stop_switch.stop("button")
    assert hooks == ["disarm"]


async def test_a_line_that_completes_after_the_cancel_never_runs() -> None:  # F066 x F185 merge
    """The real app-tree turn (task_body.run_one tracked by the scope): the cancel after the first act cancels
    the turn; the turn's F066 feed is closed in its unwind, so the line still streaming never completes, is
    never parsed and never acts, and the provider stream is closed."""
    from hc.cli.task_body import run_one
    from hc.providers.fake import FakeProvider, Text
    from hc.session.run_once import RunSettings

    run = live_rig()
    scope = scoped(run)
    run.link.after_act[0] = scope.cancel
    planner = FakeProvider([Text("tap e8\n"), Text("tap e9\n", delay_s=0.3)])
    settings = RunSettings(loop=False, provider=planner, model="fake-model", reply_grace_s=0.2)
    lines: list[str] = []
    outcome = await run_one(run.session, "Bold then italic", settings, switch=run.session.stop_switch,
                            send=run.link.send, inbox=run.link.inbox, lost=run.link.lost, clock=FakeClock(),
                            timing=run.spans, out=lines.append, err=lines.append, scope=scope)  # fmt: skip
    assert outcome.code == 15 and scope.cancelled and not run.session.stop_switch.stopped
    assert len(run.link.act_messages()) == 1 and planner.closed and planner.pulls == 1

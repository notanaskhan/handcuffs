"""F067 declined cards and the post-card re-check (docs/sprints/F067.md § 1, § 3 T6, T6b, T6c, T2c; Rev 2
R7, R8; security review MEDIUM + LOW):
a card that ends without a Yes drops the rest of the turn. A one-tap card (send, spend, delete, quit, grant,
name floor) declined, or any card timed out, pauses the run; any other declined card re-plans with the fixed
declined note, at most twice per run (sticky); reason `other` stays terminal; plan_stale also runs at the
re-check after a Yes.

The F183 wired rig (tests/guardrails/action_path_drivers.py): real Gate, ConfirmQueue, ScriptedPrompter and
the
production card path; no act sender, so an act ends `ready` and nothing counts as verified.
"""

import dataclasses
from typing import Any

import pytest

from guardrails.action_path_drivers import NO, YES, Case, restore_heads_up, rig
from hc.cli.out_hold import OutputHold
from hc.session import run_text as text
from hc.session.confirm import CancelReason, ConfirmQueue
from hc.session.live_confirm import Declined, LiveConfirm
from hc.session.replan import declined_note
from hc.session.stale_lines import PLAN_STALE
from hc.session.step_end import one_tap
from hc.wire.observe import Element
from unit.session.run_support import FakeLink, element, observation, turn
from unit.session.step_support import ROWS as STEP_ROWS
from unit.session.step_support import Turns, live_rig
from unit.session.support import FakeAsyncClock, ScriptedPrompter

pytestmark = pytest.mark.asyncio
TAG = "[cli · Notes]"
ROWS = [
    element("e5", "AXButton", "Send"),
    element("e8", "AXButton", "Bold"),
    element("e10", "AXButton", "Archive"),
]  # e10: a reversible change, a risk card (not one-tap)


class Link(FakeLink):
    """FakeLink whose observe number `grow_at` shows three more rows (a sheet: a net change)."""

    def __init__(self, grow_at: int = -1) -> None:
        super().__init__(observation(elements=ROWS))
        self.grow_at = grow_at

    async def send(self, message: Any) -> None:
        if getattr(message, "type", None) == "observe" and self.observes == self.grow_at:
            self.sent.append(message)
            extra = [Element.model_validate(element(f"e{40 + i}", "AXButton", f"S{i}")) for i in range(3)]
            assert self.reply is not None
            rows = [*self.reply.body.elements, *extra]
            body = self.reply.body.model_copy(
                update={"gen": self.reply.body.gen + self.observes, "elements": rows}
            )
            self.observes += 1
            await self.inbox.handle(self.reply.model_copy(update={"body": body}))
            return
        await super().send(message)


async def play(r: Any, planner: Turns, link: Link | None = None) -> Any:
    return await turn(planner, session=r.session, link=link or Link(), confirm=r.live_confirm())  # type: ignore[arg-type]


def decided_lines(done: Any, turn_id: str) -> list[int]:
    return [e["line_no"] for e in done.events if e.get("turn") == turn_id and "line_no" in e]


async def test_a_no_on_a_one_tap_card_pauses_the_task(monkeypatch: pytest.MonkeyPatch) -> None:  # T6, sec M
    # F067 security review (MEDIUM): a declined Send never re-plans (no second card in this run); the rest of
    # the turn is dropped as before and the run pauses with the fixed line and record.
    r = rig(monkeypatch, Case("no", ("tap e5",), 0, answers=(NO, YES), wired=True))
    planner = Turns(["tap e8", "tap e5", "tap e8"], ["tap e5"])
    submitted: list[str] = []
    real = r.session.submit

    async def spy(action: Any) -> Any:
        submitted.append(action.target)
        return await real(action)

    monkeypatch.setattr(r.session, "submit", spy)
    done = await play(r, planner)
    assert done.code == text.EXIT_TURN, done.err
    assert len(planner.requests) == 1 and len(r.queue._prompter.shown) == 1  # type: ignore[attr-defined]
    first = str(planner.requests[0].turn)
    assert 2 in decided_lines(done, first) and 3 not in decided_lines(done, first)  # line 3 never gated
    assert submitted == ["e8", "e5"]  # turn 1's line 3 never reached Session.submit (T6b)
    assert text.declined(TAG, "declined") in done.out
    assert [e["reason"] for e in done.events if e.get("event") == "declined"] == ["declined"]
    assert done.err[-1] == f"{TAG} {text.paused(1, 1, 'declined')}"
    assert [e for e in done.events if e.get("event") == "paused"] == [
        {"agent": "agt_cli", "event": "paused", "step": 1, "tries": 1, "why": "declined"}
    ]
    assert not any("planning the rest again" in line for line in done.err)
    assert r.log.minted and len(r.log.minted) == 1  # e8 of turn 1 only


PAUSES = [(CancelReason.TIMEOUT, "e5"), (CancelReason.OTHER_INPUT, "e5"), (CancelReason.TIMEOUT, "e10")]


@pytest.mark.parametrize(("reason", "target"), PAUSES)
async def test_timeout_and_other_input_on_a_one_tap_card_pause(
    monkeypatch: pytest.MonkeyPatch, reason: CancelReason, target: str
) -> None:
    # security review MEDIUM (other input, incl. end of input, on Send) and LOW (a timeout on any card)
    r = rig(monkeypatch, Case("x", (f"tap {target}",), 0, answers=(NO,), wired=True))

    async def resolve(self: LiveConfirm, action: Any, done: Any) -> Any:
        return Declined(reason)

    monkeypatch.setattr(LiveConfirm, "resolve", resolve)
    planner = Turns([f"tap {target}", "tap e8"], ["tap e8"])
    done = await play(r, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1
    assert [e["why"] for e in done.events if e.get("event") == "paused"] == ["declined"]
    assert any(line.endswith("the rest of this task was dropped.") for line in done.out)


async def test_a_no_on_a_risk_card_re_plans(monkeypatch: pytest.MonkeyPatch) -> None:  # T6 (not one-tap)
    r = rig(monkeypatch, Case("no", ("tap e10",), 0, answers=(NO,), wired=True))
    planner = Turns(["tap e10", "tap e8"], ["tap e8"])
    done = await play(r, planner)
    assert done.code == text.EXIT_OK, done.err
    assert r.log.decisions[0][1].rule_ids == ("risk.reversible_change",)
    assert len(planner.requests) == 2 and text.declined(TAG, "declined", replan=True) in done.out
    assert declined_note(1, 0) in planner.requests[1].prompt
    assert f"{TAG} {text.retrying('declined', 1, 1)}" in done.err


async def test_other_stays_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("x", ("tap e5",), 0, answers=(NO,), wired=True))

    async def resolve(self: LiveConfirm, action: Any, done: Any) -> Any:
        return Declined(CancelReason.OTHER)

    monkeypatch.setattr(LiveConfirm, "resolve", resolve)
    planner = Turns(["tap e5", "tap e8"], ["tap e8"])
    done = await play(r, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1
    assert any(line.endswith("the rest of this task was dropped.") for line in done.out)
    assert [e for e in done.events if e.get("event") == "paused"] == []


async def test_a_card_ended_by_a_replacement_never_re_plans(monkeypatch: pytest.MonkeyPatch) -> None:  # R7
    # Merge with main: F185's CancelReason.REPLACED (a new task replaced this one while its card was up) is
    # not one of the retryable declines, so the run ends with one planner request.
    r = rig(monkeypatch, Case("x", ("tap e5",), 0, answers=(NO,), wired=True))

    async def resolve(self: LiveConfirm, action: Any, done: Any) -> Any:
        return Declined(CancelReason.REPLACED)

    monkeypatch.setattr(LiveConfirm, "resolve", resolve)
    planner = Turns(["tap e5", "tap e8"], ["tap e8"])
    done = await play(r, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1
    assert not any("planning the rest again" in line for line in done.err)


async def test_three_risk_declines_pause(monkeypatch: pytest.MonkeyPatch) -> None:  # T2c
    r = rig(monkeypatch, Case("no x3", ("tap e10",), 0, answers=(NO, NO, NO), wired=True))
    planner = Turns(["tap e10"])
    done = await play(r, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 3
    assert done.err[-1] == f"{TAG} {text.paused(1, 3, 'declined')}"
    assert [e["why"] for e in done.events if e.get("event") == "paused"] == ["declined"]


async def test_declines_are_sticky_across_verified_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    """Security review MEDIUM: verified progress between declines never resets the run's decline count (a
    verified step resets only the per-step failure count): the third declined card in the run pauses."""
    restore_heads_up(monkeypatch)
    run = live_rig(rows=[*STEP_ROWS, element("e10", "AXButton", "Archive")])
    queue = ConfirmQueue(ScriptedPrompter([NO, NO, NO, YES]), clock=FakeAsyncClock())
    card = LiveConfirm(queue, run.session, armed=run.session._dispatcher.armed_now,
                       out=OutputHold(lambda _s, _l: None), clock=FakeAsyncClock())  # fmt: skip
    planner = Turns(["tap e8", "tap e10"])
    done = await turn(planner, session=run.session, link=run.link, spans=run.spans, confirm=card)
    assert done.code == text.EXIT_TURN, done.err
    assert len(planner.requests) == 3 and len(queue._prompter.shown) == 3  # type: ignore[attr-defined]
    assert [a.body.target.ref for a in run.link.act_messages()] == ["e8", "e8", "e8"]
    assert [r["why"] for r in run.records() if r.get("event") == "paused"] == ["declined"]


@pytest.mark.parametrize(("rules", "pauses"), [
    (("always_confirm.send",), True), (("name_floor.send",), True), (("always_confirm.delete",), True),
    (("always_confirm.grant",), True), (("always_confirm.quit",), True), (("always_confirm.spend",), True),
    (("name_floor.unknown",), True), (("risk.reversible_change", "name_floor.pay"), True), ((), True),
    (("risk.reversible_change",), False), (("risk.high_risk_app",), False),
])  # fmt: skip
async def test_one_tap_classes(monkeypatch: pytest.MonkeyPatch, rules: tuple[str, ...], pauses: bool) -> None:
    r = rig(monkeypatch, Case("x", ("tap e5",), 0, answers=(NO,), wired=True))
    await play(r, Turns(["tap e5"]))
    decision = r.log.decisions[0][1]
    assert one_tap(dataclasses.replace(decision, rule_ids=rules)) is pauses
    assert one_tap(None) and one_tap(object())  # fails closed: anything but a gate decision pauses


async def test_plan_stale_at_the_re_check_after_a_yes(monkeypatch: pytest.MonkeyPatch) -> None:  # T6c, R8
    r = rig(monkeypatch, Case("yes twice", ("tap e5",), 1, answers=(YES, YES), wired=True))
    # observes: 0 turn · 1 step e5 · 2 re-check e5 (a sheet: stale) · 3 turn 2 · 4 step e5 · 5 re-check e5
    planner = Turns(["tap e5"], ["tap e5"])
    done = await play(r, planner, Link(grow_at=2))
    if r.log.errors:
        raise r.log.errors[0]
    assert done.code == text.EXIT_OK, done.err
    assert len(planner.requests) == 2 and len(r.queue._prompter.shown) == 2  # type: ignore[attr-defined]
    assert [e["rule_ids"][0] for e in done.events if e.get("event") == "denied"] == [PLAN_STALE]
    assert [e for e in done.events if e.get("event") == "declined"] == []
    assert len(r.log.minted) == 1  # only the re-planned turn's confirmed act got a ticket
    assert f"{TAG} {text.retrying('changed', 1, 1)}" in done.err

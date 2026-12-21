"""F067 declined cards and the post-card re-check (docs/sprints/F067.md § 1, § 3 T6, T6b, T6c, T2c; Rev 2
R7, R8):
a card that ends without a Yes drops the rest of the turn and re-plans with the fixed declined note (reason
`other` stays terminal); plan_stale also runs at the re-check after a Yes.

The F183 wired rig (tests/guardrails/action_path_drivers.py): real Gate, ConfirmQueue, ScriptedPrompter and
the
production card path; no act sender, so an act ends `ready` and nothing counts as verified.
"""

from typing import Any

import pytest

from guardrails.action_path_drivers import NO, YES, Case, rig
from hc.session import run_text as text
from hc.session.confirm import CancelReason
from hc.session.live_confirm import Declined, LiveConfirm
from hc.session.replan import declined_note
from hc.session.stale_lines import PLAN_STALE
from hc.wire.observe import Element
from unit.session.run_support import FakeLink, element, observation, turn
from unit.session.step_support import Turns

pytestmark = pytest.mark.asyncio
TAG = "[cli · Notes]"
ROWS = [element("e5", "AXButton", "Send"), element("e8", "AXButton", "Bold")]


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


async def test_a_no_drops_the_rest_of_the_turn_and_re_plans(monkeypatch: pytest.MonkeyPatch) -> None:  # T6
    r = rig(monkeypatch, Case("no", ("tap e5",), 0, answers=(NO,), wired=True))
    planner = Turns(["tap e8", "tap e5", "tap e8"], ["tap e8"])
    submitted: list[str] = []
    real = r.session.submit

    async def spy(action: Any) -> Any:
        submitted.append(action.target)
        return await real(action)

    monkeypatch.setattr(r.session, "submit", spy)
    done = await play(r, planner)
    assert done.code == text.EXIT_OK, done.err
    assert len(planner.requests) == 2 and len(r.queue._prompter.shown) == 1  # type: ignore[attr-defined]
    first = str(planner.requests[0].turn)
    assert 2 in decided_lines(done, first) and 3 not in decided_lines(done, first)  # line 3 never gated
    assert submitted == ["e8", "e5", "e8"]  # turn 1's line 3 never reached Session.submit (T6b)
    assert text.declined(TAG, "declined", replan=True) in done.out
    assert [e["reason"] for e in done.events if e.get("event") == "declined"] == ["declined"]
    assert declined_note(2, 0) in planner.requests[1].prompt
    assert f"{TAG} {text.retrying('declined', 1, 1)}" in done.err
    assert r.log.minted and len(r.log.minted) == 2  # e8 of turn 1 and e8 of turn 2 only


@pytest.mark.parametrize("reason", [CancelReason.TIMEOUT, CancelReason.OTHER_INPUT])
async def test_timeout_and_other_input_re_plan(monkeypatch: pytest.MonkeyPatch, reason: CancelReason) -> None:
    r = rig(monkeypatch, Case("x", ("tap e5",), 0, answers=(NO,), wired=True))

    async def resolve(self: LiveConfirm, action: Any, done: Any) -> Any:
        return Declined(reason)

    monkeypatch.setattr(LiveConfirm, "resolve", resolve)
    planner = Turns(["tap e5", "tap e8"], ["tap e8"])
    done = await play(r, planner)
    assert done.code == text.EXIT_OK and len(planner.requests) == 2


async def test_other_stays_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("x", ("tap e5",), 0, answers=(NO,), wired=True))

    async def resolve(self: LiveConfirm, action: Any, done: Any) -> Any:
        return Declined(CancelReason.OTHER)

    monkeypatch.setattr(LiveConfirm, "resolve", resolve)
    planner = Turns(["tap e5", "tap e8"], ["tap e8"])
    done = await play(r, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1
    assert any(line.endswith("the rest of this task was dropped.") for line in done.out)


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


async def test_three_declines_pause(monkeypatch: pytest.MonkeyPatch) -> None:  # T2c
    r = rig(monkeypatch, Case("no x3", ("tap e5",), 0, answers=(NO, NO, NO), wired=True))
    planner = Turns(["tap e5"])
    done = await play(r, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 3
    assert done.err[-1] == f"{TAG} {text.paused(1, 3)}"
    assert [e["why"] for e in done.events if e.get("event") == "paused"] == ["declined"]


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

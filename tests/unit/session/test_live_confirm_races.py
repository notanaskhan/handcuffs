"""F183: the Live card's races, confirmed-but-not-sent endings and notes obligations (docs/sprints/F183.md
Rev 2 R2, R6; § 3.1). Same wired rig as test_live_confirm.py."""

import asyncio
import json
from dataclasses import replace
from typing import Any

import pytest

from guardrails.action_path_drivers import CONFIRMED, NO, YES, Case
from hc.act.dispatcher import Dispatched
from hc.core.action import Verb
from hc.core.claims import ClaimRegistry
from hc.safety.gate import Mode, Outcome
from hc.safety.tickets import TicketError, TicketIssuer
from hc.session import run_text as text
from hc.session.confirm import TIMEOUT_S
from hc.session.live_confirm import LiveConfirm
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.stop import run_tracked
from unit.session.live_confirm_support import OTHER_AGENT, Rec, no_cost_line
from unit.session.run_support import lines
from unit.session.support import HANG

pytestmark = pytest.mark.asyncio


# --- R2: a confirmed result that isn't a sent act ends the turn ---------------------------------------------


def _disarm(rec: Rec, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rec.r.session._dispatcher, "_armed", lambda: False)


def _ticket_refused(rec: Rec, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> Any:
        raise TicketError("refused")

    monkeypatch.setattr(TicketIssuer, "issue", refuse)


def _private(rec: Rec, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rec.r.session, "_private_app", rec.r.session.target.bundle_id)
    monkeypatch.setattr(rec.r.session, "_turn_pid", 1)


def _unknown_ref(rec: Rec, monkeypatch: pytest.MonkeyPatch) -> None:
    rec.r.session.resolver.clear()


@pytest.mark.parametrize(("during", "event"), [(_disarm, "held"), (_ticket_refused, "denied"),
                                               (_private, "denied"), (_unknown_ref, "denied")],
                         ids=["held", "ticket_refused", "private", "unknown_ref"])  # fmt: skip
async def test_confirmed_not_sent_ends_the_turn(monkeypatch: pytest.MonkeyPatch, during: Any,
                                                event: str) -> None:  # fmt: skip
    answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    rec = Rec(monkeypatch, Case("not sent", ("tap e5", "tap e8"), 0, answers=(answer,), wired=True))
    task = rec.task("tap e5", "tap e8")
    await rec.card_up()
    during(rec, monkeypatch)
    answer.set_result(YES)
    run = await task
    assert run.code == text.EXIT_TURN
    assert [d.event for e, _, d in rec.r.log.submits if e == CONFIRMED] == [event]
    assert len(rec.decided()) == 1 and rec.r.log.built == [] and no_cost_line(run)


# --- R6 races -----------------------------------------------------------------------------------------------


async def test_stop_after_yes_before_submit_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("race a", ("tap e5",), 0, answers=(YES,), wired=True))
    real = rec.r.queue.confirm

    async def confirm(*args: Any, **kwargs: Any) -> Any:
        result = await real(*args, **kwargs)
        rec.r.session.stop_switch.stop("gesture")
        return result

    monkeypatch.setattr(rec.r.queue, "confirm", confirm)
    run = await rec.play("tap e5")
    assert run.code == text.EXIT_STOPPED and rec.confirmed_calls() == 0 and rec.r.log.minted == []


@pytest.mark.parametrize("order", ["stop_first", "cancel_first"])
async def test_turn_cancelled_during_card(monkeypatch: pytest.MonkeyPatch, order: str) -> None:
    rec = Rec(monkeypatch, Case("race b", ("tap e5",), 0, answers=(HANG,), wired=True))
    session, switch = rec.r.session, rec.r.session.stop_switch
    settings = RunSettings(loop=False, provider=_provider("tap e5"), model="fake-model", reply_grace_s=0.2)
    out: list[str] = []
    turn_io = TurnIO(send=rec.link.send, inbox=rec.link.inbox, lost=rec.link.lost, clock=session._clock,
                     timing=rec.spans, out=out.append, err=out.append, confirm=rec.confirm)  # fmt: skip
    tracked = asyncio.create_task(run_tracked(switch, session.agent.id, run_turn(session, "task", turn_io,
                                                                                    settings)))  # fmt: skip
    await rec.card_up()
    rec.out.line(rec.stdout, "held line")
    (work,) = list(switch._tasks)
    if order == "stop_first":
        switch.stop("gesture")
        work.cancel()
    else:
        work.cancel()
        await asyncio.sleep(0)
        switch.stop("gesture")
    outcome = await asyncio.wait_for(tracked, 2)
    assert outcome.code == text.EXIT_STOPPED
    assert session.held is False and rec.out.held is False
    assert rec.stdout.getvalue().count("held line") == 1 and rec.r.log.minted == []


def _provider(*script: str) -> Any:
    from hc.providers.fake import FakeProvider

    return FakeProvider(lines(*script))


async def test_two_cards_answer_belongs_to_its_card(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("two", ("tap e5", "tap e10"), 1, answers=(YES, HANG), wired=True))
    task = rec.task("tap e5", "tap e10")
    await rec.card_up(2)
    rec.r.clock.advance(TIMEOUT_S)
    run = await task
    # F067 security review (LOW): the timed-out card pauses the task (exit 11); only the Yes card's act went
    assert run.code == text.EXIT_TURN and len(rec.r.log.minted) == 1


async def test_wants_negatives(monkeypatch: pytest.MonkeyPatch) -> None:
    """R6 e: the test builds the confirm-class decision for a non-input verb itself (dataclasses.replace on a
    real gate decision), since the planner path never makes one for `say`/`ask`."""
    rec = Rec(monkeypatch, Case("wants", ("tap e5",), 0, answers=(NO,), wired=True))
    await rec.play("tap e5")
    _, act, held = rec.r.log.submits[0]
    decision = held.decision
    assert decision is not None and rec.confirm.wants(held, act)
    assert not rec.confirm.wants(replace(held, event="ready"), act)
    assert not rec.confirm.wants(Dispatched(replace(decision, outcome=Outcome.ALLOW), "held"), act)
    assert not rec.confirm.wants(Dispatched(replace(decision, mode=Mode.REHEARSAL), "held"), act)
    assert not rec.confirm.wants(held, replace(act, verb=Verb.SAY, target=None))
    assert not rec.confirm.wants(held, replace(act, verb=Verb.ASK, target=None))
    assert not rec.confirm.wants(Dispatched(None, "held"), act)
    unarmed = LiveConfirm(rec.r.queue, rec.r.session, armed=lambda: False, out=rec.out, clock=rec.r.clock)
    assert not unarmed.wants(held, act)

    def broken() -> bool:
        raise RuntimeError

    assert not LiveConfirm(rec.r.queue, rec.r.session, armed=broken, out=rec.out, clock=rec.r.clock).wants(
        held, act
    )


async def test_unarmed_held_shows_no_card(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("unarmed", ("tap e5", "tap e8"), 0, answers=(YES,), wired=True), armed=False)
    run = await rec.play("tap e5", "tap e8")
    assert rec.prompts() == 0 and rec.r.log.minted == [] and run.code == text.EXIT_OK


@pytest.mark.parametrize("error", [ValueError, TypeError])
async def test_confirm_raises_is_internal(monkeypatch: pytest.MonkeyPatch, error: type[Exception]) -> None:
    rec = Rec(monkeypatch, Case("raises", ("tap e5", "tap e8"), 0, answers=(YES,), wired=True))

    async def confirm(*_: Any, **__: Any) -> Any:
        rec.out.line(rec.stdout, "during")
        raise error("boom")

    monkeypatch.setattr(rec.r.queue, "confirm", confirm)
    run = await rec.play("tap e5", "tap e8")
    assert run.code == text.EXIT_TURN and text.INTERNAL in run.err
    assert rec.r.log.minted == [] and len(rec.decided()) == 1
    assert rec.r.session.held is False and rec.out.held is False and rec.stdout.getvalue() == "during\n"
    assert [s["outcome"] for s in rec.spans.rows if s["span"] == "confirm"] == ["error"]


# --- notes obligations --------------------------------------------------------------------------------------


async def test_claim_moved_cancels(monkeypatch: pytest.MonkeyPatch) -> None:
    answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    rec = Rec(monkeypatch, Case("claim", ("tap e5",), 0, answers=(answer,), wired=True))
    task = rec.task("tap e5")
    await rec.card_up()
    claims: ClaimRegistry = rec.r.session.claims
    claims.release(rec.r.session.agent, rec.r.session.target.bundle_id)
    claims.claim(OTHER_AGENT, rec.r.session.target)
    answer.set_result(YES)
    run = await task
    assert run.code == text.EXIT_TURN and rec.r.log.minted == [] and rec.confirmed_calls() == 0
    assert any("couldn't confirm safely" in line for line in run.out)


async def test_confirm_span_has_no_text(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("span", ("tap e5",), 1, answers=(YES,), wired=True))
    await rec.play("tap e5")
    (span,) = [s for s in rec.spans.rows if s["span"] == "confirm"]
    assert set(span) == {"agent", "span", "ms", "app", "outcome"} and span["outcome"] == "yes"
    assert span["app"] == "com.apple.Notes" and "Send" not in json.dumps(span, default=str)

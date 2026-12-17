"""F037 rev 2 item 5: a confirmed ticket comes only from the ConfirmQueue's own approval of that decision."""

import asyncio
import dataclasses
import json

import pytest

from hc.act.dispatcher import Dispatcher
from hc.core.action import Action
from hc.core.claims import ClaimRegistry
from hc.safety.gate import Gate, GateDecision, Outcome
from hc.safety.tickets import ConfirmedDecision, TicketError, TicketKeys, confirmed
from hc.session.confirm import Approved, Cancelled, CancelReason, ConfirmQueue, ConfirmRequest
from hc.wire.codec import dump, parse
from unit.safety.binding import BIND
from unit.safety.ticket_support import (
    AGENT,
    NOTES,
    OTHER,
    TURN,
    Fixed,
    act,
    claims_for,
    decide,
    decided,
    live_ctx,
    reference_verify,
)
from unit.session.support import ScriptedPrompter


def request_for(d: GateDecision) -> ConfirmRequest:
    return ConfirmRequest(agent=AGENT, app=NOTES, target_label="Send", action=decided(d),
                          action_id=d.action_id,
                          decision_id=d.decision_id, rule_ids=d.rule_ids, turn_id=TURN)  # fmt: skip


def confirm(d: GateDecision, answer: bytes, claims: ClaimRegistry) -> ConfirmedDecision | Cancelled:
    queue = ConfirmQueue(ScriptedPrompter([answer]))
    return asyncio.run(queue.confirm(d, request_for(d), claims, waited=lambda: None))


@pytest.mark.parametrize("outcome", [Outcome.CONFIRM_MUST, Outcome.CONFIRM_HEADS_UP])
def test_yes_gives_a_confirmed_decision_that_tickets(outcome: Outcome) -> None:
    keys = TicketKeys()
    key = keys.new_session()
    claims = claims_for()
    a = act()
    d = decide(a, outcome, live_ctx(claims))
    result = confirm(d, b"y\n", claims)
    assert type(result) is ConfirmedDecision
    ticket = keys.issuer().issue(result, a, binding=BIND)
    assert reference_verify(key, {"type": "act", "agent": ticket.agent,
                                  "body": {**ticket.body(), "ticket": ticket.ticket}})  # fmt: skip


def test_dispatcher_turns_a_confirmed_decision_into_an_act() -> None:
    keys = TicketKeys()
    key = keys.new_session()
    claims = claims_for()
    ctx = live_ctx(claims)
    a = act()
    d = decide(a, Outcome.CONFIRM_MUST, ctx)
    result = confirm(d, b"y\n", claims)
    assert type(result) is ConfirmedDecision
    lines: list[str] = []
    disp = Dispatcher(
        Gate([Fixed(Outcome.ALLOW)]),
        emit=lines.append,
        tickets=keys.issuer(),
        armed=lambda: True,
        stopped=lambda: False,
        arm_id=lambda: "msg_testarm00001",
    )
    out = asyncio.run(disp.dispatch_confirmed(result, a, ctx))
    assert out.event == "ready" and out.act is not None
    assert reference_verify(key, json.loads(dump(parse(dump(out.act)))))


def test_no_gives_no_confirmed_decision() -> None:
    claims = claims_for()
    a = act()
    result = confirm(decide(a, Outcome.CONFIRM_MUST, live_ctx(claims)), b"n\n", claims)
    assert result == Cancelled(CancelReason.DECLINED)


def test_claim_moved_during_the_confirm_gives_no_ticket() -> None:
    claims = claims_for()
    a = act()
    d = decide(a, Outcome.CONFIRM_MUST, live_ctx(claims))
    claims.release(AGENT, NOTES.bundle_id)
    claims.claim(OTHER, NOTES)
    assert confirm(d, b"y\n", claims) == Cancelled(CancelReason.OTHER)


def test_claim_moved_after_the_confirm_but_before_issue_gives_no_ticket() -> None:
    keys = TicketKeys()
    keys.new_session()
    claims = claims_for()
    a = act()
    d = decide(a, Outcome.CONFIRM_MUST, live_ctx(claims))
    result = confirm(d, b"y\n", claims)
    assert type(result) is ConfirmedDecision
    claims.release(AGENT, NOTES.bundle_id)
    claims.claim(OTHER, NOTES)
    with pytest.raises(TicketError):
        keys.issuer().issue(result, a, binding=BIND)


def test_request_for_another_decision_is_refused() -> None:
    claims = claims_for()
    d = decide(act(), Outcome.CONFIRM_MUST, live_ctx(claims))
    other = decide(act(), Outcome.CONFIRM_MUST, live_ctx(claims))
    queue = ConfirmQueue(ScriptedPrompter([b"y\n"]))
    with pytest.raises(ValueError):
        asyncio.run(queue.confirm(d, request_for(other), claims, waited=lambda: None))


def test_forged_approved_cannot_make_a_confirmed_decision() -> None:
    claims = claims_for()
    a = act()
    d = decide(a, Outcome.CONFIRM_MUST, live_ctx(claims))
    allowed = decide(act(), Outcome.ALLOW, live_ctx(claims))
    cases: list[tuple[object, object]] = [
        (d, Approved("act_other", d.decision_id)),  # approval for another action
        (d, Approved(d.action_id, "dec_other")),  # approval for another decision
        (allowed, Approved(allowed.action_id, allowed.decision_id)),  # not a confirm decision
        (dataclasses.replace(d, decision_id="dec_forged"), Approved(d.action_id, "dec_forged")),
        (dataclasses.replace(d, outcome=Outcome.CONFIRM_HEADS_UP), Approved(d.action_id, d.decision_id)),
        (d, object()),
    ]
    for decision, approved in cases:
        with pytest.raises(TicketError):
            confirmed(decision, approved, claims, still_valid=lambda: True)  # type: ignore[arg-type]


def test_confirmed_decision_cannot_be_built_directly() -> None:
    d = decide(act(), Outcome.CONFIRM_MUST)
    with pytest.raises(TypeError):
        ConfirmedDecision(d, ClaimRegistry())  # type: ignore[call-arg]
    assert isinstance(act(), Action)

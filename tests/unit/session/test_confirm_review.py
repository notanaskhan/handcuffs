"""F037 security review fixes: one-shot approvals, key epochs, stop epochs, no burning, no copying keys."""

import asyncio
import copy
import dataclasses
import pickle

import pytest

from hc.core.action import Verb
from hc.core.refs import AppRef
from hc.safety.gate import GateDecision, Outcome
from hc.safety.tickets import ConfirmedDecision, TicketError, TicketKeys, approve, confirmed
from hc.session.confirm import Approved, ConfirmQueue, ConfirmRequest
from unit.safety.binding import BIND
from unit.safety.ticket_support import AGENT, NOTES, TURN, act, claims_for, decide, decided, live_ctx
from unit.session.support import ScriptedPrompter


def request_for(d: GateDecision, **kw: object) -> ConfirmRequest:
    fields = dict(agent=AGENT, app=NOTES, target_label="Send", action=decided(d), action_id=d.action_id,
                  decision_id=d.decision_id, rule_ids=d.rule_ids, turn_id=TURN)  # fmt: skip
    fields.update(kw)
    return ConfirmRequest(**fields)  # type: ignore[arg-type]


def ask(queue: ConfirmQueue, d: GateDecision, claims: object, **kw: object) -> object:
    return asyncio.run(queue.confirm(d, request_for(d, **kw), claims, waited=lambda: None))  # type: ignore[arg-type]


def confirm_must() -> tuple[TicketKeys, object, GateDecision, object]:
    keys = TicketKeys()
    keys.new_session()
    claims = claims_for()
    a = act()
    return keys, claims, decide(a, Outcome.CONFIRM_MUST, live_ctx(claims)), a


def test_confirmed_needs_a_recorded_approval() -> None:
    _, claims, d, _ = confirm_must()
    with pytest.raises(TicketError):  # a well-shaped Approved alone is not enough
        confirmed(d, Approved(d.action_id, d.decision_id), claims, still_valid=lambda: True)  # type: ignore[arg-type]


def test_approval_is_one_shot_and_type_checked() -> None:
    _, claims, d, _ = confirm_must()
    approved = Approved(d.action_id, d.decision_id)
    approve(d, approved)
    assert type(confirmed(d, approved, claims, still_valid=lambda: True)) is ConfirmedDecision  # type: ignore[arg-type]
    with pytest.raises(TicketError):
        confirmed(d, approved, claims, still_valid=lambda: True)  # type: ignore[arg-type]

    @dataclasses.dataclass
    class Lookalike:
        action_id: str
        decision_id: str

    _, _, d2, _ = confirm_must()
    with pytest.raises(TicketError):
        approve(d2, Lookalike(d2.action_id, d2.decision_id))

    @dataclasses.dataclass
    class Approved2:
        action_id: str
        decision_id: str
        extra: int = 0

    Approved2.__name__ = "Approved"
    with pytest.raises(TicketError):
        approve(d2, Approved2(d2.action_id, d2.decision_id))


def test_decision_from_an_earlier_session_cannot_be_ticketed() -> None:
    keys = TicketKeys()
    keys.new_session()
    a = act()
    d = decide(a)
    keys.on_session(type("E", (), {"kind": "disconnected"})())
    keys.new_session()
    with pytest.raises(TicketError):
        keys.issuer().issue(d, a, binding=BIND)


def test_confirmed_decision_from_an_earlier_session_cannot_be_ticketed() -> None:
    keys, claims, d, a = confirm_must()
    result = ask(ConfirmQueue(ScriptedPrompter([b"y\n"])), d, claims)
    assert type(result) is ConfirmedDecision
    keys.drop()
    keys.new_session()
    with pytest.raises(TicketError):
        keys.issuer().issue(result, a, binding=BIND)


def test_a_stop_after_approval_refuses_the_ticket() -> None:
    keys, claims, d, a = confirm_must()
    queue = ConfirmQueue(ScriptedPrompter([b"y\n"]))
    result = ask(queue, d, claims)
    assert type(result) is ConfirmedDecision
    queue.cancel_all()
    queue.reset()  # even after the stop owner re-opens the queue, the old approval stays dead
    with pytest.raises(TicketError):
        keys.issuer().issue(result, a, binding=BIND)


def test_request_must_match_the_decision_app_and_rules() -> None:
    _, claims, d, _ = confirm_must()
    queue = ConfirmQueue(ScriptedPrompter([b"y\n", b"y\n"]))
    other = AppRef(bundle_id="com.apple.Safari", pid=11, name="Safari")
    with pytest.raises(ValueError):
        ask(queue, d, claims, app=other)
    with pytest.raises(ValueError):
        ask(queue, d, claims, rule_ids=("always_confirm.delete",))


def test_forged_decision_does_not_burn_the_real_one() -> None:
    keys = TicketKeys()
    keys.new_session()
    a = act()
    d = decide(a)
    other_app = AppRef(bundle_id="com.apple.Notes", pid=99, name="Notes")
    with pytest.raises(TicketError):
        keys.issuer().issue(dataclasses.replace(d, app=other_app), a, binding=BIND)
    with pytest.raises(TicketError):
        keys.issuer().issue(
            d, act(Verb.TAP, "e1"), binding=BIND
        )  # a different action under the real decision
    assert keys.issuer().issue(d, a, binding=BIND).decision_id == d.decision_id


def test_ticket_keys_cannot_be_copied_or_pickled() -> None:
    keys = TicketKeys()
    keys.new_session()
    for attempt in (lambda: copy.copy(keys), lambda: copy.deepcopy(keys), lambda: pickle.dumps(keys)):
        with pytest.raises(TypeError):
            attempt()

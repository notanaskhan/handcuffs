"""F037 security re-check: a ConfirmedDecision is accepted only if `confirmed()` made that exact object, once;
and a decision is stamped with the key epoch from the start of Gate.decide."""

import asyncio

import pytest

from hc.core.action import Action
from hc.safety.gate import Gate, GateContext, Outcome, StageResult
from hc.safety.tickets import ConfirmedDecision, TicketError, TicketKeys
from hc.session.confirm import ConfirmQueue, ConfirmRequest
from unit.safety.binding import BIND
from unit.safety.ticket_support import AGENT, NOTES, TURN, act, claims_for, decide, focus_act, live_ctx
from unit.session.support import ScriptedPrompter


def confirmed_pair(a: Action | None = None) -> tuple[TicketKeys, ConfirmedDecision, Action]:
    keys = TicketKeys()
    keys.new_session()
    claims = claims_for()
    a = a or act()
    d = decide(a, Outcome.CONFIRM_MUST, live_ctx(claims))
    request = ConfirmRequest(agent=AGENT, app=NOTES, target_label="Send", action=a, action_id=d.action_id,
                             decision_id=d.decision_id, rule_ids=d.rule_ids, turn_id=TURN)  # fmt: skip
    result = asyncio.run(
        ConfirmQueue(ScriptedPrompter([b"y\n"])).confirm(d, request, claims, waited=lambda: None)
    )
    assert type(result) is ConfirmedDecision
    return keys, result, a


def test_an_object_built_without_confirmed_is_refused() -> None:
    keys, real, a = confirmed_pair()
    forged = ConfirmedDecision.__new__(ConfirmedDecision)
    for name in ("decision", "claims", "epoch", "still_valid"):
        object.__setattr__(forged, name, getattr(real, name))
    with pytest.raises(TicketError):
        keys.issuer().issue(forged, a, binding=BIND)
    assert keys.issuer().issue(real, a, binding=BIND)  # the forgery didn't use up the real one


def test_a_confirmed_decision_is_one_shot() -> None:
    keys, real, a = confirmed_pair()
    keys.issuer().issue(real, a, binding=BIND)
    with pytest.raises(TicketError):
        keys.issuer().issue(real, a, binding=BIND)


def test_a_confirmed_focus_decision_is_one_shot_and_bring_forward_only() -> None:
    """F053 (ADR 0037): a confirmed focus decision mints exactly one bring_forward ticket and never an act."""
    keys, real, f = confirmed_pair(focus_act())
    bf = keys.issuer().issue(real, f, kind="bring_forward", wait_ms=800, binding=BIND)
    assert bf.kind == "bring_forward"
    with pytest.raises(TicketError):
        keys.issuer().issue(real, f, kind="bring_forward", wait_ms=800, binding=BIND)
    keys2, real2, f2 = confirmed_pair(focus_act())
    with pytest.raises(TicketError):
        keys2.issuer().issue(real2, f2, binding=BIND)


def test_a_new_session_forgets_confirmed_decisions() -> None:
    keys, real, a = confirmed_pair()
    keys.new_session()
    with pytest.raises(TicketError):
        keys.issuer().issue(real, a, binding=BIND)


class Reconnects:
    """An async stage during which the client reconnects (a new key epoch)."""

    def __init__(self, keys: TicketKeys) -> None:
        self.keys = keys

    async def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        await asyncio.sleep(0)
        self.keys.new_session()
        return StageResult(Outcome.ALLOW)


def test_decision_is_stamped_with_the_epoch_from_the_start_of_decide() -> None:
    keys = TicketKeys()
    keys.new_session()
    a = act()
    d = asyncio.run(Gate([Reconnects(keys)]).decide(a, live_ctx()))
    with pytest.raises(TicketError):  # decided under the old key: never ticketed under the new one
        keys.issuer().issue(d, a, binding=BIND)


def test_tampering_with_still_valid_after_a_stop_does_not_revive_it() -> None:
    keys = TicketKeys()
    keys.new_session()
    claims = claims_for()
    a = act()
    d = decide(a, Outcome.CONFIRM_MUST, live_ctx(claims))
    request = ConfirmRequest(agent=AGENT, app=NOTES, target_label="Send", action=a, action_id=d.action_id,
                             decision_id=d.decision_id, rule_ids=d.rule_ids, turn_id=TURN)  # fmt: skip
    queue = ConfirmQueue(ScriptedPrompter([b"y\n"]))
    real = asyncio.run(queue.confirm(d, request, claims, waited=lambda: None))
    assert type(real) is ConfirmedDecision
    queue.cancel_all()
    object.__setattr__(real, "still_valid", lambda: True)
    with pytest.raises(TicketError):
        keys.issuer().issue(real, a, binding=BIND)


def test_tampering_with_claims_or_decision_is_ignored() -> None:
    keys, real, a = confirmed_pair()
    held = real.claims
    held.release(AGENT, NOTES.bundle_id)  # the claim moves away
    fresh = claims_for()  # a registry where the agent still holds the app
    object.__setattr__(real, "claims", fresh)
    with pytest.raises(TicketError):
        keys.issuer().issue(real, a, binding=BIND)

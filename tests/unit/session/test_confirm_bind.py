"""F138: a confirm card can only show the action the gate decided (digest-bound), and only `confirm()` can
turn a Yes into a ConfirmedDecision."""

import asyncio
import dataclasses

import pytest

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId
from hc.safety import ledger
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.tickets import ConfirmedDecision, TicketError, TicketKeys, confirmed, shows_decided_action
from hc.session.confirm import Approved, Cancelled, CancelReason, ConfirmQueue, ConfirmRequest
from unit.safety.binding import BIND
from unit.safety.ticket_support import AGENT, NOTES, TURN, act, claims_for, decide, live_ctx
from unit.session.support import ScriptedPrompter


def same_id(a: Action, verb: Verb = Verb.TAP, target: str | None = "e1", **args: str | int) -> Action:
    """Another Action with the decided action's id: what a wrong wiring could hand the card."""
    return Action(id=a.id, agent=a.agent, app=a.app, verb=verb, target=target, args=args, turn=a.turn,
                  line_no=a.line_no)  # fmt: skip


def request_for(d: GateDecision, action: Action) -> ConfirmRequest:
    return ConfirmRequest(agent=AGENT, app=NOTES, target_label="Open", action=action, action_id=d.action_id,
                          decision_id=d.decision_id, rule_ids=d.rule_ids, turn_id=TURN)  # fmt: skip


def setup(action: Action) -> tuple[ClaimRegistry, GateDecision]:
    TicketKeys().new_session()
    claims = claims_for()
    return claims, decide(action, Outcome.CONFIRM_MUST, live_ctx(claims))


def run_confirm(d: GateDecision, action: Action, claims: ClaimRegistry, answer: bytes = b"y\n") -> tuple[
        object, ScriptedPrompter]:  # fmt: skip
    prompter = ScriptedPrompter([answer])
    result = asyncio.run(
        ConfirmQueue(prompter).confirm(d, request_for(d, action), claims, waited=lambda: None)
    )
    return result, prompter


def test_the_decided_action_is_shown_and_a_yes_confirms() -> None:
    a = act(Verb.KEYS, None, combo="cmd+q")
    claims, d = setup(a)
    assert shows_decided_action(d, a) is True
    result, prompter = run_confirm(d, a, claims)
    assert type(result) is ConfirmedDecision
    assert len(prompter.shown) == 1 and "action: keys cmd+q" in prompter.shown[0]


@pytest.mark.parametrize(
    "other",
    [
        lambda a: same_id(a, Verb.KEYS, None, combo="cmd+w"),  # another combo
        lambda a: same_id(a, Verb.TAP, "e3"),  # another verb and target
        lambda a: same_id(a, Verb.PUT, "e3", text="bye", at="end"),  # another verb and text
    ],
    ids=["combo", "target", "put-text"],
)
def test_another_action_with_the_same_id_is_refused_before_any_prompt(other: object) -> None:
    a = act(Verb.KEYS, None, combo="cmd+q")
    claims, d = setup(a)
    wrong = other(a)  # type: ignore[operator]
    assert shows_decided_action(d, wrong) is False
    prompter = ScriptedPrompter([b"y\n"])
    with pytest.raises(ValueError, match="action"):
        asyncio.run(ConfirmQueue(prompter).confirm(d, request_for(d, wrong), claims, waited=lambda: None))
    assert prompter.shown == []


def test_put_text_differs_is_refused() -> None:
    a = act(Verb.PUT, "e3", text="hi", at="end")
    _, d = setup(a)
    assert shows_decided_action(d, same_id(a, Verb.PUT, "e3", text="hi\nthere", at="end")) is False


def test_no_record_cancels_without_a_prompt_after_advance() -> None:
    a = act()
    claims, d = setup(a)
    ledger.advance()  # a new key epoch forgets every record
    assert shows_decided_action(d, a) is None
    result, prompter = run_confirm(d, a, claims)
    assert result == Cancelled(CancelReason.OTHER)
    assert prompter.shown == []


def test_rehearsal_decision_cancels_without_a_prompt() -> None:
    a = act()
    claims = claims_for()
    d = decide(a, Outcome.CONFIRM_MUST, live_ctx(claims, mode=Mode.REHEARSAL))
    assert shows_decided_action(d, a) is None
    result, prompter = run_confirm(d, a, claims)
    assert result == Cancelled(CancelReason.OTHER)
    assert prompter.shown == []


def test_stale_epoch_record_is_none() -> None:
    a = act()
    _, d = setup(a)
    entry = ledger.peek(d.decision_id)
    assert entry is not None
    ledger.record(d.decision_id, dataclasses.replace(entry, epoch=entry.epoch - 1))
    assert shows_decided_action(d, a) is None


def test_matches_mismatch_is_none() -> None:
    a = act()
    _, d = setup(a)
    moved = dataclasses.replace(d, app=dataclasses.replace(NOTES, pid=11))
    assert shows_decided_action(moved, a) is None


def test_digest_that_raises_is_none() -> None:
    a = act(Verb.PUT, "e3", text="hi", at="end")
    claims, d = setup(a)
    bad = same_id(a, Verb.PUT, "e3", text="\ud800", at="end")  # a lone surrogate can't be made canonical
    assert shows_decided_action(d, bad) is None
    prompter = ScriptedPrompter([b"y\n"])
    result = asyncio.run(ConfirmQueue(prompter).confirm(d, request_for(d, bad), claims, waited=lambda: None))
    assert result == Cancelled(CancelReason.OTHER)
    assert prompter.shown == []


def test_wrong_types_are_none() -> None:
    a = act()
    _, d = setup(a)
    assert shows_decided_action(d, "tap e1") is None  # type: ignore[arg-type]
    assert shows_decided_action("dec", a) is None  # type: ignore[arg-type]


def test_submit_alone_never_makes_a_confirmed_decision_or_a_ticket() -> None:
    keys = TicketKeys()
    keys.new_session()
    a = act()
    claims = claims_for()
    d = decide(a, Outcome.CONFIRM_MUST, live_ctx(claims))
    result = asyncio.run(ConfirmQueue(ScriptedPrompter([b"y\n"])).submit(request_for(d, a)))
    assert type(result) is Approved  # an answer only, never a ConfirmedDecision
    assert type(result) is not ConfirmedDecision
    with pytest.raises(TicketError):  # no approval was recorded by submit()
        confirmed(d, result, claims, still_valid=lambda: True)
    for thing in (result, d):  # and no ticket can be issued from the answer or the confirm decision
        with pytest.raises(TicketError):
            keys.issuer().issue(thing, a, binding=BIND)  # type: ignore[arg-type]


def test_another_action_id_never_reaches_the_card() -> None:
    a = act()
    _, d = setup(a)
    other = act()
    with pytest.raises(ValueError):
        ConfirmRequest(agent=AGENT, app=NOTES, target_label="", action=other, action_id=ActionId(str(a.id)),
                       decision_id=d.decision_id, rule_ids=d.rule_ids, turn_id=TURN)  # fmt: skip

"""F044: heads-up approvals and gate tickets (docs/sprints/F044.md § 2, rev 2 items 3, 7; fake clock)."""

import asyncio
import dataclasses
from dataclasses import dataclass

import pytest

from hc.core.claims import ClaimRegistry
from hc.safety import ledger, ticket_registry
from hc.safety.gate import Gate, GateDecision, Outcome
from hc.safety.risk import REVERSIBLE
from hc.safety.tickets import ConfirmedDecision, TicketError, TicketKeys, approve, confirmed
from hc.safety.tiers import Proceed, Tier, tier_for
from hc.session.confirm import (
    COUNTDOWN_S,
    TIMEOUT_S,
    Approved,
    Cancelled,
    CancelReason,
    ConfirmQueue,
    ConfirmRequest,
    HeadsUpApproved,
)
from hc.session.confirm_render import HEADER, HEADS_UP_HEADER
from unit.safety.binding import BIND
from unit.safety.rule_ids import MUST_RULE_IDS
from unit.safety.ticket_support import AGENT, NOTES, TURN, Fixed, act, claims_for, live_ctx, reference_verify
from unit.safety.ticket_support import decided as shown_action
from unit.session.support import HANG, FakeAsyncClock, ScriptedPrompter, settle


def request_for(d: GateDecision, tier: Tier | None = None) -> ConfirmRequest:
    return ConfirmRequest(agent=AGENT, app=NOTES, target_label="Archive", action=shown_action(d),
                          action_id=d.action_id,
                          decision_id=d.decision_id, rule_ids=d.rule_ids, turn_id=TURN,
                          tier=tier_for(d) if tier is None else tier)  # fmt: skip


def decided(tier: Tier, rule: str = "always_confirm.send") -> tuple[GateDecision, ClaimRegistry]:
    """A Live decision the gate made and recorded: heads-up (reversible change), or must for `rule`."""
    claims = claims_for()
    stages = [Fixed(Outcome.CONFIRM_HEADS_UP, REVERSIBLE)]
    if tier is Tier.MUST:
        stages.append(Fixed(Outcome.CONFIRM_MUST, rule))
    d = decide_now(stages, claims)
    assert tier_for(d) is tier
    return d, claims


def decide_now(stages: list[Fixed], claims: ClaimRegistry) -> GateDecision:
    """Gate.decide with only sync stages finishes in one step, so it also runs inside a running loop."""
    coro = Gate(stages).decide(act(), live_ctx(claims))
    try:
        coro.send(None)
    except StopIteration as done:
        result: GateDecision = done.value
        return result
    raise AssertionError("the gate awaited")


async def run_confirm(d: GateDecision, claims: ClaimRegistry, answers: list[object], until: float) -> object:
    clock = FakeAsyncClock()
    queue = ConfirmQueue(ScriptedPrompter(answers), clock=clock)
    task = asyncio.create_task(queue.confirm(d, request_for(d), claims, waited=lambda: None))
    await settle()
    clock.advance(until)
    await settle()
    return task.result() if task.done() else None


# --- safety refuses a heads-up approval for a must decision ------------------------------------------------


@pytest.mark.parametrize("by", list(Proceed))
def test_heads_up_approval_for_a_must_decision_is_refused(by: Proceed) -> None:
    TicketKeys().new_session()
    d, claims = decided(Tier.MUST)
    with pytest.raises(TicketError):
        approve(d, HeadsUpApproved(d.action_id, d.decision_id, by))
    assert ledger.take_approval(d.decision_id) is None
    with pytest.raises(TicketError):
        confirmed(d, HeadsUpApproved(d.action_id, d.decision_id, by), claims, still_valid=lambda: True)
    # the real decision is untouched: an explicit Yes still confirms it
    yes = Approved(d.action_id, d.decision_id)
    approve(d, yes)
    assert type(confirmed(d, yes, claims, still_valid=lambda: True)) is ConfirmedDecision


def test_explicit_yes_still_counts_for_a_heads_up_decision() -> None:
    TicketKeys().new_session()
    d, claims = decided(Tier.HEADS_UP)
    yes = Approved(d.action_id, d.decision_id)
    approve(d, yes)
    assert type(confirmed(d, yes, claims, still_valid=lambda: True)) is ConfirmedDecision


# --- approval_of shape (rev 2 item 7) ----------------------------------------------------------------------


@dataclass(frozen=True)
class HeadsUpLookAlike:
    action_id: str
    decision_id: str
    by: Proceed


def test_approval_of_requires_the_exact_shape() -> None:
    good = HeadsUpApproved("act_1", "dec_1", Proceed.NOW)
    assert ticket_registry.approval_of(good) == ("act_1", "dec_1", Tier.HEADS_UP)
    assert ticket_registry.approval_of(Approved("act_1", "dec_1")) == ("act_1", "dec_1", Tier.MUST)
    assert ticket_registry.approval_of(HeadsUpApproved("act_1", "dec_1", "now")) is None  # type: ignore[arg-type]
    assert ticket_registry.approval_of(HeadsUpApproved("act_1", "dec_1", Tier.HEADS_UP)) is None  # type: ignore[arg-type]
    assert ticket_registry.approval_of(HeadsUpApproved(1, "dec_1", Proceed.NOW)) is None  # type: ignore[arg-type]
    lookalike = type("HeadsUpApproved", (HeadsUpLookAlike,), {})("act_1", "dec_1", Proceed.NOW)
    assert ticket_registry.approval_of(lookalike) is None
    assert ticket_registry.approval_of(dataclasses.replace(good)) is not None


def test_approval_from_another_module_is_refused() -> None:
    TicketKeys().new_session()
    d, _ = decided(Tier.HEADS_UP)
    lookalike = type("HeadsUpApproved", (HeadsUpLookAlike,), {})(d.action_id, d.decision_id, Proceed.NOW)
    with pytest.raises(TicketError):
        approve(d, lookalike)


# --- the whole path -----------------------------------------------------------------------------------------


def test_expiry_gives_a_ticket_once() -> None:
    keys = TicketKeys()
    key = keys.new_session()
    claims = claims_for()
    a = act()
    d = asyncio.run(Gate([Fixed(Outcome.CONFIRM_HEADS_UP, REVERSIBLE)]).decide(a, live_ctx(claims)))
    result = asyncio.run(run_confirm(d, claims, [HANG], COUNTDOWN_S))
    assert type(result) is ConfirmedDecision
    ticket = keys.issuer().issue(result, a, binding=BIND)
    assert reference_verify(key, {"type": "act", "agent": ticket.agent,
                                  "body": {**ticket.body(), "ticket": ticket.ticket}})  # fmt: skip
    with pytest.raises(TicketError):
        keys.issuer().issue(result, a, binding=BIND)


def test_claim_moved_during_the_countdown_gives_no_ticket() -> None:
    TicketKeys().new_session()
    d, claims = decided(Tier.HEADS_UP)

    async def go() -> object:
        clock = FakeAsyncClock()
        queue = ConfirmQueue(ScriptedPrompter([HANG]), clock=clock)
        task = asyncio.create_task(queue.confirm(d, request_for(d), claims, waited=lambda: None))
        await settle()
        claims.release(AGENT, NOTES.bundle_id)
        clock.advance(COUNTDOWN_S)
        await settle()
        return task.result()

    assert asyncio.run(go()) == Cancelled(CancelReason.OTHER)


def test_stop_between_expiry_and_ticket_gives_no_ticket() -> None:
    keys = TicketKeys()
    keys.new_session()
    claims = claims_for()
    a = act()
    d = asyncio.run(Gate([Fixed(Outcome.CONFIRM_HEADS_UP, REVERSIBLE)]).decide(a, live_ctx(claims)))

    async def go() -> object:
        clock = FakeAsyncClock()
        queue = ConfirmQueue(ScriptedPrompter([HANG]), clock=clock)
        task = asyncio.create_task(queue.confirm(d, request_for(d), claims, waited=lambda: None))
        await settle()
        clock.advance(COUNTDOWN_S)
        await settle()
        result = task.result()
        queue.cancel_all()
        return result

    result = asyncio.run(go())
    assert type(result) is ConfirmedDecision
    with pytest.raises(TicketError):
        keys.issuer().issue(result, a, binding=BIND)


# --- never used for confirm_must (feature test step 4, through confirm()) ----------------------------------


@pytest.mark.parametrize("rule", sorted(MUST_RULE_IDS))
def test_a_must_decision_is_never_a_heads_up(rule: str) -> None:
    TicketKeys().new_session()
    d, claims = decided(Tier.MUST, rule)
    with pytest.raises(ValueError):
        request_for(d, Tier.HEADS_UP)  # the request itself refuses the tier

    async def go() -> None:
        clock = FakeAsyncClock()
        prompter = ScriptedPrompter([HANG])
        queue = ConfirmQueue(prompter, clock=clock)
        task = asyncio.create_task(queue.confirm(d, request_for(d), claims, waited=lambda: None))
        await settle()
        clock.advance(COUNTDOWN_S + 1)
        await settle()
        assert not task.done()
        assert HEADER in prompter.shown[0] and HEADS_UP_HEADER not in prompter.shown[0]
        assert prompter.shown_callbacks == []
        clock.advance(TIMEOUT_S)
        await settle()
        assert task.result() == Cancelled(CancelReason.TIMEOUT)

    asyncio.run(go())


def test_confirm_refuses_a_heads_up_request_for_a_must_outcome_with_heads_up_rules() -> None:
    """A CONFIRM_MUST decision whose only rule is the heads-up one: the request may claim the tier (its
    rules allow it), but confirm() checks the decision and shows nothing."""
    TicketKeys().new_session()
    claims = claims_for()
    d = asyncio.run(Gate([Fixed(Outcome.CONFIRM_MUST, REVERSIBLE)]).decide(act(), live_ctx(claims)))
    prompter = ScriptedPrompter([b"y\n"])

    async def go() -> None:
        await ConfirmQueue(prompter, clock=FakeAsyncClock()).confirm(
            d, request_for(d, Tier.HEADS_UP), claims, waited=lambda: None
        )

    with pytest.raises(ValueError):
        asyncio.run(go())
    assert prompter.shown == []

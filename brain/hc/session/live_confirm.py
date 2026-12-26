"""The Live must-approve card in `hc run` (F183, docs/sprints/F183.md, ADR 0035).

F049 leaves a Live confirm-class decision `held`. When the run is armed Live, `run_once` hands such a `held`
result here:
1. `wants`: only a `held` Live `confirm_must` / `confirm_heads_up` gate decision for an input verb while the
   run is armed. Anything else keeps the old `held` behaviour (no card).
2. `resolve` builds the F043/F138 card request with the policy's tier (`must_only` in the CLI: it never runs a
   heads-up countdown, so silence never goes ahead; F044 security review; the pop-up is F153). It holds the
   session's input (no agent is gated or dispatched, F043 security review) and the run's output (nothing
   scrolls the card away, F044 re-check) while the card is up, and releases both on every path.
3. The queue's own `confirm` turns only an exact `y⏎`/`Y⏎` into a ConfirmedDecision and marks the session
   waited (F179 (c)). A Yes goes to `Session.submit_confirmed` (re-observe first, then one ticket, then
   F049's send). Every other answer is `Declined`; a stop is `Halted`. Nothing here builds an approval,
   touches the queue's intake or resets it (guardrail tests/guardrails/test_live_confirm_static.py).
One `confirm` span per card: how long it was up (the queue's clock) and a closed outcome code, never text.

F153 (ADR 0053): the tier comes from an injected policy. `hc run` uses the default `must_only` (the terminal
never runs a countdown); only the app tree passes `hc.app.confirm_tier.pop_up_tier`, with the pop-up's
AppPrompter queue, so a heads-up decision counts down only on the pop-up (F044 security review). `on_end`
reports each card's closed code (the app tree's result row); `NullHold` is the app tree's output hold (the
app's progress lines never scroll a pop-up away).
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Protocol

from hc.act.dispatcher import INPUT_VERBS, Dispatched
from hc.core.action import Action, Verb
from hc.core.spans import SpanRecorder
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.tiers import Tier
from hc.session.confirm import AsyncClock, Cancelled, CancelReason, ConfirmQueue, ConfirmRequest
from hc.session.session import Session

CONFIRMS = frozenset({Outcome.CONFIRM_MUST, Outcome.CONFIRM_HEADS_UP})
SPAN = "confirm"
CODES = {
    CancelReason.DECLINED: "no",
    CancelReason.TIMEOUT: "timeout",
    CancelReason.OTHER_INPUT: "cancelled",
    CancelReason.OTHER: "cancelled",
    CancelReason.STOPPED: "stopped",
    CancelReason.REPLACED: "stopped",  # F185: the task was replaced (a task stop; never approved)
}


class Hold(Protocol):
    def hold(self) -> None: ...
    def release(self) -> None: ...


class NullHold:
    """F153: nothing to hold (the app tree's output goes to the app, not over a terminal card)."""

    def hold(self) -> None:
        return None

    def release(self) -> None:
        return None


def must_only(decision: GateDecision) -> Tier:
    """The terminal's policy (F183): every card is must-approve; silence never goes ahead."""
    return Tier.MUST


@dataclass(frozen=True, slots=True)
class Declined:
    """The card ended without a Yes (never a stop): nothing was done; the turn ends."""

    reason: CancelReason


@dataclass(frozen=True, slots=True)
class Halted:
    """A stop ended the card, or came between the Yes and the confirmed path."""


ASKED_ENDS: Final = frozenset({"approved", "declined", "timeout", "stopped", "cancelled"})


def asked_outcome(got: object) -> str:
    """fix-actions: a card's ending as a closed steps-log value (never text): approved, declined, timeout,
    stopped or cancelled (shown but not answered: other input, not shown, a replaced task's card)."""
    if isinstance(got, Halted):
        return "stopped"
    if isinstance(got, Declined):
        return {CancelReason.DECLINED: "declined", CancelReason.TIMEOUT: "timeout",
                CancelReason.STOPPED: "stopped"}.get(got.reason, "cancelled")  # fmt: skip
    return "approved"


class LiveConfirm:
    def __init__(self, queue: ConfirmQueue, session: Session, *, armed: Callable[[], bool], out: Hold,
                 clock: AsyncClock, timing: SpanRecorder | None = None,
                 tier: Callable[[GateDecision], Tier] = must_only,
                 on_end: Callable[[str], None] | None = None) -> None:  # fmt: skip
        self._queue, self._session, self._is_armed = queue, session, armed
        self._out, self._clock, self._timing = out, clock, timing
        self._tier, self._on_end = tier, on_end

    def wants(self, done: Dispatched, action: Action) -> bool:
        decision = done.decision
        if done.event != "held" or type(decision) is not GateDecision or type(action) is not Action:
            return False
        if decision.mode is not Mode.LIVE or decision.outcome not in CONFIRMS:
            return False
        if action.verb not in INPUT_VERBS and action.verb is not Verb.BRING_FORWARD:  # F053: focus change
            return False
        try:
            return self._is_armed() is True
        except Exception:
            return False

    async def resolve(self, action: Action, done: Dispatched) -> Dispatched | Declined | Halted:
        decision = done.decision
        if type(decision) is not GateDecision or action.turn is None:
            raise TypeError("resolve takes the held result of a gate decision for a turn's action")
        session = self._session
        request = ConfirmRequest(agent=action.agent, app=decision.app, target_label=self._label(action),
                                 action=action, action_id=decision.action_id,
                                 decision_id=decision.decision_id, rule_ids=decision.rule_ids,
                                 turn_id=action.turn, tier=self._tier(decision))  # fmt: skip
        released = await session.focus.before_card()  # F053 L5b: home back before the user is asked
        start = self._clock.monotonic()
        code = "error"
        session.hold()
        self._out.hold()
        try:
            result = await self._queue.confirm(decision, request, session.claims, waited=session.mark_waited)
            code = CODES[result.reason] if isinstance(result, Cancelled) else "yes"
        except asyncio.CancelledError:  # the turn was cancelled by a stop while the card was up
            code = "stopped"
            raise
        finally:
            session.release_hold()
            self._out.release()
            self._span(action, start, code)
            self._ended(code)
        if isinstance(result, Cancelled):
            if result.reason in (CancelReason.STOPPED, CancelReason.REPLACED) or session.stopped:
                return Halted()
            return Declined(result.reason)
        if session.stopped:  # a stop between the Yes and the confirmed path: never ticketed
            return Halted()
        if released and not await session.focus.after_yes():  # F053 L5b: back in front through the gate
            return Halted() if session.stopped else Dispatched(None, "denied")
        return await session.submit_confirmed(result, action)

    def _label(self, action: Action) -> str:
        """Untrusted screen text for the card's escaped block only (never a trusted line, F138)."""
        if action.target is None:
            return ""
        info = self._session.resolver.resolve(action.target)
        return (info.label or "") if info is not None else ""

    def _ended(self, code: str) -> None:
        if self._on_end is None:
            return
        try:
            self._on_end(code)
        except Exception:  # a broken hook never changes the card's outcome
            return

    def _span(self, action: Action, start: float, code: str) -> None:
        if self._timing is None:
            return
        ms = max(0.0, self._clock.monotonic() - start) * 1000.0
        try:
            self._timing.span(agent=action.agent.id, span=SPAN, ms=ms, app=action.app.bundle_id, outcome=code)
        except Exception:  # a broken timing log never changes the card's outcome
            return

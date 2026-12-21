"""Confirmation queue (F043 must-approve, F044 heads-up; spec S-5, plan.md 5.4, Q6).

One prompt at a time, FIFO across agents and tiers. A must prompt waits up to TIMEOUT_S for exactly `y`/`Y`;
anything else, end of input, a missing terminal, a prompter error or the timeout cancels (fail closed). The
timeout is enforced here, around any Prompter, with an injected async clock.
A heads-up prompt (only for a request whose rule ids are all on the heads-up allowlist) counts down
COUNTDOWN_S once its card is on screen: `y`/`Y` goes ahead now, anything else cancels, and silence goes
ahead (confirm_heads_up.py). A must request never gets a countdown.

A non-approved answer drops that agent's other queued requests from the same turn and refuses later ones
from that turn (the session also discards the rest of the turn on TurnOutcome.DECLINED, F067/F068).
`cancel_all()` is the stop path (F034): it cancels the active prompt and everything queued, and every later
submit returns cancelled(stopped) at once. Only the stop/session owner re-opens the queue, with the reset
method; nothing on the submit or answer paths ever calls it.

`confirm()` is the gate-ticket path (F037): it asks about one gate decision and, on Yes, hands the queue's
own Approved to `safety.tickets.confirmed`, the only place a ConfirmedDecision can come from (guardrail).
A heads-up request needs a heads-up decision (tier_for), and the result must match the request's tier: a
HeadsUpApproved only for a heads-up request, an Approved only for a must one. Safety checks the tier again.
The session hold (no input dispatched while a prompt is pending) applies to both tiers (F068 wires it).
"""

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from hc.core.claims import ClaimRegistry
from hc.safety.gate import GateDecision
from hc.safety.tickets import ConfirmedDecision, TicketError, approve, confirmed, shows_decided_action
from hc.safety.tiers import Tier, tier_for
from hc.session.confirm_heads_up import heads_up
from hc.session.confirm_render import HEADS_UP_NOTICES, NOTICES, TOO_LARGE, render, too_large
from hc.session.confirm_types import (
    COUNTDOWN_S,
    SHOW_LIMIT_S,
    TIMEOUT_S,
    Answer,
    Approved,
    AsyncClock,
    Cancelled,
    CancelReason,
    ConfirmRequest,
    ConfirmResult,
    HeadsUpApproved,
    LoopClock,
    NoAnswer,
    Prompter,
    TurnOutcome,
    judge,
)

__all__ = [
    "COUNTDOWN_S",
    "SHOW_LIMIT_S",
    "TIMEOUT_S",
    "Answer",
    "Approved",
    "AsyncClock",
    "CancelReason",
    "Cancelled",
    "ConfirmQueue",
    "ConfirmRequest",
    "ConfirmResult",
    "HeadsUpApproved",
    "LoopClock",
    "NoAnswer",
    "Prompter",
    "TurnOutcome",
]


@dataclass(eq=False)
class _Entry:
    request: ConfirmRequest
    future: asyncio.Future[ConfirmResult]
    ask: asyncio.Task[Answer] | None = field(default=None)
    timer: asyncio.Task[None] | None = field(default=None)  # a heads-up countdown


class ConfirmQueue:
    def __init__(self, prompter: Prompter, clock: AsyncClock | None = None) -> None:
        self._prompter = prompter
        self._clock: AsyncClock = clock or LoopClock()
        self._pending: deque[_Entry] = deque()
        self._active: _Entry | None = None
        self._worker: asyncio.Task[None] | None = None
        self._stopped = False
        self._stop_epoch = 0  # moves on every stop; an approval from before a stop is never ticketed
        self._closed_turns: dict[tuple[str, str], CancelReason] = {}

    @property
    def waiting(self) -> int:
        """F153: how many requests wait behind the one being asked (the pop-up shows the count)."""
        return len(self._pending)

    @property
    def idle(self) -> bool:
        """Nothing queued, nothing being asked, no worker running."""
        return not self._pending and self._active is None and (self._worker is None or self._worker.done())

    async def submit(self, request: ConfirmRequest) -> ConfirmResult:
        if type(request) is not ConfirmRequest:
            raise TypeError("submit takes a ConfirmRequest")
        if self._stopped:
            return Cancelled(CancelReason.STOPPED)
        closed = self._closed_turns.get(_turn_key(request))
        if closed is not None:
            return Cancelled(closed)
        entry = _Entry(request, asyncio.get_running_loop().create_future())
        self._pending.append(entry)
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run(), name="confirm-queue")
        try:
            return await entry.future
        except asyncio.CancelledError:
            self._withdraw(entry)
            raise

    async def confirm(
        self, decision: GateDecision, request: ConfirmRequest, claims: ClaimRegistry, *,
        waited: Callable[[], None],
    ) -> ConfirmedDecision | Cancelled:  # fmt: skip
        """Ask about one gate decision; `waited` (F179 (c): the session's `mark_waited`) is called on every
        resolution, Yes, No, timeout, cancel or error: the user looked at a card while the app ran on."""
        try:
            return await self._confirm(decision, request, claims)
        finally:
            waited()

    async def _confirm(
        self, decision: GateDecision, request: ConfirmRequest, claims: ClaimRegistry
    ) -> ConfirmedDecision | Cancelled:
        """Ask about one gate decision; on Yes, turn this queue's own approval into a ConfirmedDecision.

        The approval is never taken from the caller: it is what `submit` resolved for this request, recorded
        in safety as a one-shot approval and consumed by `confirmed`. The app claim is re-checked after the
        wait (F041 note); a moved claim or any other refusal cancels. A stop after the Yes (even once the
        queue is re-opened) kills the ConfirmedDecision before its ticket is issued.

        The request must be about exactly this decision: same ids, agent, app and rule ids, and its
        `action` must be the very Action the gate decided (F138: digest-checked against the gate's record,
        so the card's trusted action line and its text are what would happen). A different action raises;
        a decision with no current record (Rehearsal, evicted, a new key epoch) is cancelled without a
        prompt, since no Yes for it could be ticketed. The target label stays the caller's (F030/F068).
        """
        if type(decision) is not GateDecision or type(request) is not ConfirmRequest:
            raise TypeError("confirm takes a GateDecision and its ConfirmRequest")
        if request.action_id != decision.action_id or request.decision_id != decision.decision_id:
            raise ValueError("the request is not about this decision")
        if request.agent.id != decision.agent.id:
            raise ValueError("the request is not from this decision's agent")
        if request.app != decision.app or request.rule_ids != decision.rule_ids:
            raise ValueError("the request does not show this decision's app and rules")
        if request.tier is Tier.HEADS_UP and tier_for(decision) is not Tier.HEADS_UP:
            raise ValueError("only a heads-up decision may be shown as a heads-up")
        shown = shows_decided_action(decision, request.action)
        if shown is False:
            raise ValueError("the request does not show this decision's action")
        if shown is None:
            return Cancelled(CancelReason.OTHER)
        epoch = self._stop_epoch
        result = await self.submit(request)
        if type(result) is Cancelled:
            return result
        wanted = HeadsUpApproved if request.tier is Tier.HEADS_UP else Approved
        if type(result) is not wanted:
            return Cancelled(CancelReason.OTHER)
        if self._stopped or self._stop_epoch != epoch:
            return Cancelled(CancelReason.STOPPED)

        def still_valid() -> bool:
            return not self._stopped and self._stop_epoch == epoch

        try:
            approve(decision, result)
            return confirmed(decision, result, claims, still_valid=still_valid)
        except TicketError:
            return Cancelled(CancelReason.OTHER)

    def cancel_all(self, reason: CancelReason = CancelReason.STOPPED) -> list[ConfirmRequest]:
        """Stop path: cancel the active prompt and every queued request; refuse new ones until re-opened.
        Returns the requests this call cancelled (active first), for the stop log (F034)."""
        self._stopped = True
        self._stop_epoch += 1
        cancelled: list[ConfirmRequest] = []
        active = self._active
        if active is not None:
            if _resolve(active, Cancelled(reason)):
                cancelled.append(active.request)
            _cancel_tasks(active)
        while self._pending:
            entry = self._pending.popleft()
            if _resolve(entry, Cancelled(reason)):
                cancelled.append(entry.request)
        return cancelled

    def reset(self) -> None:
        """Stop/session owner only (a new Live session after a stop). Never called on submit/answer paths."""
        self._stopped = False
        self._closed_turns.clear()

    def _withdraw(self, entry: _Entry) -> None:
        if entry in self._pending:
            self._pending.remove(entry)
        elif self._active is entry:
            _cancel_tasks(entry)

    async def _run(self) -> None:
        try:
            while self._pending:
                entry = self._pending.popleft()
                if entry.future.done():
                    continue
                self._active = entry
                try:
                    result = await self._prompt(entry)
                except Exception:  # a broken prompter or clock: fail closed, keep serving the queue
                    result = Cancelled(CancelReason.OTHER)
                except asyncio.CancelledError:  # the worker itself was cancelled: this entry is stopped too
                    _resolve(entry, Cancelled(CancelReason.STOPPED))
                    raise
                finally:
                    self._active = None
                _resolve(entry, result)
                if isinstance(result, Cancelled) and result.turn_outcome is TurnOutcome.DECLINED:
                    self._close_turn(entry.request, result.reason)
        except asyncio.CancelledError:
            self.cancel_all()
            raise

    async def _prompt(self, entry: _Entry) -> ConfirmResult:
        request = entry.request
        if too_large(request):
            self._prompter.notice(TOO_LARGE)
            return Cancelled(CancelReason.OTHER)
        if request.tier is Tier.HEADS_UP:
            result = await heads_up(self._prompter, self._clock, request, entry)
            self._prompter.notice(_heads_up_notice(result))
            return result

        def show(width: int) -> str:
            shown = render(request, width)
            assert shown is not None  # size was checked above
            return shown

        ask: asyncio.Task[Answer] = asyncio.create_task(self._prompter.ask(show, request))
        timer = asyncio.create_task(self._clock.sleep(TIMEOUT_S))
        entry.ask = ask
        try:
            await asyncio.wait({ask, timer}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            ask.cancel()
            timer.cancel()
            await asyncio.wait({ask, timer})  # the reader is gone before the next prompt or the stop
            entry.ask = None
            for task in (ask, timer):  # retrieved here, so a failure never logs "exception never retrieved"
                if not task.cancelled():
                    task.exception()
        result = self._outcome(request, ask, timer, entry.future)
        if isinstance(result, Cancelled) and result.reason in NOTICES:
            self._prompter.notice(NOTICES[result.reason])
        return result

    @staticmethod
    def _outcome(
        request: ConfirmRequest,
        ask: asyncio.Task[Answer],
        timer: asyncio.Task[None],
        future: asyncio.Future[ConfirmResult],
    ) -> ConfirmResult:
        if future.done():  # stopped or withdrawn while asking
            return future.result() if not future.cancelled() else Cancelled(CancelReason.STOPPED)
        if timer.done() and not timer.cancelled():
            return Cancelled(CancelReason.TIMEOUT)  # the timeout wins a tie with a late answer
        if ask.cancelled() or ask.exception() is not None:
            return Cancelled(CancelReason.OTHER)
        return judge(request, ask.result())

    def _close_turn(self, request: ConfirmRequest, reason: CancelReason) -> None:
        key = _turn_key(request)
        self._closed_turns[key] = reason
        for entry in [e for e in self._pending if _turn_key(e.request) == key]:
            self._pending.remove(entry)
            _resolve(entry, Cancelled(reason))


def _turn_key(request: ConfirmRequest) -> tuple[str, str]:
    return (request.agent.id, request.turn_id)


def _heads_up_notice(result: ConfirmResult) -> str:
    if type(result) is HeadsUpApproved:
        return HEADS_UP_NOTICES[result.by]
    if type(result) is Cancelled:
        return HEADS_UP_NOTICES[result.reason]
    return HEADS_UP_NOTICES[CancelReason.OTHER]


def _cancel_tasks(entry: _Entry) -> None:
    for task in (entry.ask, entry.timer):
        if task is not None:
            task.cancel()


def _resolve(entry: _Entry, result: ConfirmResult) -> bool:
    if entry.future.done():
        return False
    entry.future.set_result(result)
    return True

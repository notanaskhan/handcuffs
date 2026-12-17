"""Must-approve confirmation queue (F043, spec S-5, plan.md 5.4).

One prompt at a time, FIFO across agents. Each prompt waits up to TIMEOUT_S for exactly `y`/`Y`; anything
else, end of input, a missing terminal, a prompter error or the timeout cancels (fail closed). The timeout
is enforced here, around any Prompter, with an injected async clock.

A non-approved answer drops that agent's other queued requests from the same turn and refuses later ones
from that turn (the session also discards the rest of the turn on TurnOutcome.DECLINED, F067/F068).
`cancel_all()` is the stop path (F034): it cancels the active prompt and everything queued, and every later
submit returns cancelled(stopped) at once. Only the stop/session owner re-opens the queue, with the reset
method; nothing on the submit or answer paths ever calls it.

`confirm()` is the gate-ticket path (F037): it asks about one gate decision and, on Yes, hands the queue's
own Approved to `safety.tickets.confirmed`, the only place a ConfirmedDecision can come from (guardrail).
"""

import asyncio
from collections import deque
from dataclasses import dataclass, field

from hc.core.claims import ClaimRegistry
from hc.safety.gate import GateDecision
from hc.safety.tickets import ConfirmedDecision, TicketError, approve, confirmed
from hc.session.confirm_render import NOTICES, TOO_LARGE, render, too_large
from hc.session.confirm_types import (
    TIMEOUT_S,
    Answer,
    Approved,
    AsyncClock,
    Cancelled,
    CancelReason,
    ConfirmRequest,
    ConfirmResult,
    LoopClock,
    NoAnswer,
    Prompter,
    TurnOutcome,
    judge,
)

__all__ = [
    "TIMEOUT_S",
    "Answer",
    "Approved",
    "AsyncClock",
    "CancelReason",
    "Cancelled",
    "ConfirmQueue",
    "ConfirmRequest",
    "ConfirmResult",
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
        self, decision: GateDecision, request: ConfirmRequest, claims: ClaimRegistry
    ) -> ConfirmedDecision | Cancelled:
        """Ask about one gate decision; on Yes, turn this queue's own approval into a ConfirmedDecision.

        The approval is never taken from the caller: it is what `submit` resolved for this request, recorded
        in safety as a one-shot approval and consumed by `confirmed`. The app claim is re-checked after the
        wait (F041 note); a moved claim or any other refusal cancels. A stop after the Yes (even once the
        queue is re-opened) kills the ConfirmedDecision before its ticket is issued.

        The request must be about exactly this decision: same ids, agent, app and rule ids. The text and
        target label it shows must come from the decided action itself; F030 wires that.
        """
        if type(decision) is not GateDecision or type(request) is not ConfirmRequest:
            raise TypeError("confirm takes a GateDecision and its ConfirmRequest")
        if request.action_id != decision.action_id or request.decision_id != decision.decision_id:
            raise ValueError("the request is not about this decision")
        if request.agent.id != decision.agent.id:
            raise ValueError("the request is not from this decision's agent")
        if request.app != decision.app or request.rule_ids != decision.rule_ids:
            raise ValueError("the request does not show this decision's app and rules")
        epoch = self._stop_epoch
        result = await self.submit(request)
        if not isinstance(result, Approved):
            return result
        if self._stopped or self._stop_epoch != epoch:
            return Cancelled(CancelReason.STOPPED)

        def still_valid() -> bool:
            return not self._stopped and self._stop_epoch == epoch

        try:
            approve(decision, result)
            return confirmed(decision, result, claims, still_valid=still_valid)
        except TicketError:
            return Cancelled(CancelReason.OTHER)

    def cancel_all(self, reason: CancelReason = CancelReason.STOPPED) -> None:
        """Stop path: cancel the active prompt and every queued request; refuse new ones until re-opened."""
        self._stopped = True
        self._stop_epoch += 1
        while self._pending:
            _resolve(self._pending.popleft(), Cancelled(reason))
        active = self._active
        if active is not None:
            _resolve(active, Cancelled(reason))
            if active.ask is not None:
                active.ask.cancel()

    def reset(self) -> None:
        """Stop/session owner only (a new Live session after a stop). Never called on submit/answer paths."""
        self._stopped = False
        self._closed_turns.clear()

    def _withdraw(self, entry: _Entry) -> None:
        if entry in self._pending:
            self._pending.remove(entry)
        elif self._active is entry and entry.ask is not None:
            entry.ask.cancel()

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

        def show(width: int) -> str:
            shown = render(request, width)
            assert shown is not None  # size was checked above
            return shown

        ask: asyncio.Task[Answer] = asyncio.create_task(self._prompter.ask(show))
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


def _resolve(entry: _Entry, result: ConfirmResult) -> None:
    if not entry.future.done():
        entry.future.set_result(result)

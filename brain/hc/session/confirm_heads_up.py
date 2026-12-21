"""One heads-up prompt (F044, spec S-5, plan.md 5.4, Q6): a COUNTDOWN_S countdown with Cancel / Now.

The ConfirmQueue runs this for a request whose tier is HEADS_UP, which the request allows only for rule ids
on the heads-up allowlist (hc.safety.tiers); a must request never comes here.

- The countdown runs on the queue's injected clock and starts when the prompter calls `shown()`, once the
  whole card is on screen; a card not shown within SHOW_LIMIT_S cancels. `shown()` is one-shot and belongs to
  this prompt only: a second call, or a call after the prompt ended, does nothing.
- An answer before `shown()` cancels (even `y`). After it, only exactly `y`/`Y` goes ahead now; anything else
  cancels (judge_heads_up). An answer wins a tie with the countdown.
- At expiry the prompter must still show the card on our foreground terminal (`visible()`), and the countdown
  must not have taken much longer than COUNTDOWN_S on the clock (a suspend, Ctrl-Z): otherwise it cancels.
- A stop or a withdrawn submit resolves the entry's future first; that always wins.
"""

import asyncio
from typing import Any, Protocol

from hc.safety.tiers import Proceed
from hc.session.confirm_render import render_heads_up
from hc.session.confirm_types import (
    COUNTDOWN_S,
    JUMP_SLACK_S,
    SHOW_LIMIT_S,
    Answer,
    AsyncClock,
    Cancelled,
    CancelReason,
    ConfirmRequest,
    ConfirmResult,
    HeadsUpApproved,
    Prompter,
    judge_heads_up,
)


class Slot(Protocol):
    """The queue entry's handles, so a stop or a withdraw can cancel this prompt's tasks."""

    future: asyncio.Future[ConfirmResult]
    ask: asyncio.Task[Answer] | None
    timer: asyncio.Task[None] | None


class _Shown:
    """This prompt's one-shot `shown()` callback."""

    def __init__(self, clock: AsyncClock) -> None:
        self._clock = clock
        self.event = asyncio.Event()
        self.at: float | None = None
        self.live = True

    def __call__(self) -> None:
        if self.live and self.at is None:
            self.at = self._clock.monotonic()
            self.event.set()


async def heads_up(
    prompter: Prompter, clock: AsyncClock, request: ConfirmRequest, slot: Slot
) -> ConfirmResult:
    def show(width: int) -> str:
        card = render_heads_up(request, width)
        assert card is not None  # size was checked by the queue
        return card

    shown = _Shown(clock)
    ask: asyncio.Task[Answer] = asyncio.create_task(prompter.countdown(show, shown, request))
    limit: asyncio.Task[None] = asyncio.create_task(clock.sleep(SHOW_LIMIT_S))
    seen: asyncio.Task[bool] = asyncio.create_task(shown.event.wait())
    slot.ask = ask
    tasks: list[asyncio.Task[Any]] = [ask, limit, seen]
    timer: asyncio.Task[None] | None = None
    expiry: ConfirmResult | None = None
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if shown.at is not None and not ask.done() and not slot.future.done():
            limit.cancel()
            timer = asyncio.create_task(clock.sleep(COUNTDOWN_S))
            slot.timer = timer
            tasks.append(timer)
            await asyncio.wait({ask, timer}, return_when=asyncio.FIRST_COMPLETED)
            ran_out = timer.done() and not timer.cancelled()  # a cancelled countdown never goes ahead
            if ran_out and not ask.done() and not slot.future.done():
                expiry = _expired(request, shown.at, prompter, clock)  # the card is still up: check it now
    finally:
        shown.live = False
        for task in tasks:
            task.cancel()
        await asyncio.wait(tasks)  # the reader is gone before the next prompt or the stop
        slot.ask = None
        slot.timer = None
        for task in tasks:  # retrieved here, so a failure never logs "exception never retrieved"
            if not task.cancelled():
                task.exception()
    return _outcome(request, ask, shown, slot, expiry)


def _outcome(
    request: ConfirmRequest,
    ask: asyncio.Task[Answer],
    shown: _Shown,
    slot: Slot,
    expiry: ConfirmResult | None,
) -> ConfirmResult:
    future = slot.future
    if future.done():  # stopped or withdrawn while asking
        return future.result() if not future.cancelled() else Cancelled(CancelReason.STOPPED)
    if shown.at is None:
        return Cancelled(CancelReason.OTHER)  # never on screen, or answered before it was
    if ask.done() and not ask.cancelled():
        if ask.exception() is not None:
            return Cancelled(CancelReason.OTHER)
        return judge_heads_up(request, ask.result())  # an answer wins a tie with the countdown
    return expiry if expiry is not None else Cancelled(CancelReason.OTHER)


def _expired(
    request: ConfirmRequest, shown_at: float, prompter: Prompter, clock: AsyncClock
) -> ConfirmResult:
    try:
        jumped = clock.monotonic() - shown_at > COUNTDOWN_S + JUMP_SLACK_S
        visible = prompter.visible() is True
    except Exception:  # a broken prompter or clock never goes ahead
        return Cancelled(CancelReason.OTHER)
    if jumped or not visible:
        return Cancelled(CancelReason.OTHER)
    return HeadsUpApproved(request.action_id, request.decision_id, Proceed.EXPIRY)

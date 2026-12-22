"""The confirmation pop-up's Prompter (F153, ADR 0053): the app tree's ConfirmQueue asks through this.

One card at a time (the queue serialises). `ask` / `countdown` mint a fresh card id (`cnf_` + 20 random
alphanumerics), send one `confirm_show` (hc.app.confirm_card) and wait for that card's answer; on every path
the `finally` retires the id and sends one `confirm_close` (a stop's is `stopped`: the app hides every card on
it, Rev 2.1 R8). The answer is a typed PanelAnswer or a NoAnswer, never bytes; the queue's one judge decides.

What the app sends is checked here, first match wins (fail closed; contract Rev 2 R2/R3):
- r6: a reply for a retired card id is dropped (fixed stderr line), the active card is untouched;
- r5: a second reply for the active card is ignored;
- r1: a reply for any other id cancels the active card (UNAVAILABLE: Cancelled(OTHER)); none active: dropped;
- r2: its action_id / decision_id must be the request's;
- r3: the card must be shown (the app's `confirm_view{shown}`) and not hidden now;
- r4: `yes` / `now` must come at least ARM_S after the latest `shown`.
A `confirm_view` for any card but the active one is ignored. A must card not shown within SHOW_LIMIT_S
cancels. A heads-up card's countdown starts at its first `shown` (`shown()`); any `hidden` after that cancels
it for good, and `visible()` (the countdown's expiry check) is true only while it is shown and never hidden.

Nothing here opens a file or a terminal, and nothing logs card text (G-B5, G-C8 canary). `notice` is a no-op:
the app shows its own fixed close reasons.
"""

import asyncio
import secrets
import string
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final

from hc.app.confirm_card import CloseReason, card_close, card_show
from hc.app.confirm_messages import ConfirmReply, ConfirmView
from hc.core.action import Action, Verb
from hc.safety.gate import GateContext
from hc.safety.hard_deny import launch_target
from hc.safety.tiers import Tier
from hc.session.confirm_types import (
    COUNTDOWN_S,
    SHOW_LIMIT_S,
    TIMEOUT_S,
    Answer,
    AsyncClock,
    ConfirmRequest,
    NoAnswer,
    PanelAnswer,
)

ARM_S: Final = 0.5  # the brain's dwell; the app arms at ARM_MS = 600 (R14 b)
STALE: Final = "hc: session: stale confirmation reply"
_ALPHABET: Final = string.ascii_letters + string.digits
_ARMED: Final = (PanelAnswer.YES, PanelAnswer.NOW)
_CLOSE: Final[dict[PanelAnswer, CloseReason]] = {
    PanelAnswer.YES: "approved", PanelAnswer.NOW: "now", PanelAnswer.NO: "declined",
    PanelAnswer.CANCEL: "declined", PanelAnswer.EXPIRED: "timeout",
}  # fmt: skip


def launch_for(ctx: Callable[[], GateContext]) -> Callable[[Action], str | None]:
    """F138 (b): a launch card's trusted bundle id is the gate's own resolution (never the planner's name),
    casefolded for display only (F192 D10: the card's pattern is lowercase; the ticket keeps the exact id)."""

    def launch(action: Action) -> str | None:
        if action.verb is not Verb.LAUNCH:
            return None
        bundle = launch_target(action, ctx())[0]
        return bundle.casefold() if bundle is not None else None

    return launch


def new_card_id() -> str:
    return "cnf_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


@dataclass(eq=False)
class _Card:
    id: str
    request: ConfirmRequest
    answer: asyncio.Future[Answer]
    started: float
    shown_cb: Callable[[], None] | None  # heads-up: the queue's one-shot `shown()`
    first_shown: asyncio.Event = field(default_factory=asyncio.Event)
    first_at: float | None = None
    shown_at: float | None = None  # the latest `shown`
    visible: bool = False
    ever_hidden: bool = False
    judged: bool = False


class AppPrompter:
    def __init__(self, *, send: Callable[[bytes], None], clock: AsyncClock, task: str,
                 stopped: Callable[[], bool], err: Callable[[str], None],
                 launch: Callable[[Action], str | None] = lambda _: None,
                 retired: set[str] | None = None,
                 replaced: Callable[[], bool] = lambda: False) -> None:  # fmt: skip
        self._send, self._clock, self._task = send, clock, task
        self._stopped, self._err, self._launch = stopped, err, launch
        self._replaced = replaced  # F185: this card's task was replaced (the close says so)
        self.waiting: Callable[[], int] = lambda: 0  # set to the queue's `waiting` once the queue exists
        self._active: _Card | None = None
        # The tree's retired card ids (AppTasks owns the set, so a late reply from an earlier task is r6).
        self._retired: set[str] = retired if retired is not None else set()

    @property
    def active(self) -> str | None:
        return None if self._active is None else self._active.id

    # --- Prompter ---------------------------------------------------------------------------------------

    async def ask(self, show: Callable[[int], str], request: ConfirmRequest) -> Answer:
        return await self._run(request, None)

    async def countdown(
        self, show: Callable[[int], str], shown: Callable[[], None], request: ConfirmRequest
    ) -> Answer:
        return await self._run(request, shown)

    def visible(self) -> bool:
        card = self._active
        return card is not None and card.visible and not card.ever_hidden and not self._stopped()

    def notice(self, line: str) -> None:
        return None  # the app renders its own fixed close reasons (R14 e)

    # --- the app's messages -----------------------------------------------------------------------------

    def on_view(self, view: ConfirmView) -> None:
        card = self._active
        if card is None or view.card != card.id or card.answer.done():
            return
        if view.state == "hidden":
            card.visible, card.ever_hidden = False, True
            if card.request.tier is Tier.HEADS_UP and card.first_at is not None:
                self._settle(card, NoAnswer.UNAVAILABLE)  # a heads-up hidden once never goes ahead
            return
        now = self._clock.monotonic()
        card.visible, card.shown_at = True, now
        if card.first_at is None:
            card.first_at = now
            card.first_shown.set()
            if card.shown_cb is not None:
                card.shown_cb()

    def on_reply(self, reply: ConfirmReply) -> None:
        card = self._active
        if reply.card in self._retired or card is None:  # r6 (and nothing active)
            self._err(STALE)
            return
        if reply.card == card.id and card.judged:  # r5
            return
        card.judged = True
        if reply.card != card.id:  # r1
            self._settle(card, NoAnswer.UNAVAILABLE)
            return
        request = card.request
        if reply.action_id != str(request.action_id) or reply.decision_id != request.decision_id:  # r2
            self._settle(card, NoAnswer.UNAVAILABLE)
            return
        if card.shown_at is None or not card.visible:  # r3
            self._settle(card, NoAnswer.UNAVAILABLE)
            return
        answer = PanelAnswer(reply.answer)
        if answer in _ARMED and self._clock.monotonic() - card.shown_at < ARM_S:  # r4
            self._settle(card, NoAnswer.UNAVAILABLE)
            return
        self._settle(card, answer)

    # --- one card ---------------------------------------------------------------------------------------

    async def _run(self, request: ConfirmRequest, shown: Callable[[], None] | None) -> Answer:
        if self._active is not None:  # the queue serialises; a second card at once is a bug: fail closed
            return NoAnswer.UNAVAILABLE
        card = _Card(new_card_id(), request, asyncio.get_running_loop().create_future(),
                     self._clock.monotonic(), shown)  # fmt: skip
        line = card_show(request, card=card.id, task=self._task, waiting=self._waiting(),
                         launch=self._launch_of(request.action))  # fmt: skip
        if line is None:
            return NoAnswer.UNAVAILABLE
        self._active = card
        reason: CloseReason = "cancelled"
        try:
            self._send(line)
            answer = await self._answer(card)
            if type(answer) is PanelAnswer:
                reason = _CLOSE[answer]
            return answer
        except asyncio.CancelledError:
            reason = self._why_cancelled(card)
            raise
        finally:
            self._active = None
            self._retired.add(card.id)
            if not card.answer.done():
                card.answer.cancel()
            self._send(card_close(card.id, reason))

    async def _answer(self, card: _Card) -> Answer:
        if card.request.tier is Tier.HEADS_UP:  # the queue's heads_up() runs the show limit and countdown
            return await card.answer
        limit: asyncio.Future[None] = asyncio.ensure_future(self._clock.sleep(SHOW_LIMIT_S))
        seen: asyncio.Future[bool] = asyncio.ensure_future(card.first_shown.wait())
        waiters: set[asyncio.Future[Any]] = {limit, seen, card.answer}
        try:
            await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
            if not card.answer.done() and not card.first_shown.is_set():
                self._settle(card, NoAnswer.UNAVAILABLE)  # never on screen: nobody could answer it
        finally:
            for waiter in (limit, seen):
                waiter.cancel()
        return await card.answer

    def _why_cancelled(self, card: _Card) -> CloseReason:
        """Display only: the queue already judged it (a stop, the queue's own timeout, a heads-up expiry)."""
        if self._stopped():
            return "stopped"
        if self._replaced():
            return "replaced"
        elapsed = self._clock.monotonic() - card.started
        if card.request.tier is Tier.HEADS_UP:
            if card.first_at is not None and self.visible() and \
                    self._clock.monotonic() - card.first_at >= COUNTDOWN_S:  # fmt: skip
                return "expiry"
            return "cancelled"
        return "timeout" if elapsed >= TIMEOUT_S else "cancelled"

    def _settle(self, card: _Card, answer: Answer) -> None:
        if not card.answer.done():
            card.answer.set_result(answer)

    def _waiting(self) -> int:
        try:
            return int(self.waiting())
        except Exception:
            return 0

    def _launch_of(self, action: Action) -> str | None:
        try:
            return self._launch(action)
        except Exception:
            return None

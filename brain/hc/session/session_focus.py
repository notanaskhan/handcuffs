"""The session's bring-forward state (F053, ADR 0037; split out of session.py, contract Rev 3 § 3.8).

- `ask_first`: the agent's "ask before bringing apps forward" toggle (profile schema 3, Q11 off; `hc run
  --ask-before-bring-forward` can only turn it on). Session copies it into the GateContext.
- `count`: the bring-forward counter (FocusCount), per (agent, app).
- `tried_apps`: one bring-forward per app per task (F193 D3; never fights the user: a second off-stage view of
  the same app means they moved it). Never cleared by a move; reset at task start.
- `hold`: what the client keeps in front until the task ends (the human's R1 decision, 2026-12-18).
- `release`: at every turn end (run_once's `finally`, before the run disarms; also when stopped: the client
  answers `none` if a stop path already gave home back) one `bring_back`, the only scope that sends it
  (F048 guardrail RESTORE_MESSAGES). Bounded by BRING_BACK_TIMEOUT_S; `home_bundle_id` never reaches here.
"""

import asyncio
import contextlib
import json
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from hc.act.bring_forward import BRING_BACK_TIMEOUT_S, bring_back_message
from hc.core.clock import Clock
from hc.core.ids import ActionId, AgentId
from hc.core.spans import SpanRecorder
from hc.session import run_text as text
from hc.telemetry.focus_count import FocusCount

log = logging.getLogger("hc.session.focus")
SEND_LIMIT_S = 1.0  # the bring_back write itself (a stuck socket never holds the turn's end)


@dataclass(frozen=True, slots=True)
class Hold:
    agent: str
    action_id: str
    app_name: str
    bundle_id: str
    since_ns: int


class FocusState:
    def __init__(self, *, ask_first: bool) -> None:
        if type(ask_first) is not bool:
            raise TypeError("ask_before_bring_forward must be a bool")
        self.ask_first = ask_first
        self.count = FocusCount()
        self.hold: Hold | None = None
        self.tried_apps: set[str] = set()  # casefolded bundle ids brought forward in this task
        self.not_needed = False  # set by the post-card re-check (E12): on screen, nothing to bring
        self.rebrings = 0  # security review L5b: re-brings after a confirm card, capped per task
        self.last_back: tuple[str | None, str | None] | None = None  # the last bring_back's (status, reason)
        self.input_brings = 0  # interact (input_front): brings for keys this task
        self.for_input = False  # interact: the rebring running now is input_front's (its own cap)
        self.unclickable: set[str] = set()  # pointer-click: taps that failed with the app in front
        self.needs_front: set[str] = set()  # pointer-click: taps that failed maybe not in front
        self._card_release: Callable[[], Awaitable[None]] | None = None
        self._card_rebring: Callable[..., Awaitable[bool]] | None = None

    def card_hooks(
        self, *, release: Callable[[], Awaitable[None]], rebring: Callable[..., Awaitable[bool]]
    ) -> None:
        """Set per task by run_once: what a confirm card does around a hold (security review L5b)."""
        self._card_release, self._card_rebring = release, rebring

    async def before_card(self) -> bool:
        """A card is about to ask the user: end the hold first, so the user answers in their own app (never
        a takeover) and home is back. True iff a hold was released (the Yes then has to bring it back)."""
        if self.hold is None or self._card_release is None:
            return False
        await self._card_release()
        return True

    async def after_yes(self) -> bool:
        """The card said Yes after a hold was released: a fresh gated bring-forward puts the app back in
        front, or False (with its own clear line) and nothing is done."""
        if self.last_back == ("left_alone", "user_moved"):  # the user moved away: never pull it back
            return self._card_rebring is not None and await self._card_rebring(refuse=True)
        return self._card_rebring is not None and await self._card_rebring()

    def has_rebring(self) -> bool:
        return self._card_rebring is not None

    async def rebring_now(self) -> bool:
        """interact (input_front): the run's gated rebring, for a keys action."""
        return self._card_rebring is not None and await self._card_rebring()

    def tried(self, bundle_id: str) -> bool:
        return bundle_id.casefold() in self.tried_apps

    def new_task(self) -> None:
        self.tried_apps = set()
        self.not_needed, self.rebrings, self.last_back = False, 0, None
        self.input_brings = 0
        self.unclickable, self.needs_front = set(), set()

    async def release(self, sender: Any, *, out: Any, clock: Clock, timing: SpanRecorder | None) -> None:
        """Send one `bring_back` for the hold, if any, and print what happened. Never raises (bar cancel)."""
        hold, self.hold = self.hold, None
        send = sender.bound_send() if sender is not None else None
        if hold is None or sender is None or send is None:
            return
        results = sender.bring_results
        future = results.expect(hold.agent, hold.action_id, "bring_back")
        start = clock.monotonic_ns()
        message = bring_back_message(hold.agent, hold.action_id, f"msg_{secrets.token_hex(12)}", start)
        try:
            await asyncio.wait_for(send(message), SEND_LIMIT_S)
        except Exception as err:  # not written: the client's own stop or peer-loss path gives home back
            log.warning("bring_back not sent: %s", type(err).__name__)
            results.forget(hold.agent, hold.action_id, "bring_back")
            out(text.bf_back_no_answer(hold.app_name))
            return
        answer = None
        with contextlib.suppress(TimeoutError):
            answer = await asyncio.wait_for(asyncio.shield(future), BRING_BACK_TIMEOUT_S)
        results.forget(hold.agent, hold.action_id, "bring_back")
        self._report(hold, answer, out, clock, start, timing)

    def _report(self, hold: Hold, answer: Any, out: Any, clock: Clock, start: int,
                timing: SpanRecorder | None) -> None:  # fmt: skip
        now = clock.monotonic_ns()
        status = None if answer is None else answer.body.status
        reason = None if answer is None else answer.body.reason
        self.last_back = (status, reason)
        line = text.bf_back_line(hold.app_name, status, reason)
        if line:
            out(line)
        out(json.dumps({"event": "bring_back_result", "action_id": hold.action_id, "agent": hold.agent,
                        "status": status or "no_answer", "reason": reason,
                        "held_ms": max(0, now - hold.since_ns) / 1e6}, sort_keys=True,
                       ensure_ascii=True, separators=(",", ":")))  # fmt: skip
        if timing is None:
            return
        outcome = {"restored": "ok", None: "timeout"}.get(status, "cancelled")
        try:
            timing.span(agent=AgentId(hold.agent), span="bring_back", ms=max(0, now - start) / 1e6,
                        action=ActionId(hold.action_id), app=hold.bundle_id, outcome=outcome,
                        focus_change=status == "restored")  # fmt: skip
        except Exception as err:
            log.warning("bring_back span not recorded: %s", type(err).__name__)


async def release_bounded(focus: FocusState, sender: Any, *, out: Any, clock: Clock,
                          timing: SpanRecorder | None) -> None:  # fmt: skip
    """The turn's end: the release runs to its own bound even when the turn is being cancelled; the
    cancellation is re-raised after it (contract Rev 3 § 3.2)."""
    task = asyncio.ensure_future(focus.release(sender, out=out, clock=clock, timing=timing))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        with contextlib.suppress(Exception, asyncio.CancelledError):
            await asyncio.wait_for(asyncio.shield(task), SEND_LIMIT_S + BRING_BACK_TIMEOUT_S + 0.5)
        raise

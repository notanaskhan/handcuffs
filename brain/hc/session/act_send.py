"""Sending acts and waiting for their results (F049, docs/sprints/F049.md § 1.2-1.3, Rev 2 V3/V11).

`Session.submit` / `submit_confirmed` hand every Dispatched to `ActSender.deliver` inside the per-agent
lock, so at most one act per agent is in flight. Anything that isn't `ready` passes through unchanged.
For a `ready` act, in this order:
1. the result future is registered (a reply delivered while the write drains is never lost);
2. synchronously, with no await before the write (F034 note, guardrail tests/guardrails/act_send.py): the
   run's stop switch, then the ticket's expiry on the brain's clock. Either one: the act is taken out of the
   outbox, nothing is written, a fixed `denied:` line;
3. `send(act)`: BrainServer.send writes before its first suspension point and accepts only an outbox act,
   once. "Written" means `send` returned; only then is `acting:` printed. A raising send: denied, no wait;
4. the `act_result` (Router → `ActResults.deliver`, agent and action id must match), within
   RESULT_TIMEOUT_S; a stop resolves every pending wait at once (`halt`, registered on the StopSwitch).
One fixed `result:` line and one JSON record follow. Nothing in them comes from the client except closed
enum values: `readback` (screen text) is never printed or logged. Anything but `verified` ends the turn.
F062 (ADR 0048): a text act gets an undo journal entry before step 2's checks, with no await before the
write; any failure to record means not sent (`act.journal_refused`). The entry is settled exactly once:
from F061's effect when the result comes back, else not_applied (never written) or uncertain (a raising
send, a cancel or an error once the write had started). The record gains only `journal` (a closed value).
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from functools import partial
from typing import Any

from hc.act.bring_forward import BRING_RESULT_TIMEOUT_S, BringResults
from hc.act.dispatcher import Dispatched
from hc.act.journal import UndoJournal as UndoJournal  # re-exported for cli.run_cmd (cli may not import act)
from hc.core.clock import Clock
from hc.core.ids import ActionId, AgentId
from hc.core.printable import safe_text
from hc.core.spans import SpanRecorder
from hc.safety.stopped import STOPPED
from hc.safety.tickets import TICKET_TTL_NS
from hc.session.act_journal import settle_abandoned, settle_result
from hc.session.overlay_send import OverlaySender
from hc.wire.codec import ActResult, Message
from hc.wire.outbox import ActOutbox

log = logging.getLogger("hc.session.act_send")
LAUNCH_WAIT_S = 1.5  # the client's longest effect (F049 Rev 2 V3)
RESULT_TIMEOUT_S = TICKET_TTL_NS / 1e9 + LAUNCH_WAIT_S + 1.0  # 4.5 s: the client's worst case plus margin
TICKET_REFUSED = "gate.ticket_refused"
JOURNAL_REFUSED = "act.journal_refused"  # F062: no undo entry, no act
NO_ANSWER = "no_answer"
BRING_NOT_SENT = "not sent: nothing was brought forward"
BRING_STOPPED = "stopped"  # a stop ended the bring-forward wait (the client restores home itself)
RESULT_LINES = {
    "verified": "result: done (checked)",
    "unverifiable": "result: may have happened (couldn't check)",
    NO_ANSWER: "result: no answer from the app helper; it may have acted; looking again first",
    STOPPED: "result: stopped; it may have acted before the stop",
}
Send = Callable[[Message], Awaitable[None]]
Key = tuple[str, str]


class ActResults:
    """One future per (agent, action_id) in flight. The Router's `deliver` is synchronous and never raises."""

    def __init__(self) -> None:
        self._pending: dict[Key, asyncio.Future[ActResult | None]] = {}
        self.dropped = 0  # unknown, late or duplicate results (counts only)
        self.foreign = 0  # a result for a pending action id from another agent

    def expect(self, agent: str, action_id: str) -> asyncio.Future[ActResult | None]:
        future: asyncio.Future[ActResult | None] = asyncio.get_running_loop().create_future()
        self._pending[(agent, action_id)] = future
        return future

    def forget(self, agent: str, action_id: str) -> None:
        future = self._pending.pop((agent, action_id), None)
        if future is not None and not future.done():
            future.cancel()

    def deliver(self, message: ActResult) -> None:
        key = (message.agent, message.body.action_id)
        future = self._pending.get(key)
        if future is None:
            if any(k[1] == key[1] for k in self._pending):
                self.foreign += 1
            else:
                self.dropped += 1
            return
        if future.done():
            self.dropped += 1
            return
        future.set_result(message)

    def resolve_all(self) -> None:
        """A stop or a disconnect: every wait ends now (None = no answer, the stop outcome)."""
        for future in self._pending.values():
            if not future.done():
                future.set_result(None)


class ActSender:
    def __init__(
        self, *, send: Send | None = None, stopped: Callable[[], bool], clock: Clock, outbox: ActOutbox,
        arm_id: Callable[[], str | None], emit: Callable[[str], None], timing: SpanRecorder | None = None,
        results: ActResults | None = None, timeout_s: float = RESULT_TIMEOUT_S, overlay: bool = False,
        journal: UndoJournal,
    ) -> None:  # fmt: skip
        """`overlay` (F053): the client's hello announced `overlay`; a bring-forward also shows a notice.
        `journal` (F062): required, so no sender can send a text act without an undo entry."""
        if not isinstance(journal, UndoJournal):
            raise TypeError("ActSender needs the session's UndoJournal")
        self._journal = journal
        self._send, self._stopped, self._clock = send, stopped, clock
        self._session_stopped: Callable[[], bool] = _not_stopped  # F185: the current Session's halt (`watch`)
        self.outbox, self.arm_id = outbox, arm_id  # the Dispatcher's two F049 inputs
        self._emit, self._timing = emit, timing
        self.results = results if results is not None else ActResults()
        self._result_wait_s = timeout_s
        self.bring_results = BringResults()  # F053: bring_forward_done / bring_back_done, apart from acts
        self._bring_wait_s = BRING_RESULT_TIMEOUT_S
        self.overlay = OverlaySender(clock=clock, stopped=stopped, announced=overlay)  # F069: cursor + notice
        if send is not None:
            self.overlay.bind(send)
        self._written: tuple[Any, Dispatched] | None = None  # F061: (action, act) written, no result yet

    @property
    def journal(self) -> UndoJournal:
        """F062: the session's undo journal (F063 reads it; Session.aclose clears it)."""
        return self._journal

    def bound_send(self) -> Send | None:
        """F053: the turn end's bring_back (session_focus) writes through the same bound send."""
        return self._send

    def show_overlay(self, on: bool) -> None:
        """F053: whether the client's hello announced `overlay` (set once the client said hello)."""
        self.overlay.announce(on)

    def bind(self, send: Send) -> None:
        """The server's send, once the client said hello (the run's `body`)."""
        self._send = send
        self.overlay.bind(send)

    def halt(self) -> None:
        """StopSwitch registration (Halting): nothing built is ever sent; every wait ends at once."""
        self.outbox.clear()
        self.results.resolve_all()
        self.bring_results.resolve_all()

    def watch(self, stopped: Callable[[], bool]) -> None:
        """F185 (Rev 2 R5): the Session now using this sender adds its own halt (a task replaced while an act
        was
        being built: the act is never written). Every check reads the run's stop and the current session's; a
        later session (the next task, built after this one unwound) takes its place."""
        self._session_stopped = stopped

    def now_ns(self) -> int:
        """vision-core: the sender's clock, for an input's expiry check (hc.cu.send)."""
        return self._clock.monotonic_ns()

    def is_stopped(self) -> bool:
        return self._is_stopped()

    def emit(self, line: str) -> None:
        self._emit(line)

    def _is_stopped(self) -> bool:
        try:
            return self._stopped() is not False or self._session_stopped() is not False
        except Exception:
            return True  # fail closed

    async def deliver(self, done: Dispatched, action: Any = None) -> Dispatched:
        if done.bring is not None:
            return await self._deliver_bring(done)  # F053
        act = done.act  # built only by the dispatcher, from a GateTicket (act_producer guardrail)
        if done.event != "ready" or act is None or done.acting is None:
            return done
        agent, action_id = act.agent, act.body.action_id
        await self.overlay.move(agent, done.cursor)  # F069: the cursor first (awaited, so before the checks)
        future = self.results.expect(agent, action_id)
        # No await from here to the write (F034): the journal entry, the stop and expiry checks, the write.
        try:
            self._journal.record(act, self._clock.monotonic_ns())  # F062: before anything can be written
        except Exception:  # Rev 2 R3: any failure means no act; nothing from the exception is printed
            return self._not_sent(done, act, JOURNAL_REFUSED)
        written = False
        try:
            if self._is_stopped():
                return self._not_sent(done, act, STOPPED)
            if self._clock.monotonic_ns() > act.body.expires_ns:
                return self._not_sent(done, act, TICKET_REFUSED)
            start = self._clock.monotonic_ns()
            send = self._send
            if send is None:
                return self._not_sent(done, act, TICKET_REFUSED)
            self._written = (action, replace(done, sent=True, status=STOPPED))  # F061: set before the write
            written = True
            try:
                await send(act)
            except (
                Exception
            ) as err:  # NotConnected, WrongDirection, OSError: not written (or not known to be)
                self._written = None
                log.warning("act not sent: %s", type(err).__name__)
                return self._not_sent(done, act, STOPPED if self._is_stopped() else TICKET_REFUSED)
            human, record = done.acting
            self._emit(human)
            self._emit(record)
            status, reason, act_us, range_, via = await self._wait(future)
            self._written = None
            self.results.forget(agent, action_id)
            journal = settle_result(self._journal, agent, action_id, status, reason, act_us, range_)
            self._result(agent, action_id, status, reason, act_us, journal)
            self._spans(agent, action_id, start, status, act_us)
            return replace(done, sent=True, status=status, reason=reason, act_us=act_us, via=via)
        finally:  # Rev 2 R2: a cancel or an error still settles the entry (then propagates)
            settle_abandoned(self._journal, agent, action_id, written=written)

    async def _wait(
        self, future: asyncio.Future[ActResult | None]
    ) -> tuple[str, str | None, int | None, tuple[int, int] | None, str | None]:
        try:
            answer = await asyncio.wait_for(asyncio.shield(future), self._result_wait_s)
        except TimeoutError:
            return NO_ANSWER, None, None, None, None
        if answer is None:
            return STOPPED, None, None, None, None
        body = answer.body
        proven = None if body.range is None else (body.range.location, body.range.length)
        return body.status, body.reason, body.act_us, proven, body.via  # pointer-click: the rung that acted

    def take_written(self) -> tuple[Any, Dispatched] | None:
        """F061 (F062 reuses it): the act that was written but whose result never reached its caller (a
        tracked stop cancelled the wait). Once: prints the stopped `result:` line and returns (action, the act
        as `stopped`), or None."""
        written, self._written = self._written, None
        if written is None:
            return None
        act = written[1].act
        if act is not None:
            self._result(act.agent, act.body.action_id, STOPPED, None, None)
        return written

    def _not_sent(self, done: Dispatched, act: Any, rule: str) -> Dispatched:
        self.outbox.discard(act)
        self.results.forget(act.agent, act.body.action_id)
        self._emit(f"denied: {rule}  (not sent)")
        self._emit(_json({"event": "denied", "action_id": act.body.action_id, "agent": act.agent,
                          "rule_ids": [rule], "outcome": "deny"}))  # fmt: skip
        return replace(done, event="denied", act=None, ticket=None, acting=None)

    def _result(
        self, agent: str, action_id: str, status: str, reason: str | None, act_us: int | None,
        journal: str | None = None,
    ) -> None:  # fmt: skip
        if status in RESULT_LINES:
            line = RESULT_LINES[status]
        elif status == "failed":
            line = f"result: not done ({reason})"
        else:
            line = f"result: refused ({reason})"
        self._emit(line)
        record: dict[str, object] = {"event": "result", "action_id": action_id, "agent": agent,
                                     "status": status, "reason": reason, "act_us": act_us}  # fmt: skip
        if journal is not None:
            record["journal"] = journal  # F062: a closed value; never the range or any text
        self._emit(_json(record))

    def _spans(self, agent: str, action_id: str, start: int, status: str, act_us: int | None) -> None:
        if self._timing is None:
            return
        outcome = status if status in ("verified", "failed", "unverifiable", "refused") else "timeout"
        if status == STOPPED:
            outcome = "stopped"
        ms = max(0, self._clock.monotonic_ns() - start) / 1e6
        try:
            self._timing.span(agent=AgentId(agent), span="dispatch", ms=ms, action=ActionId(action_id),
                              outcome=outcome)  # fmt: skip
            if act_us is not None:
                self._timing.span(agent=AgentId(agent), span="app_response", ms=act_us / 1000,
                                  action=ActionId(action_id), outcome=outcome)  # fmt: skip
        except Exception as err:  # a timing failure never changes the act's outcome
            log.warning("act span not recorded: %s", type(err).__name__)

    # --- F053: bring_forward -------------------------------------------------------------------------------

    async def _deliver_bring(self, done: Dispatched) -> Dispatched:
        """Overlay notice (awaited, so before the checks), then the act's order: register, stop, expiry,
        disclose, write, wait; one record, one span; the overlay cleared on every path after it was shown."""
        message = done.bring
        if done.event != "ready" or message is None or done.acting is None or done.decision is None:
            return done
        agent, action_id = message.agent, message.body.action_id
        app = safe_text(done.decision.app.name, 40)  # security review L1: escaped like every printed name
        shown = await self._notice(agent, f"Bringing {app} forward until this task is done")
        try:
            future = self.bring_results.expect(agent, action_id, "bring_forward")
            # No await from here to the write (F034): the stop and expiry checks and `send`'s own write.
            if self._is_stopped():
                return self._bring_not_sent(done, message, STOPPED, disclosed=False)
            if self._clock.monotonic_ns() > message.body.expires_ns:
                return self._bring_not_sent(done, message, TICKET_REFUSED, disclosed=False)
            send = self._send
            if send is None:
                return self._bring_not_sent(done, message, TICKET_REFUSED, disclosed=False)
            human, record = done.acting
            self._emit(human)  # disclosed before the write: never an unannounced focus change
            self._emit(record)
            start = self._clock.monotonic_ns()
            try:
                await send(message)
            except Exception as err:
                log.warning("bring_forward not sent: %s", type(err).__name__)
                rule = STOPPED if self._is_stopped() else TICKET_REFUSED
                return self._bring_not_sent(done, message, rule, disclosed=True)
            status, reason, return_us = await self._bring_wait(future)
            self.bring_results.forget(agent, action_id, "bring_forward")
            self._bring_record(agent, action_id, done, start, status, reason, return_us)
            return replace(done, sent=True, status=status, reason=reason, return_us=return_us)
        finally:
            if shown:
                await self._notice(agent, None)

    async def _notice(self, agent: str, notice: str | None) -> bool:
        """The overlay notice (F070 renders it), only when the client announced `overlay`; never raises. F069:
        through the agent's overlay state, so the notice keeps the cursor."""
        return await self.overlay.notice(agent, notice)

    async def _bring_wait(self, future: asyncio.Future[Any]) -> tuple[str, str | None, int | None]:
        try:
            answer = await asyncio.wait_for(asyncio.shield(future), self._bring_wait_s)
        except TimeoutError:
            return NO_ANSWER, None, None
        if answer is None:
            return BRING_STOPPED, None, None
        body = answer.body  # home_bundle_id is dropped here: nothing reads it (ADR 0037)
        return body.status, body.reason, body.return_us

    def _bring_not_sent(self, done: Dispatched, message: Any, rule: str, *, disclosed: bool) -> Dispatched:
        self.outbox.discard(message)
        self.bring_results.forget(message.agent, message.body.action_id, "bring_forward")
        self._emit(BRING_NOT_SENT if disclosed else f"denied: {rule}  (not sent)")
        self._emit(_json({"event": "denied", "action_id": message.body.action_id, "agent": message.agent,
                          "rule_ids": [rule], "outcome": "deny"}))  # fmt: skip
        return replace(done, event="denied", bring=None, ticket=None, acting=None)

    def _bring_record(self, agent: str, action_id: str, done: Dispatched, start: int, status: str,
                      reason: str | None, return_us: int | None) -> None:  # fmt: skip
        answered = status not in (NO_ANSWER, BRING_STOPPED)
        focus = (return_us is not None) if answered else None
        self._emit(_json({"event": "bring_forward_result", "action_id": action_id, "agent": agent,
                          "status": status, "reason": reason, "focus_change": focus,
                          "return_us": return_us}))  # fmt: skip
        if self._timing is None or done.decision is None:
            return
        outcome = status if answered else ("stopped" if status == BRING_STOPPED else "timeout")
        ms = max(0, self._clock.monotonic_ns() - start) / 1e6
        try:
            span = partial(
                self._timing.span,
                agent=AgentId(agent),
                span="bring_forward",
                ms=ms,
                action=ActionId(action_id),
                app=done.decision.app.bundle_id,
                outcome=outcome,
            )
            span() if focus is None else span(focus_change=focus)  # unknown: no field at all
        except Exception as err:
            log.warning("bring_forward span not recorded: %s", type(err).__name__)


def _json(record: dict[str, object]) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _not_stopped() -> bool:
    return False

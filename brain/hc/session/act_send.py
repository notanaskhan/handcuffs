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
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.clock import Clock
from hc.core.ids import ActionId, AgentId
from hc.core.spans import SpanRecorder
from hc.safety.stopped import STOPPED
from hc.safety.tickets import TICKET_TTL_NS
from hc.wire.codec import ActResult, Message
from hc.wire.outbox import ActOutbox

log = logging.getLogger("hc.session.act_send")
LAUNCH_WAIT_S = 1.5  # the client's longest effect (F049 Rev 2 V3)
RESULT_TIMEOUT_S = TICKET_TTL_NS / 1e9 + LAUNCH_WAIT_S + 1.0  # 4.5 s: the client's worst case plus margin
TICKET_REFUSED = "gate.ticket_refused"
NO_ANSWER = "no_answer"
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
        results: ActResults | None = None, timeout_s: float = RESULT_TIMEOUT_S,
    ) -> None:  # fmt: skip
        self._send, self._stopped, self._clock = send, stopped, clock
        self.outbox, self.arm_id = outbox, arm_id  # the Dispatcher's two F049 inputs
        self._emit, self._timing = emit, timing
        self.results = results if results is not None else ActResults()
        self._result_wait_s = timeout_s

    def bind(self, send: Send) -> None:
        """The server's send, once the client said hello (the run's `body`)."""
        self._send = send

    def halt(self) -> None:
        """StopSwitch registration (Halting): nothing built is ever sent; every wait ends at once."""
        self.outbox.clear()
        self.results.resolve_all()

    def _is_stopped(self) -> bool:
        try:
            return self._stopped() is not False
        except Exception:
            return True  # fail closed

    async def deliver(self, done: Dispatched) -> Dispatched:
        act = done.act  # built only by the dispatcher, from a GateTicket (act_producer guardrail)
        if done.event != "ready" or act is None or done.acting is None:
            return done
        agent, action_id = act.agent, act.body.action_id
        future = self.results.expect(agent, action_id)
        # No await from here to the write (F034): the stop and expiry checks and `send`'s own write.
        if self._is_stopped():
            return self._not_sent(done, act, STOPPED)
        if self._clock.monotonic_ns() > act.body.expires_ns:
            return self._not_sent(done, act, TICKET_REFUSED)
        start = self._clock.monotonic_ns()
        send = self._send
        if send is None:
            return self._not_sent(done, act, TICKET_REFUSED)
        try:
            await send(act)
        except Exception as err:  # NotConnected, WrongDirection, OSError: not written (or not known to be)
            log.warning("act not sent: %s", type(err).__name__)
            return self._not_sent(done, act, STOPPED if self._is_stopped() else TICKET_REFUSED)
        human, record = done.acting
        self._emit(human)
        self._emit(record)
        status, reason, act_us = await self._wait(future)
        self.results.forget(agent, action_id)
        self._result(agent, action_id, status, reason, act_us)
        self._spans(agent, action_id, start, status, act_us)
        return replace(done, sent=True, status=status, reason=reason)

    async def _wait(self, future: asyncio.Future[ActResult | None]) -> tuple[str, str | None, int | None]:
        try:
            answer = await asyncio.wait_for(asyncio.shield(future), self._result_wait_s)
        except TimeoutError:
            return NO_ANSWER, None, None
        if answer is None:
            return STOPPED, None, None
        body = answer.body
        return body.status, body.reason, body.act_us

    def _not_sent(self, done: Dispatched, act: Any, rule: str) -> Dispatched:
        self.outbox.discard(act)
        self.results.forget(act.agent, act.body.action_id)
        self._emit(f"denied: {rule}  (not sent)")
        self._emit(_json({"event": "denied", "action_id": act.body.action_id, "agent": act.agent,
                          "rule_ids": [rule], "outcome": "deny"}))  # fmt: skip
        return replace(done, event="denied", act=None, ticket=None, acting=None)

    def _result(
        self, agent: str, action_id: str, status: str, reason: str | None, act_us: int | None
    ) -> None:
        if status in RESULT_LINES:
            line = RESULT_LINES[status]
        elif status == "failed":
            line = f"result: not done ({reason})"
        else:
            line = f"result: refused ({reason})"
        self._emit(line)
        self._emit(_json({"event": "result", "action_id": action_id, "agent": agent, "status": status,
                          "reason": reason, "act_us": act_us}))  # fmt: skip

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


def _json(record: dict[str, object]) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))

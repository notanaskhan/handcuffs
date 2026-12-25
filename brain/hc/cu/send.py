"""vision-core: writing one ticketed `input` and waiting for its `input_result` (the act path's order, F049).

Anything but a `ready` Dispatched carrying an `input` passes through untouched. For a ready one, in order: the
overlay cursor glides to the hit's screen point (awaited, so before the checks); the result future is
registered; then with no await before the write: the run's stop, the ticket's expiry on the brain's clock,
`send(input)` (BrainServer.send accepts only an outbox message, once); `acting:` is printed only after the
write; then the answer within RESULT_TIMEOUT_S, a stop ending the wait at once. Nothing from the client is
printed but closed enum values.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.cu.client import wait
from hc.session.act_send import RESULT_TIMEOUT_S, ActSender
from hc.session.cu_replies import CuReplies
from hc.wire.codec import InputResult
from hc.wire.common import Point

log = logging.getLogger("hc.cu.send")
STOPPED, NOT_SENT, NO_ANSWER = "stopped", "gate.ticket_refused", "no_answer"


@dataclass(frozen=True, slots=True)
class Sent:
    status: str  # done | failed | refused | stopped | not_sent | no_answer
    reason: str | None = None
    ms: int | None = None
    files: Any = None  # ADR 0079: a `files` step's FileOutcome (facts, listing, undo record)
    changed: bool | None = None  # ADR 0082: the client's "did the front window change" for a done step
    integration: Any = None  # ADR 0085: an `integration` step's IntegrationOutcome
    stale_why: str | None = None  # v1.24: the client's closed sub-cause of a `stale` refusal
    map: Any = None  # v1.25: a `map_act` step's MapOutcome (outcome, effect seen, route, timings)


async def deliver(acts: ActSender, done: Dispatched, replies: CuReplies, cursor: Point | None,
                  wait_s: float | None = None) -> Sent:  # fmt: skip
    """`wait_s`: the answer wait (default RESULT_TIMEOUT_S; ADR 0085: an integration step may wait on the
    macOS permission prompt the first time). A stop still ends the wait at once."""
    message = done.input
    if done.event != "ready" or message is None or done.acting is None:
        return Sent("not_sent")
    agent, action_id = message.agent, message.body.action_id
    await acts.overlay.move(agent, cursor)
    future = replies.expect_input(agent, action_id)
    try:
        # No await from here to the write (F034): the stop and expiry checks, the write.
        if acts.is_stopped():
            return _not_sent(acts, message, STOPPED)
        if acts.now_ns() > message.body.expires_ns:
            return _not_sent(acts, message, NOT_SENT)
        send = acts.bound_send()
        if send is None:
            return _not_sent(acts, message, NOT_SENT)
        try:
            await send(message)
        except Exception as err:  # NotConnected, WrongDirection, OSError
            log.warning("input not sent: %s", type(err).__name__)
            return _not_sent(acts, message, STOPPED if acts.is_stopped() else NOT_SENT)
        human, record = done.acting
        acts.emit(human)
        acts.emit(record)
        answer = await wait(future, RESULT_TIMEOUT_S if wait_s is None else wait_s, acts.is_stopped)
        if not isinstance(answer, InputResult):
            return Sent(STOPPED if acts.is_stopped() else NO_ANSWER)
        body = answer.body
        acts.emit(_json({"event": "result", "action_id": action_id, "agent": agent, "status": body.status,
                          "reason": body.reason, "ms": body.ms}))  # fmt: skip
        return Sent(
            body.status,
            body.reason,
            body.ms,
            body.files,
            body.changed,
            body.integration,
            body.stale_why,
            body.map,
        )
    finally:
        replies.forget_input(agent, action_id)


def _not_sent(acts: ActSender, message: Any, rule: str) -> Sent:
    acts.outbox.discard(message)
    acts.emit(f"denied: {rule}  (not sent)")
    acts.emit(_json({"event": "denied", "action_id": message.body.action_id, "agent": message.agent,
                      "rule_ids": [rule], "outcome": "deny"}))  # fmt: skip
    return Sent("stopped" if rule == STOPPED else "not_sent", rule)


def _json(record: dict[str, object]) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))

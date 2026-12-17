"""The brain half of the arm handshake (F136, ADR 0023): send `arm`, wait for the client's `arm_result`.

Fail closed: `ArmOutcome(True, None)` only for an `arm_result{armed}` whose `reply_to` is the pending arm's
id, within one ARM_RESULT_TIMEOUT_S deadline that starts before the send, with the stop switch still clear.
Everything else is refused. Precedence: stopped > the client's reason > timeout (a result and the deadline
in the same loop turn: the result). A brain-side refusal after `arm` went out (timeout, stop, cancel) is
followed by one best-effort `disarm`, bounded by DISARM_SEND_TIMEOUT_S, on a tracked task (`drain()` awaits
it); while it is in flight a new request is `busy`, so a stale disarm never lands after a newer arm.

F036 is the one caller (`hc.session.live_arm.arm_live`, tests/guardrails/arm_path.py). Any exception after
`arm` may have gone out, and a failed send (the write may have landed), also owe the `disarm` ("error"). An
ArmOutcome is a value: this module touches no gate, dispatcher, ticket or session.
"""

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

from hc.core.clock import Clock
from hc.wire.codec import Arm, ArmResult, Disarm, Message
from hc.wire.common import SESSION_AGENT
from hc.wire.session import ArmBody, ArmRefusal, DisarmBody, DisarmReason

log = logging.getLogger("hc.session.arming")
ARM_RESULT_TIMEOUT_S = 1.0
DISARM_SEND_TIMEOUT_S = 0.1
WIRE_MAJOR = 1
BrainRefusal = Literal["timeout", "peer_unsupported", "send_failed", "busy", "stopped"]
Send = Callable[[Message], Awaitable[None]]
Sleep = Callable[[float], Awaitable[None]]


class PeerHello(Protocol):
    """What the exchange reads from the client's hello (hc.server.SessionHandle has both)."""

    @property
    def minor(self) -> int: ...

    @property
    def types(self) -> frozenset[str]: ...


@dataclass(frozen=True, slots=True)
class ArmOutcome:
    armed: bool
    reason: ArmRefusal | BrainRefusal | None
    # F049: the `arm` the client accepted (its reply_to); armed outcomes only. Not compared: the outcome is
    # armed/reason; the id is what LiveState binds tickets to.
    arm_id: str | None = field(default=None, compare=False)


def _retrieve(task: asyncio.Future[None]) -> None:
    if not task.cancelled():
        task.exception()


def _refused(reason: ArmRefusal | BrainRefusal) -> ArmOutcome:
    return ArmOutcome(False, reason)


class ArmExchange:
    def __init__(self, *, clock: Clock, sleep: Sleep, stopped: Callable[[], bool]) -> None:
        self._clock, self._sleep, self._stopped = clock, sleep, stopped
        self._pending: tuple[str, asyncio.Future[ArmResult | None]] | None = None
        self._disarms: set[asyncio.Task[None]] = set()  # strong references: a cancel never drops one
        self.dropped = 0  # arm_results that matched nothing pending (count only, never their content)

    @property
    def pending(self) -> bool:
        return self._pending is not None

    def _id(self) -> str:
        return f"msg_{secrets.token_hex(12)}"

    def disarm_message(self, reason: DisarmReason) -> Disarm:
        return Disarm(v=WIRE_MAJOR, id=self._id(), agent=SESSION_AGENT, ts_ns=self._clock.monotonic_ns(),
                      type="disarm", body=DisarmBody(reason=reason))  # fmt: skip

    async def request(self, send: Send, peer: PeerHello) -> ArmOutcome:
        if self._stopped():
            return _refused("stopped")
        if peer.minor < 1 or "arm_result" not in peer.types:
            return _refused("peer_unsupported")
        if self._pending is not None or self._disarms:
            return _refused("busy")
        arm = Arm(v=WIRE_MAJOR, id=self._id(), agent=SESSION_AGENT, ts_ns=self._clock.monotonic_ns(),
                  type="arm", body=ArmBody())  # fmt: skip
        slot: asyncio.Future[ArmResult | None] = asyncio.get_running_loop().create_future()
        self._pending = (arm.id, slot)  # before the send: a reply delivered inside `send` is kept
        timer = asyncio.ensure_future(self._sleep(ARM_RESULT_TIMEOUT_S))  # one deadline: send + reply
        sender = asyncio.ensure_future(send(arm))
        sender.add_done_callback(_retrieve)  # a failure after the outcome is decided is never "unretrieved"
        try:
            outcome, disarm = await self._wait(slot, timer, sender)
        except asyncio.CancelledError:
            self._disarm_later(send, "stop" if self._stopped() else "error")
            raise
        except Exception:  # F036 (F136 security review a): the client may have armed; disarm, then re-raise
            self._disarm_later(send, "stop" if self._stopped() else "error")
            raise
        finally:
            self._pending = None
            for task in (timer, sender, slot):
                task.cancel()
        if disarm is not None:  # refused on the brain side after `arm` went out
            self._disarm_later(send, disarm)
        return outcome

    async def _wait(
        self,
        slot: asyncio.Future[ArmResult | None],
        timer: asyncio.Future[None],
        sender: asyncio.Future[None],
    ) -> tuple[ArmOutcome, DisarmReason | None]:
        """The outcome, and the disarm the brain owes the client (None: the client refused or armed)."""
        waiting: set[asyncio.Future[ArmResult | None] | asyncio.Future[None]] = {slot, timer, sender}
        while True:
            await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
            if self._stopped() or (slot.done() and slot.result() is None):
                return _refused("stopped"), "stop"
            if slot.done():
                answer = slot.result()
                assert answer is not None
                if answer.body.status == "armed":
                    return ArmOutcome(True, None, answer.body.reply_to), None
                return _refused(answer.body.reason or "unavailable"), None
            if sender.done() and (sender.cancelled() or sender.exception() is not None):
                err = None if sender.cancelled() else sender.exception()
                log.warning("arm not sent: %s", type(err).__name__)
                return _refused("send_failed"), "error"  # F036: the write may have reached the client
            if timer.done():
                return _refused("timeout"), "error"
            waiting.discard(sender)  # sent; keep waiting for the reply or the deadline

    def deliver(self, message: ArmResult) -> None:
        """The Router's one call (synchronous, never raises). Anything that isn't the answer to the pending
        arm is dropped and counted."""
        pending = self._pending
        if (
            pending is None
            or pending[1].done()
            or message.agent != SESSION_AGENT
            or (message.body.reply_to != pending[0])
        ):
            self.dropped += 1
            return
        pending[1].set_result(message)

    def on_stop(self) -> None:
        """Synchronous: a pending wait ends at once as `stopped` (F036 calls it from the run's stop path)."""
        pending = self._pending
        if pending is not None and not pending[1].done():
            pending[1].set_result(None)

    def disarm(self, send: Send, reason: DisarmReason) -> None:
        """F036: the one best-effort `disarm` (tracked, bounded by DISARM_SEND_TIMEOUT_S; `drain()` awaits
        it). Synchronous; needs a running loop. Never raises."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # no running loop: nothing can be sent anyway
            log.warning("disarm not scheduled: no running loop")
            return
        self._disarm_later(send, reason)

    def _disarm_later(self, send: Send, reason: DisarmReason) -> None:
        task = asyncio.ensure_future(self._disarm(send, reason))
        self._disarms.add(task)
        task.add_done_callback(self._disarms.discard)

    async def _disarm(self, send: Send, reason: DisarmReason) -> None:
        sending = asyncio.ensure_future(send(self.disarm_message(reason)))
        bound = asyncio.ensure_future(self._sleep(DISARM_SEND_TIMEOUT_S))
        try:
            await asyncio.wait({sending, bound}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (sending, bound):
                task.cancel()
            await asyncio.gather(sending, bound, return_exceptions=True)
        if sending.done() and not sending.cancelled() and sending.exception() is not None:
            log.warning("disarm not sent: %s", type(sending.exception()).__name__)

    async def drain(self) -> None:
        """Await every outstanding best-effort disarm (each is bounded by DISARM_SEND_TIMEOUT_S)."""
        while self._disarms:
            await asyncio.wait(set(self._disarms))

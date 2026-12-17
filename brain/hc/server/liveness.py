"""Session liveness (F033, plan.md section 3: heartbeat both ways, every 500 ms; 2 missed -> peer lost).

The brain sends its own heartbeat every `interval_s` once a client is authenticated, so the client can
tell a silent brain from a quiet one. It watches the client's heartbeats: when none has been read for
`timeout_s`, the connection is closed with reason `heartbeat_missed`, which emits the same `disconnected`
event as an EOF (F034's `peer_lost` stop).

Stall tolerance:
- time the reader spends inside the message handler is added back (`paused`), so only the peer's
  silence counts, never our own slow handler;
- when the watchdog finds the deadline passed it first yields to the reader twice (beats may be waiting
  in the socket), and if it woke late (at least one interval after the deadline: our own loop was stalled)
  it re-arms once for one more interval before declaring loss. One that wakes on time declares loss.
A client that is truly silent for `timeout_s` ends the session.
"""

import asyncio
import contextlib
import secrets
from collections.abc import Awaitable, Callable

from hc.core.clock import Clock
from hc.wire.codec import Heartbeat, Message
from hc.wire.common import SESSION_AGENT
from hc.wire.session import HeartbeatBody

HEARTBEAT_INTERVAL_S = 0.5
PEER_TIMEOUT_S = 1.0
Sleep = Callable[[float], Awaitable[None]]


def heartbeat(seq: int, ts_ns: int) -> Heartbeat:
    """The brain's heartbeat: `agt_session`, `tap: null` (the tap is the client's)."""
    return Heartbeat(v=1, id=f"msg_{secrets.token_hex(12)}", agent=SESSION_AGENT, ts_ns=ts_ns,
                     type="heartbeat",
                     body=HeartbeatBody(seq=seq, tap=None))  # fmt: skip


class Liveness:
    def __init__(self, *, clock: Clock, sleep: Sleep, interval_s: float, timeout_s: float) -> None:
        self._clock, self._sleep = clock, sleep
        self._interval_ns = int(interval_s * 1e9)
        self._timeout_ns = int(timeout_s * 1e9)
        self._last_ns = clock.monotonic_ns()
        self._paused_at: int | None = None
        self.missed = False

    def beat(self) -> None:
        """A client heartbeat was read."""
        self._last_ns = self._clock.monotonic_ns()

    def pause(self) -> None:
        """The reader is entering the message handler."""
        self._paused_at = self._clock.monotonic_ns()

    def resume(self) -> None:
        """The handler returned: its time doesn't count as the peer's silence."""
        if self._paused_at is not None:
            self._last_ns += max(0, self._clock.monotonic_ns() - self._paused_at)
            self._paused_at = None

    def _silent_ns(self) -> int:
        now = self._clock.monotonic_ns()
        if self._paused_at is not None:  # mid-handler: the deadline is frozen
            return self._paused_at - self._last_ns
        return now - self._last_ns

    async def send_loop(self, send: Callable[[Message], Awaitable[None]]) -> None:
        """Sends a heartbeat every interval until the session refuses it."""
        seq = 0
        while True:
            await self._sleep(self._interval_ns / 1e9)
            try:
                await send(heartbeat(seq, self._clock.monotonic_ns()))
            except Exception:  # NotConnected, a closed transport: the session is ending
                return
            seq += 1

    async def watch(self, on_missed: Callable[[], None]) -> None:
        """Returns after calling `on_missed` once, when the client's heartbeats stopped."""
        grace_for: int | None = None  # the `_last_ns` a one-time grace was granted for
        grace_until = 0
        while True:
            silent = self._silent_ns()
            deadline_left = self._timeout_ns - silent
            if grace_for == self._last_ns:
                deadline_left = max(deadline_left, grace_until - self._clock.monotonic_ns())
            if deadline_left > 0:
                await self._sleep(deadline_left / 1e9)
                continue
            late = -deadline_left >= self._interval_ns and grace_for != self._last_ns
            for _ in range(2):  # let the reader take beats already in the socket
                await asyncio.sleep(0)
            if self._silent_ns() < self._timeout_ns:
                continue
            if late:
                grace_for, grace_until = self._last_ns, self._clock.monotonic_ns() + self._interval_ns
                continue
            self.missed = True
            on_missed()
            return


async def cancel(*tasks: asyncio.Task[None] | None) -> None:
    for task in tasks:
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

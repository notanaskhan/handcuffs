"""Sending the character cursor and the overlay notice (F069, docs/sprints/F069.md § 3.3-3.4, Rev 2
R2.12-R2.14; F053's notice moved here; ADR 0049).

- Only when the client announced `overlay` in its hello (`announce`) and the session's send is bound.
- `move` goes out right before an act's write (ActSender.deliver), never once the run is stopped. The point
  is the target's frame centre; with none, the agent's last point; with neither, nothing is sent.
- One overlay per call: one socket write, no reply awaited. Every failure is logged by type name only and
  never raised: the overlay never changes an act, a refusal or a result.
- `hide_bounded` (turn start and turn end) waits at most HIDE_LIMIT_S, survives a cancel and re-raises it.
- The point never reaches a log line, a record or a span (I-8).
"""

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Awaitable, Callable
from typing import Any, Final

from hc.act.bring_forward import overlay_message
from hc.act.overlay_state import AgentOverlay, OverlayState
from hc.core.clock import Clock
from hc.wire.common import Point

log = logging.getLogger("hc.session.overlay_send")
HIDE_LIMIT_S: Final = 0.1
MOVE_LIMIT_S: Final = 0.05  # security review L4: a slow overlay write never holds an act past its ticket
Send = Callable[[Any], Awaitable[None]]


class OverlaySender:
    def __init__(self, *, clock: Clock, stopped: Callable[[], bool], announced: bool = False) -> None:
        self._clock, self._stopped = clock, stopped
        self._send: Send | None = None
        self._announced = announced is True
        self.state = OverlayState()

    def bind(self, send: Send) -> None:
        self._send = send

    def announce(self, on: bool) -> None:
        """Whether the client's hello listed `overlay`."""
        self._announced = on is True

    @property
    def announced(self) -> bool:
        return self._announced

    async def move(self, agent: str, point: Point | None) -> bool:
        if not self._can_send() or self._is_stopped():
            return False
        target = point if point is not None else self.state.of(agent).last
        if target is None:
            return False
        task = asyncio.ensure_future(self._write(agent, self.state.moved(agent, target)))
        try:
            return await asyncio.wait_for(asyncio.shield(task), MOVE_LIMIT_S)
        except TimeoutError:
            log.warning("overlay move not confirmed: TimeoutError")
            return False

    async def notice(self, agent: str, notice: str | None) -> bool:
        """F053's bring-forward notice; True when shown (a failed show still asks for its clear)."""
        if not self._can_send():
            return False
        sent = await self._write(agent, self.state.noticed(agent, notice))
        return sent or notice is not None

    async def hide(self, agent: str) -> bool:
        if not self._can_send():
            return False
        return await self._write(agent, self.state.hidden(agent))

    async def hide_bounded(self, agent: str) -> None:
        """At most HIDE_LIMIT_S; a cancel during it still lets the hide finish (bounded), then re-raises."""
        task = asyncio.ensure_future(self.hide(agent))
        try:
            await asyncio.wait_for(asyncio.shield(task), HIDE_LIMIT_S)
        except asyncio.CancelledError:
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), HIDE_LIMIT_S)
            raise
        except Exception as err:  # a timeout or anything else: the turn goes on
            log.warning("overlay hide not confirmed: %s", type(err).__name__)

    def _can_send(self) -> bool:
        return self._announced and self._send is not None

    def _is_stopped(self) -> bool:
        try:
            return self._stopped() is not False
        except Exception:
            return True  # fail closed: no cursor move

    async def _write(self, agent: str, state: AgentOverlay) -> bool:
        send = self._send
        if send is None:
            return False
        try:
            now = self._clock.monotonic_ns()
            await send(
                overlay_message(agent, state.notice, f"msg_{secrets.token_hex(12)}", now, cursor=state.cursor)
            )
        except Exception as err:
            log.warning("overlay not sent: %s", type(err).__name__)
            return False
        return True


async def hide_cursor(acts: Any, agent: str) -> None:
    """F069: the turn's start and end (run_once.run_turn): the agent's cursor hidden, bounded. No sender:
    nothing."""
    overlay = getattr(acts, "overlay", None)
    if isinstance(overlay, OverlaySender):
        await overlay.hide_bounded(agent)

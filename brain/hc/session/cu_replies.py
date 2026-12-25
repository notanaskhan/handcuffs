"""vision-core: the client's answers to `screen`, `hit_test` (by the request's message id) and `input` (by
agent and action id), each to the one waiting future. Owned by the run's Inbox, fed by the Router
(synchronous, never raises). Unknown, late, duplicate or foreign answers are dropped and counted; a stop
resolves every wait at once with None.

vision-p2 (ADR 0076): the client's `user_activity` (sent at most every 250 ms while the stop tap sees input
that isn't ours) is noted here as the brain's own monotonic time (`user_at`), so the computer-use loop can
pause at once and resume after the user has been idle (hc.cu.yield_wait)."""

import asyncio
import time
from typing import Any

from hc.wire.codec import HitResult, InputResult, MapResult, ScreenResult

Key = tuple[str, str]


class CuReplies:
    def __init__(self) -> None:
        self._by_id: dict[Key, asyncio.Future[Any]] = {}  # (agent, request message id)
        self._inputs: dict[Key, asyncio.Future[Any]] = {}  # (agent, action id)
        self.dropped = 0
        self.user_at: float | None = None  # time.monotonic() of the last user_activity

    def note_user(self) -> None:
        """The user moved, clicked or typed (the client's `user_activity`)."""
        self.user_at = time.monotonic()

    def expect(self, agent: str, message_id: str) -> asyncio.Future[Any]:
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._by_id[(agent, message_id)] = future
        return future

    def expect_input(self, agent: str, action_id: str) -> asyncio.Future[Any]:
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._inputs[(agent, action_id)] = future
        return future

    def forget(self, agent: str, message_id: str) -> None:
        self._cancel(self._by_id.pop((agent, message_id), None))

    def forget_input(self, agent: str, action_id: str) -> None:
        self._cancel(self._inputs.pop((agent, action_id), None))

    @staticmethod
    def _cancel(future: asyncio.Future[Any] | None) -> None:
        if future is not None and not future.done():
            future.cancel()

    def deliver(self, message: Any) -> None:
        if isinstance(message, ScreenResult | HitResult | MapResult):
            future = self._by_id.get((message.agent, message.body.reply_to))
        elif isinstance(message, InputResult):
            future = self._inputs.get((message.agent, message.body.action_id))
        else:
            future = None
        if future is None or future.done():
            self.dropped += 1
            return
        future.set_result(message)

    def resolve_all(self) -> None:
        for future in [*self._by_id.values(), *self._inputs.values()]:
            if not future.done():
                future.set_result(None)

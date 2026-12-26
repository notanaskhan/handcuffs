"""vision-core: the brain's two read-only requests to the client, `screen` and `hit_test` (no ticket: they
post nothing), and the wait for their answers (CuReplies, fed by the Router). Each wait ends at its
timeout, at a stop (polled every 50 ms) or at the answer, whichever comes first; None means no usable
answer."""

import asyncio
import secrets
from collections.abc import Awaitable, Callable
from typing import Any

from hc.core.clock import Clock
from hc.session.cu_replies import CuReplies
from hc.wire.codec import HitResult, HitTest, Map, MapResult, Screen, ScreenResult
from hc.wire.cu import HitTestBody, Region, ScreenBody, ShotPoint
from hc.wire.map import MapBody

SCREEN_TIMEOUT_S = 4.0
HIT_TIMEOUT_S = 1.5
MAP_TIMEOUT_S = 5.0  # v1.25: waking a page may take up to 3 s
POLL_S = 0.05


async def wait(future: asyncio.Future[Any], timeout_s: float, stopped: Callable[[], bool]) -> Any:
    """The future's value, or None on timeout or stop."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout_s
    while not future.done():
        if stopped() or loop.time() >= end:
            return None
        await asyncio.wait({future}, timeout=min(POLL_S, max(0.0, end - loop.time())))
    return None if future.cancelled() else future.result()


class CuClient:
    def __init__(self, send: Callable[[Any], Awaitable[None]], replies: CuReplies, agent: str, clock: Clock,
                 stopped: Callable[[], bool]) -> None:  # fmt: skip
        self._send, self._replies, self._agent, self._clock, self._stopped = (
            send,
            replies,
            agent,
            clock,
            stopped,
        )

    @property
    def replies(self) -> CuReplies:
        return self._replies

    def _id(self) -> str:
        return f"msg_{secrets.token_hex(12)}"

    async def _ask(self, message: Any, timeout_s: float) -> Any:
        future = self._replies.expect(self._agent, message.id)
        try:
            await self._send(message)
            return await wait(future, timeout_s, self._stopped)
        except Exception:  # NotConnected, WrongDirection: no answer
            return None
        finally:
            self._replies.forget(self._agent, message.id)

    async def screen(self, purpose: str = "turn",
                     region: tuple[int, int, int, int] | None = None) -> ScreenResult | None:  # fmt: skip
        box = None if region is None else Region(x0=region[0], y0=region[1], x1=region[2], y1=region[3])
        message = Screen(v=1, id=self._id(), agent=self._agent, ts_ns=self._clock.monotonic_ns(),
                         type="screen",
                         body=ScreenBody(purpose=purpose, region=box))  # type: ignore[arg-type]  # fmt: skip
        got = await self._ask(message, SCREEN_TIMEOUT_S)
        return got if isinstance(got, ScreenResult) else None

    async def hit(self, shot_id: str, point: tuple[int, int] | None) -> HitResult | None:
        at = None if point is None else ShotPoint(x=point[0], y=point[1])
        message = HitTest(v=1, id=self._id(), agent=self._agent, ts_ns=self._clock.monotonic_ns(),
                          type="hit_test", body=HitTestBody(shot_id=shot_id, point=at))  # fmt: skip
        got = await self._ask(message, HIT_TIMEOUT_S)
        return got if isinstance(got, HitResult) else None

    async def map(
        self,
        text: str | None = None,
        boxes: bool = False,
        lists: bool = False,
        beyond: bool = False,
        menus: bool = False,
        plain: bool = False,
        also: str | None = None,
    ) -> MapResult | None:
        """v1.25: the front app's live map (read-only, no ticket); v1.26 `lists`: with ancestry and texts;
        v1.27 `beyond`: the named search also outside the visible part; v1.29 `menus`: the menu bar too;
        v1.30 `plain`: named elements that list no AXPress too (hover triggers, drag ends), `also`: a second
        named search."""
        message = Map(v=1, id=self._id(), agent=self._agent, ts_ns=self._clock.monotonic_ns(), type="map",
                      body=MapBody(text=text, boxes=boxes, lists=lists, beyond=beyond, menus=menus,
                                   plain=plain, also=also))  # fmt: skip
        got = await self._ask(message, MAP_TIMEOUT_S)
        return got if isinstance(got, MapResult) else None

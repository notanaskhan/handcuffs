"""One held, warmed planner route per app tree (F102, ADR 0043; docs/sprints/F102.md § 0.7, Rev 2 R8/R9).

In an app tree every task builds its own route, so a warm at the push-to-talk press would warm a pool the task
never uses. `WarmRoute` holds the route a press built until the next task for the same app takes it:
- `warm(app)`: build the route once (the tree's own factory), keep it only if every client in its pool was
  issued by the pool, warm it (planner, then decisions) and (re)start the idle timer. A second press for the
  same app reuses it and warms again; a press for another app closes it and builds a fresh one.
- `take(app)`: hand it over once, for the same app only; a different app closes it (an unused warm connection
  never serves another app's task).
- closed after IDLE_S unused, or by `aclose()` at the tree's end. Never two held routes.
A factory Outcome (no usable route) holds nothing; voice still works, the task builds its own route later.
"""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any, Final

from hc.session.observe_once import Outcome

IDLE_S: Final = 60.0
Schedule = Callable[[float, Callable[[], None]], Any]


class WarmRoute:
    def __init__(self, factory: Callable[[], Any], *, warm: Callable[[Any, str], None],
                 issued: Callable[[Any], bool], schedule: Schedule | None = None,
                 idle_s: float = IDLE_S) -> None:  # fmt: skip
        self._factory, self._warm, self._issued = factory, warm, issued
        self._schedule = schedule
        self._idle_s = idle_s
        self._route: Any = None
        self._app: str | None = None
        self._timer: Any = None
        self._closed = False
        self._closing: set[asyncio.Task[None]] = set()

    def warm(self, app: str) -> None:
        if self._closed:
            return
        if self._route is not None and self._app != app:
            self._drop()
        if self._route is None:
            route = self._factory()
            if isinstance(route, Outcome):
                return
            if not self._issued(route):
                self._close_later(route)
                return
            self._route, self._app = route, app
        with contextlib.suppress(Exception):  # a warm problem never costs the route
            self._warm(self._route, app)
        self._restart_timer()

    def peek(self, app: str) -> Any:
        """The held route for `app` without taking it (vision-p2: the early opening uses its provider)."""
        return self._route if self._app == app else None

    def take(self, app: str) -> Any:
        if self._route is None:
            return None
        if self._app != app:
            self._drop()
            return None
        route, self._route, self._app = self._route, None, None
        self._cancel_timer()
        return route

    async def aclose(self) -> None:
        self._closed = True
        self._drop()
        await self.settle()

    async def settle(self) -> None:
        while self._closing:
            await asyncio.gather(*list(self._closing), return_exceptions=True)

    # --- helpers --------------------------------------------------------------------------------------------

    def _drop(self) -> None:
        self._cancel_timer()
        if self._route is not None:
            route, self._route, self._app = self._route, None, None
            self._close_later(route)

    def _close_later(self, route: Any) -> None:
        task = asyncio.ensure_future(route.aclose())
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    def _restart_timer(self) -> None:
        self._cancel_timer()
        schedule = self._schedule or asyncio.get_running_loop().call_later
        self._timer = schedule(self._idle_s, self._drop)

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

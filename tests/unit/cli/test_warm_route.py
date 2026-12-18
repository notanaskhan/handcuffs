"""F102 WarmRoute (hc.cli.warm_route; contract § 0.7, Rev 2 R8/R9, Rev 3 S4): one held, warmed planner route
per app tree, built at a push-to-talk press and taken by the next task for the same app.

- a press builds the route once (through the tree's route factory) and warms it; a second press reuses it,
  warms again and resets the idle timer;
- `take(app)` hands it over once; a different app closes it and returns nothing;
- 60 s unused, `aclose()` (the tree's end) or a factory Outcome: nothing held; never two held routes;
- a route whose pool holds a client the pool didn't issue is never held (closed at once).
"""

import random
from collections.abc import Callable
from typing import Any

import pytest

from hc.cli.warm_route import IDLE_S, WarmRoute
from hc.session.observe_once import Outcome


class FakeRoute:
    def __init__(self, n: int) -> None:
        self.n = n
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1


class Timers:
    def __init__(self) -> None:
        self.pending: list[tuple[float, Callable[[], None], Handle]] = []

    def schedule(self, delay: float, fn: Callable[[], None]) -> Handle:
        handle = Handle()
        self.pending.append((delay, fn, handle))
        return handle

    def fire(self) -> None:
        for _, fn, handle in list(self.pending):
            if not handle.cancelled:
                fn()
        self.pending.clear()


class Handle:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class World:
    def __init__(self, outcome: bool = False, issued: bool = True) -> None:
        self.built: list[FakeRoute] = []
        self.warms: list[tuple[int, str]] = []
        self.outcome, self.issued = outcome, issued
        self.timers = Timers()
        self.warm_route = WarmRoute(self.factory, warm=self.warm, issued=lambda _: self.issued,
                                    schedule=self.timers.schedule)  # fmt: skip

    def factory(self) -> Any:
        if self.outcome:
            return Outcome(9, stderr="hc: no route")
        route = FakeRoute(len(self.built))
        self.built.append(route)
        return route

    def warm(self, route: Any, app: str) -> None:
        self.warms.append((route.n, app))


@pytest.mark.asyncio
async def test_a_press_builds_and_warms_once_and_take_hands_it_over() -> None:
    w = World()
    w.warm_route.warm("com.apple.Notes")
    assert len(w.built) == 1 and w.warms == [(0, "com.apple.Notes")]
    assert w.timers.pending and w.timers.pending[0][0] == IDLE_S == 60.0
    taken = w.warm_route.take("com.apple.Notes")
    assert taken is w.built[0]
    assert w.warm_route.take("com.apple.Notes") is None  # one-shot
    assert w.timers.pending[0][2].cancelled
    await w.warm_route.settle()
    assert w.built[0].closed == 0  # the task owns it now


@pytest.mark.asyncio
async def test_a_second_press_reuses_rewarms_and_resets_the_timer() -> None:  # R9
    w = World()
    w.warm_route.warm("com.apple.Notes")
    first = w.timers.pending[0][2]
    w.warm_route.warm("com.apple.Notes")
    assert len(w.built) == 1
    assert w.warms == [(0, "com.apple.Notes"), (0, "com.apple.Notes")]
    assert first.cancelled and not w.timers.pending[-1][2].cancelled


@pytest.mark.asyncio
async def test_take_for_another_app_closes_it() -> None:  # R9, mutant 29
    w = World()
    w.warm_route.warm("com.apple.Notes")
    assert w.warm_route.take("com.apple.Safari") is None
    await w.warm_route.settle()
    assert w.built[0].closed == 1
    assert w.warm_route.take("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_a_press_for_another_app_replaces_the_held_route() -> None:
    w = World()
    w.warm_route.warm("com.apple.Notes")
    w.warm_route.warm("com.apple.Safari")
    await w.warm_route.settle()
    assert w.built[0].closed == 1 and len(w.built) == 2
    assert w.warm_route.take("com.apple.Safari") is w.built[1]


@pytest.mark.asyncio
async def test_idle_timeout_closes_it() -> None:
    w = World()
    w.warm_route.warm("com.apple.Notes")
    w.timers.fire()
    await w.warm_route.settle()
    assert w.built[0].closed == 1
    assert w.warm_route.take("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_aclose_closes_the_held_route_and_refuses_later_presses() -> None:
    w = World()
    w.warm_route.warm("com.apple.Notes")
    await w.warm_route.aclose()
    assert w.built[0].closed == 1
    w.warm_route.warm("com.apple.Notes")
    assert len(w.built) == 1 and w.warm_route.take("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_a_factory_outcome_holds_nothing() -> None:  # R8
    w = World(outcome=True)
    w.warm_route.warm("com.apple.Notes")
    assert w.warms == [] and w.warm_route.take("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_a_route_with_an_unissued_client_is_never_held() -> None:  # S4
    w = World(issued=False)
    w.warm_route.warm("com.apple.Notes")
    await w.warm_route.settle()
    assert w.warms == [] and w.built[0].closed == 1
    assert w.warm_route.take("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_a_raising_warm_keeps_the_route_and_never_raises() -> None:
    w = World()

    def boom(route: Any, app: str) -> None:
        raise RuntimeError("x")

    w.warm_route._warm = boom  # type: ignore[attr-defined]
    w.warm_route.warm("com.apple.Notes")
    assert w.warm_route.take("com.apple.Notes") is w.built[0]


@pytest.mark.asyncio
async def test_never_two_held_routes_over_random_sequences() -> None:  # R9 property
    rng = random.Random(102)
    for _ in range(200):
        w = World()
        for _ in range(12):
            step = rng.choice(["press_a", "press_b", "take_a", "take_b", "idle", "close"])
            if step.startswith("press"):
                w.warm_route.warm("com.a" if step.endswith("a") else "com.b")
            elif step.startswith("take"):
                taken = w.warm_route.take("com.a" if step.endswith("a") else "com.b")
                if taken is not None:
                    await taken.aclose()
            elif step == "idle":
                w.timers.fire()
            else:
                await w.warm_route.aclose()
            await w.warm_route.settle()
            open_routes = [r for r in w.built if r.closed == 0]
            assert len(open_routes) <= 1
        await w.warm_route.aclose()
        assert all(r.closed == 1 for r in w.built)

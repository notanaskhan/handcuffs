"""F090: `hc run` gets its task whole, so the turn calls `Session.on_input_started()` first: the planner's
connection warms while the observe runs, before any provider request."""

from collections.abc import AsyncGenerator

import pytest

from hc.core.spans import SpanRecorder
from hc.providers.base import Chunk, ProviderRequest
from unit.session.run_support import lines, new_session, turn


class Ordered:
    name = "fake"

    def __init__(self, order: list[str]) -> None:
        self.order = order

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        self.order.append("stream")
        yield Chunk(0, "tap e1\n")


@pytest.mark.asyncio
async def test_input_start_comes_before_the_observe_and_the_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    session = new_session()

    def started(timing: SpanRecorder | None = None) -> None:
        order.append(f"warm:{timing is not None}")

    monkeypatch.setattr(session, "on_input_started", started)
    run = await turn(Ordered(order), session=session)
    assert run.code == 0, run.text()
    assert order == ["warm:True", "stream"]
    assert run.link.types() == ["observe"]


@pytest.mark.asyncio
async def test_a_session_without_a_pool_runs_the_turn_as_before() -> None:
    run = await turn(lines("tap e1"))
    assert run.code == 0 and run.session.pool is None

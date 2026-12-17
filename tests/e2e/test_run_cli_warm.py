"""F090 e2e_fake: `hc run` with a routed planner warms its pooled connection at the start of the turn and
closes the pool when the session ends. Offline: the planner's host is unreachable here (the offline guard
refuses the connect), so the warm fails quietly (an `error` span) and the turn fails with exit 11."""

from pathlib import Path
from typing import Any

import pytest

from e2e.test_run_cli import cleaned_up, client_bin, released, run, spans
from hc.providers.routing import Router
from hc.providers.routing_config import parse_routing
from hc.session import planner_route

__all__ = ["client_bin"]  # the fixture, re-exported for this module's tests

PLANNER = {"provider": "ollama", "model": "fake-chat-model", "base_url": "http://localhost:11434/v1"}


@pytest.mark.asyncio
async def test_routed_planner_warms_at_start_and_the_pool_closes_at_the_end(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def offline_router(**kw: Any) -> Router:
        return Router(
            parse_routing({"planner": PLANNER}), clock=kw["clock"], client_factory=kw["client_factory"]
        )

    monkeypatch.setattr(planner_route, "load_router", offline_router)
    result = await run(short_tmp, tmp_path, client_bin, None, monkeypatch=monkeypatch)
    assert result.code == 11, result.err
    (session,) = result.sessions
    assert session.pool is not None and session.pool.closed
    assert session.pool.clients() and all(client.is_closed for client in session.pool.clients())
    warm = [s for s in spans(tmp_path) if s["span"] == "warm"]
    assert [(s["agent"], s["app"], s["outcome"]) for s in warm] == [("agt_cli", "com.apple.Notes", "error")]
    released(result)
    cleaned_up(result)

"""F030 Rev 2 item 8: the planner comes from routing.toml; a cloud host prints the S-14 disclosure line."""

import asyncio
from dataclasses import dataclass
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.providers.pool import ClientPool
from hc.providers.routing import RoutingError
from hc.session import planner_route
from hc.session.planner_route import PlannerRoute, load_planner


@dataclass
class Route:
    model: str | None = "claude-x"
    custom_host: bool = False


class Router:
    def __init__(self, hosts: tuple[str, ...], custom_host: bool = False) -> None:
        self.hosts = hosts
        self.custom_host = custom_host
        self.config = self
        self.provider = object()

    def route(self, job: str) -> Route | None:
        assert job in ("planner", "decisions")
        return Route(custom_host=self.custom_host) if job == "planner" else None  # F092: no decisions job

    def provider_for(self, job: str) -> Any:
        return self.provider if job == "planner" else None

    def labels(self, *, private: bool = False) -> str:
        return "planner: cloud (anthropic), decisions: local (heuristics), speech: local"

    def model_destinations(self) -> tuple[str, ...]:  # F095: the model sentence's hosts
        return self.hosts

    def speech_destination(self, *, private: bool) -> str | None:
        return None


def test_cloud_route_carries_the_disclosure(monkeypatch: pytest.MonkeyPatch) -> None:
    router = Router(("api.anthropic.com",))
    monkeypatch.setattr(planner_route, "load_router", lambda **_: router)
    got = load_planner(FakeClock())
    assert isinstance(got, PlannerRoute) and got.provider is router.provider and got.model == "claude-x"
    assert got.disclosure is not None
    assert "api.anthropic.com" in got.disclosure and "planner: cloud (anthropic)" in got.disclosure
    assert "task text" in got.disclosure and "element text" in got.disclosure


def test_local_route_has_no_disclosure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(planner_route, "load_router", lambda **_: Router(()))
    got = load_planner(FakeClock())
    assert isinstance(got, PlannerRoute) and got.disclosure is None
    assert "claude-x" in repr(got) and "object" not in repr(got)


def test_routing_error_is_its_fixed_message_and_exit_9(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(**_: Any) -> Any:
        raise RoutingError("routing config is not valid TOML")

    monkeypatch.setattr(planner_route, "load_router", broken)
    got = load_planner(FakeClock())
    assert not isinstance(got, PlannerRoute)
    assert (got.code, got.stderr) == (9, "hc: routing config is not valid TOML")


def test_the_router_gets_its_clients_from_a_fresh_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    """F090: one ClientPool per run; the Router's client_factory is the pool's, and the route carries the
    pool so the session can warm it and close it."""
    seen: dict[str, Any] = {}

    def spy(**kw: Any) -> Router:
        seen.update(kw)
        return Router(())

    monkeypatch.setattr(planner_route, "load_router", spy)
    got = load_planner(FakeClock())
    assert isinstance(got, PlannerRoute) and isinstance(got.pool, ClientPool)
    assert seen["client_factory"] == got.pool.client_factory
    asyncio.run(got.aclose())
    assert got.pool.closed
    assert "ClientPool" not in repr(got)


@pytest.mark.parametrize("custom", [False, True])
def test_custom_host_flag_reaches_the_route_for_the_cost_estimate(monkeypatch: pytest.MonkeyPatch,
                                                                  custom: bool) -> None:  # fmt: skip
    """F116 rev 2 item 6: a custom-host planner is never priced from the table."""
    monkeypatch.setattr(planner_route, "load_router", lambda **_: Router(("x.example",), custom_host=custom))
    got = load_planner(FakeClock())
    assert isinstance(got, PlannerRoute) and got.custom_host is custom

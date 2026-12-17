"""F090 rev 2 item 7 (F084/F088 notes): the Router and every adapter accept only clients the pool issued,
with safe settings; anything else is a ValueError (a non-client stays a TypeError). Cookies never persist."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from hc.providers.pool import ClientPool, check_client

from hc.core.clock import FakeClock
from hc.providers.routing import JobRoute, Router
from hc.providers.routing_config import parse_routing
from unit.providers.adapter_helpers import ADAPTERS, IDS, Adapter
from unit.providers.pool_helpers import sse_reply, table, text_of
from unit.providers.uds_server import UDSServer


def mock() -> httpx.MockTransport:
    return httpx.MockTransport(lambda r: httpx.Response(500))


def _auth(request: httpx.Request) -> httpx.Request:
    return request


async def _hook(request: httpx.Request) -> None:
    return None


BAD: dict[str, Callable[[], httpx.AsyncClient]] = {
    "trust_env": lambda: httpx.AsyncClient(transport=mock(), trust_env=True),
    "redirects": lambda: httpx.AsyncClient(transport=mock(), trust_env=False, follow_redirects=True),
    "event_hooks": lambda: httpx.AsyncClient(transport=mock(), trust_env=False,
                                             event_hooks={"request": [_hook]}),  # fmt: skip
    "auth": lambda: httpx.AsyncClient(transport=mock(), trust_env=False, auth=_auth),
    "basic_auth": lambda: httpx.AsyncClient(transport=mock(), trust_env=False, auth=("u", "p")),
    "mounts": lambda: httpx.AsyncClient(transport=mock(), trust_env=False,
                                        mounts={"all://": httpx.MockTransport(lambda r: httpx.Response(200))}),
    "authorization_header": lambda: httpx.AsyncClient(transport=mock(), trust_env=False,
                                                      headers={"Authorization": "Bearer x"}),  # fmt: skip
    "api_key_header": lambda: httpx.AsyncClient(transport=mock(), trust_env=False, headers={"x-api-key": "x"}),
    "goog_key_header": lambda: httpx.AsyncClient(transport=mock(), trust_env=False,
                                                 headers={"X-Goog-Api-Key": "x"}),  # fmt: skip
    "cookie_header": lambda: httpx.AsyncClient(transport=mock(), trust_env=False, headers={"Cookie": "a=b"}),
    "cookies": lambda: httpx.AsyncClient(transport=mock(), trust_env=False, cookies={"a": "b"}),
}  # fmt: skip


def config() -> Any:
    return parse_routing({"planner": table()})


def test_an_unissued_client_is_refused_by_the_router() -> None:
    def factory(job: str, route: JobRoute) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=mock(), trust_env=False)  # safe settings, but not from the pool

    with pytest.raises(ValueError, match="connection pool"):
        Router(config(), clock=FakeClock(), client_factory=factory)


@pytest.mark.parametrize("name", sorted(BAD))
def test_a_registered_client_with_unsafe_settings_is_refused(name: str) -> None:
    client = ClientPool.register_for_tests(BAD[name]())
    with pytest.raises(ValueError):
        check_client(client)
    with pytest.raises(ValueError):
        Router(config(), clock=FakeClock(), client_factory=lambda job, route: client)
    asyncio.run(client.aclose())


def test_not_a_client_is_a_type_error() -> None:
    with pytest.raises(TypeError):
        check_client(object())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Router(config(), clock=FakeClock(), client_factory=lambda job, route: object())  # type: ignore[arg-type, return-value]


@pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)
def test_every_adapter_refuses_an_unissued_client(adapter: Adapter) -> None:
    client = httpx.AsyncClient(transport=mock(), trust_env=False)
    with pytest.raises(ValueError, match="connection pool"):
        adapter.build("https://api.example.test", adapter.env_var, FakeClock(), client)


@pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)
@pytest.mark.parametrize("name", sorted(BAD))
def test_every_adapter_refuses_unsafe_settings(adapter: Adapter, name: str) -> None:
    client = ClientPool.register_for_tests(BAD[name]())
    with pytest.raises(ValueError):
        adapter.build("https://api.example.test", adapter.env_var, FakeClock(), client)


def test_pool_clients_carry_only_safe_settings(short_tmp: Path) -> None:
    async def main() -> None:
        pool = ClientPool(clock=FakeClock(), _uds=str(short_tmp / "s"))
        router = Router(parse_routing({"planner": table(), "decisions": table("anthropic", "http://127.0.0.1:9",
                                                                              allow_custom_host=True)}),
                        clock=FakeClock(), client_factory=pool.client_factory)  # fmt: skip
        assert router.provider_for("decisions") is not None
        clients = {id(c): c for c in pool.clients()}
        assert len(clients) == 2
        for client in clients.values():
            assert check_client(client) is client
            assert client.trust_env is False and client.follow_redirects is False
            assert client.event_hooks == {"request": [], "response": []} and client.auth is None
            assert client._mounts == {} and len(client.cookies) == 0
            assert not {"authorization", "x-api-key", "x-goog-api-key", "cookie"} & set(client.headers)
        await pool.aclose()

    asyncio.run(main())


@pytest.mark.asyncio
async def test_cookies_are_cleared_after_every_response(short_tmp: Path) -> None:
    def respond(seen: Any) -> Any:
        reply = sse_reply(seen)
        reply.headers = {**reply.headers, "set-cookie": "track=FAKEcookie123; Path=/"}
        return reply

    async with UDSServer(short_tmp / "s", respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = Router(config(), clock=FakeClock(), client_factory=pool.client_factory).provider_for(
            "planner"
        )
        for _ in range(3):
            assert await text_of(provider) == "hi"
            assert all(len(c.cookies) == 0 for c in pool.clients())
        await pool.aclose()
    assert all("cookie" not in s.headers for s in server.seen)

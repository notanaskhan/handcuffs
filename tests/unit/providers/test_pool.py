"""F090 rev 2 items 2, 4, 8 and rev 2.1: one shared keep-alive client per (provider, base URL), counted on a
real `httpx.AsyncHTTPTransport(uds=…)` against the in-process HTTP/1.1 server (accepts, not assumptions)."""

import asyncio
import gc
import time
import warnings
from contextlib import aclosing
from pathlib import Path

import httpx
import pytest
from hc.providers.pool import ClientPool

from hc.core.clock import FakeClock
from hc.providers import http_common as http
from hc.providers.base import ProviderError
from unit.providers.compat_helpers import DONE, delta, request
from unit.providers.pool_helpers import (
    LMSTUDIO,
    failure_of,
    no_unraisable,
    router,
    sse_reply,
    table,
    text_of,
    until,
)
from unit.providers.uds_server import SSE, Reply, Seen, UDSServer


def sock(short_tmp: Path) -> Path:
    return short_tmp / "s"


@pytest.mark.asyncio
async def test_five_sequential_requests_open_one_connection(short_tmp: Path) -> None:
    async with UDSServer(sock(short_tmp), sse_reply) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        for _ in range(5):
            assert await text_of(provider) == "hi"
        await pool.aclose()
    assert server.accepts == 1
    assert server.methods() == ["POST"] * 5 and {s.conn for s in server.seen} == {1}


@pytest.mark.asyncio
async def test_jobs_on_the_same_provider_and_url_share_one_client(short_tmp: Path) -> None:
    async with UDSServer(sock(short_tmp), sse_reply) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        clients: list[httpx.AsyncClient | None] = []

        def spy(job: str, route: object) -> httpx.AsyncClient | None:
            clients.append(pool.client_factory(job, route))  # type: ignore[arg-type]
            return clients[-1]

        from hc.providers.routing import Router
        from hc.providers.routing_config import parse_routing

        same = Router(parse_routing({"planner": table(), "decisions": table()}), clock=FakeClock(),
                      client_factory=spy)  # fmt: skip
        assert clients[0] is clients[1]
        other = router(pool, decisions=table("lmstudio", LMSTUDIO))
        for provider in (same.provider_for("planner"), same.provider_for("decisions"),
                         other.provider_for("decisions")):  # fmt: skip
            assert await text_of(provider) == "hi"
        await pool.aclose()
    assert server.accepts == 2  # ollama's one client, lmstudio's one client


@pytest.mark.asyncio
async def test_streams_read_whole_or_cancelled_leave_the_pool_usable(short_tmp: Path) -> None:
    def respond(seen: Seen) -> Reply:
        if seen.body and b"slow" in seen.body:
            return Reply(200, SSE, [delta("a"), delta("b"), delta("c"), DONE], chunked=True, gap_s=0.2)
        return sse_reply(seen)

    async with UDSServer(sock(short_tmp), respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        assert await text_of(provider) == "hi"
        assert await text_of(provider) == "hi"
        async with aclosing(provider.stream(request(prompt="slow"))) as chunks:
            async for chunk in chunks:
                assert chunk.text == "a"
                break  # cancelled mid-stream: the generator is closed with the body half read

        async def consume() -> None:
            async for _ in provider.stream(request(prompt="slow")):
                pass

        task = asyncio.ensure_future(consume())
        await until(lambda: len(server.seen) == 4)
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await text_of(provider) == "hi"
        assert await text_of(provider) == "hi"
        await pool.aclose()
        await until(lambda: server.open == 0)
    assert server.methods() == ["POST"] * 6
    assert server.accepts <= 3  # a cancelled body closes its connection; finished ones are reused


def test_limits_and_http1_are_explicit_on_every_pooled_client(short_tmp: Path) -> None:
    assert http.LIMITS.max_connections == 4 and http.LIMITS.max_keepalive_connections == 2
    assert http.LIMITS.keepalive_expiry == 30.0
    assert http.POOL_TIMEOUT_S == 2.0

    async def main() -> None:
        for pool in (ClientPool(clock=FakeClock()), ClientPool(clock=FakeClock(), _uds=str(sock(short_tmp)))):
            client = pool.client_factory("planner", router(pool).config.route("planner"))  # type: ignore[arg-type]
            assert client is not None
            core = client._transport._pool  # type: ignore[attr-defined]
            assert (core._max_connections, core._max_keepalive_connections) == (4, 2)
            assert core._keepalive_expiry == 30.0 and core._http2 is False and core._http1 is True
            assert client.timeout.pool == 2.0
            await pool.aclose()

    asyncio.run(main())


def test_the_uds_transport_is_pool_private(short_tmp: Path) -> None:
    for bad in ("relative/s", "", 3, b"/tmp/s"):
        with pytest.raises((TypeError, ValueError)):
            ClientPool(clock=FakeClock(), _uds=bad)  # type: ignore[arg-type]
    pool = ClientPool(clock=FakeClock(), _uds=str(sock(short_tmp)))
    client = pool.client_factory("planner", router(pool).config.route("planner"))  # type: ignore[arg-type]
    assert type(client._transport) is httpx.AsyncHTTPTransport  # type: ignore[union-attr]
    assert client._transport._pool._uds == str(sock(short_tmp))  # type: ignore[union-attr]
    asyncio.run(pool.aclose())


@pytest.mark.asyncio
async def test_fifth_request_on_a_full_pool_fails_with_a_fixed_error_after_2_s(short_tmp: Path) -> None:
    release = asyncio.Event()

    def respond(seen: Seen) -> Reply:
        return Reply(200, SSE, [delta("hi"), DONE], chunked=True, hold=release)

    async with UDSServer(sock(short_tmp), respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool, table(read_s=10)).provider_for("planner")
        busy = [asyncio.ensure_future(text_of(provider)) for _ in range(4)]
        await until(lambda: len(server.seen) == 4)
        start = time.monotonic()
        err = await failure_of(provider)
        waited = time.monotonic() - start
        assert str(err) == http.POOL_BUSY and err.__cause__ is None and err.__context__ is None
        assert 1.9 <= waited < 4.0
        release.set()
        assert await asyncio.gather(*busy) == ["hi"] * 4
        await pool.aclose()
    assert server.accepts == 4


@pytest.mark.asyncio
async def test_an_adapter_holding_a_closed_client_fails_with_a_fixed_error(short_tmp: Path) -> None:
    async with UDSServer(sock(short_tmp), sse_reply) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        assert await text_of(provider) == "hi"
        await pool.aclose()
        err = await failure_of(provider)
        assert str(err) == http.CLIENT_CLOSED and err.__cause__ is None and err.__context__ is None
    assert server.methods() == ["POST"]


@pytest.mark.asyncio
async def test_aclose_is_idempotent_and_refuses_new_clients(short_tmp: Path) -> None:
    pool = ClientPool(clock=FakeClock(), _uds=str(sock(short_tmp)))
    route = router(pool).config.route("planner")
    client = pool.client_factory("planner", route)  # type: ignore[arg-type]
    await pool.aclose()
    await pool.aclose()
    assert pool.closed and client is not None and client.is_closed
    with pytest.raises(ValueError, match="closed"):
        pool.client_factory("planner", route)  # type: ignore[arg-type]


def test_session_end_leaves_no_resource_warning(short_tmp: Path) -> None:
    async def main() -> int:
        async with UDSServer(sock(short_tmp), sse_reply) as server:
            pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
            provider = router(pool).provider_for("planner")
            for _ in range(3):
                await text_of(provider)
            await pool.aclose()
            await until(lambda: server.open == 0)
            return server.accepts

    with no_unraisable() as unraisable, warnings.catch_warnings(action="error"):
        assert asyncio.run(main()) == 1
        gc.collect()
    assert unraisable == []


def test_pool_busy_and_closed_messages_are_fixed() -> None:
    assert (
        http.transport_message(httpx.PoolTimeout("pool timeout for http://x.example.test")) == http.POOL_BUSY
    )
    assert "x.example" not in http.POOL_BUSY and "x.example" not in http.CLIENT_CLOSED
    with pytest.raises(ProviderError):
        raise ProviderError(http.CLIENT_CLOSED)

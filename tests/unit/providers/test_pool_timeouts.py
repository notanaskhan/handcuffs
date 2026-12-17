"""F090 rev 2 item 3: the timeout is passed per request from the route's config, so two routes sharing one
pooled client each keep their own `read_s` (and every request carries the 2 s pool timeout)."""

import asyncio
from pathlib import Path

import httpx
import pytest

from hc.core.clock import FakeClock
from hc.providers import http_common as http
from hc.providers.pool import ClientPool
from hc.providers.routing import Router
from hc.providers.routing_config import parse_routing
from unit.providers.adapter_helpers import ADAPTERS, IDS, Adapter, AdapterEnv
from unit.providers.pool_helpers import failure_of, sse_reply, table, text_of
from unit.providers.uds_server import Reply, Seen, UDSServer


@pytest.mark.asyncio
async def test_two_routes_on_one_client_keep_their_own_read_timeout(short_tmp: Path) -> None:
    def respond(seen: Seen) -> Reply:
        reply = sse_reply(seen)
        reply.delay_s = 0.4  # the status line comes after 0.4 s
        return reply

    async with UDSServer(short_tmp / "s", respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        config = parse_routing({"planner": table(read_s=0.15), "decisions": table(read_s=3)})
        router = Router(config, clock=FakeClock(), client_factory=pool.client_factory)
        assert len(pool.clients()) == 1  # one shared client for both jobs
        err = await failure_of(router.provider_for("planner"))
        assert str(err) == "timed out"
        decisions = router.provider_for("decisions")
        assert decisions is not None
        assert await text_of(decisions) == "hi"
        err = await failure_of(router.provider_for("planner"))  # and the short one is still short
        assert str(err) == "timed out"
        await pool.aclose()


def test_request_timeout_carries_connect_read_and_pool() -> None:
    timeout = http.request_timeout(3, 20)
    assert timeout == httpx.Timeout(20, connect=3, pool=http.POOL_TIMEOUT_S)


@pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)
def test_each_adapter_sends_its_own_timeout_per_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                        adapter: Adapter) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    seen: list[dict[str, float | None]] = []

    def respond(req: httpx.Request) -> httpx.Response:
        seen.append(req.extensions["timeout"])
        return httpx.Response(500, content=b"{}")

    client = ClientPool.register_for_tests(httpx.AsyncClient(transport=httpx.MockTransport(respond),
                                                             trust_env=False))  # fmt: skip
    for read_s, connect_s in ((7, 2), (11, 4)):
        provider = adapter.build("https://api.example.test", adapter.env_var, env.clock, client,
                                 read_s=read_s, connect_s=connect_s)  # fmt: skip
        asyncio.run(failure_of(provider))
    assert seen == [{"connect": 2, "read": 7, "write": 7, "pool": 2.0},
                    {"connect": 4, "read": 11, "write": 11, "pool": 2.0}]  # fmt: skip

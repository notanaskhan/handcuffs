"""Warm connections (F090, docs/sprints/F090.md rev 2.1, ADR 0010): one shared keep-alive client per
(provider, base URL), opened ahead of the turn.

- `ClientPool.client_factory` is the Router's client factory (F088). Each client is made only by
  `http_common.new_client` (trust_env off, no redirects, no hooks, no auth, no mounts, HTTP/1.1, LIMITS) and
  recorded in an identity registry; `check_client` lets the Router and the adapters accept only those, with
  safe settings, and raises ValueError for anything else.
- `warm(job)` takes a model job ("planner" or "decisions"), never a provider. It starts one shared
  in-flight task per client: a `HEAD` to the base URL's root with no key or auth header, no body read and
  no redirects, under a small fixed timeout. Its failure is swallowed: one fixed log line (no URL or host)
  and a `warm` timing span with the outcome, agent and app only. A turn that starts while it is in flight
  waits for it up to TURN_WAIT_S (`settle`), so it reuses the warmed connection instead of opening another.
- speed (ADR 0069): a warm that finished `ok` less than WARM_FRESH_S ago is not repeated (`warm` returns
  None): the voice relay warms again at the speech pause, so the task's own warm a moment later would only
  make the first turn wait for a second HEAD.
- `aclose()` (session end) cancels and awaits in-flight warms, then closes every client.

Tests reach the in-process Unix-socket server through the pool-private `_uds` parameter: the pool itself
builds the only transport that path can give, `httpx.AsyncHTTPTransport(uds=…)` with the same LIMITS and
HTTP/1.1; routing config can't reach it. httpx 0.29.0 (checked 2026-12-17):
https://www.python-httpx.org/advanced/transports/ (`uds`, transport `limits`/`http2`),
https://www.python-httpx.org/advanced/resource-limits/, https://www.python-httpx.org/advanced/timeouts/.
"""

import asyncio
import contextlib
import logging
import os
import weakref
from typing import TYPE_CHECKING

import httpx

from hc.core.clock import Clock
from hc.core.ids import AgentId
from hc.core.spans import SpanRecorder
from hc.providers import http_common as http
from hc.providers.stt_flux import FluxConfig

if TYPE_CHECKING:  # a runtime import would cycle: routing_config -> adapters -> http_stream -> pool
    from hc.providers.routing_config import JobRoute

__all__ = [
    "TURN_WAIT_S",
    "WARM_FAILED",
    "WARM_FRESH_S",
    "WARM_JOBS",
    "WARM_TIMEOUT_S",
    "ClientPool",
    "check_client",
    "settle",
]

WARM_JOBS = frozenset({"planner", "decisions"})
WARM_TIMEOUT_S = 2.0  # the whole warm-up (connect + HEAD), then it gives up quietly
TURN_WAIT_S = 0.5  # how long a turn waits for an in-flight warm before going on without it
WARM_FRESH_S = 1.5  # speed: an ok warm this recent is reused, not repeated
WARM_FAILED = "provider warm-up {outcome}"  # the only log line; outcome is from a fixed vocabulary
_SECRET_HEADER_PARTS = ("auth", "key", "token", "secret", "cookie", "session")
_log = logging.getLogger("hc.providers.pool")

type _Key = tuple[str, str]
# Every client the pool issued (owner = its pool) or a test registered (owner = None).
_OWNERS: weakref.WeakKeyDictionary[httpx.AsyncClient, ClientPool | None] = weakref.WeakKeyDictionary()


def check_client(client: httpx.AsyncClient) -> httpx.AsyncClient:
    """The client, if the pool issued it and its settings are safe. Otherwise TypeError (not a client) or
    ValueError (fixed messages, never a URL, header value or key)."""
    if not isinstance(client, httpx.AsyncClient):
        raise TypeError("client must be an httpx.AsyncClient")
    if client.follow_redirects:
        raise ValueError("a routed client must not follow redirects")
    if client.trust_env:
        raise ValueError("a provider client must not read proxy or .netrc settings (trust_env)")
    if any(client.event_hooks.values()):
        raise ValueError("a provider client must not have event hooks")
    if client.auth is not None:
        raise ValueError("a provider client must not have default auth")
    if client._mounts:
        raise ValueError("a provider client must not have custom mounts or proxies")
    if any(part in name.lower() for name in client.headers for part in _SECRET_HEADER_PARTS):
        raise ValueError("a provider client must not carry auth, key or cookie headers")
    if len(client.cookies):
        raise ValueError("a provider client must not carry cookies")
    if client not in _OWNERS:
        raise ValueError("a provider client must come from the connection pool")
    return client


async def settle(client: httpx.AsyncClient) -> None:
    """Before a turn's request: wait up to TURN_WAIT_S for this client's in-flight warm, never failing."""
    owner = _OWNERS.get(client)
    if owner is not None:
        await owner._settle(client)


class ClientPool:
    def __init__(self, *, clock: Clock, _uds: str | None = None) -> None:
        if _uds is not None and (type(_uds) is not str or not os.path.isabs(_uds)):
            raise ValueError("_uds must be an absolute socket path")
        self._clock = clock
        self._uds = _uds
        self._clients: dict[_Key, httpx.AsyncClient] = {}
        self._roots: dict[_Key, httpx.URL] = {}
        self._jobs: dict[str, _Key] = {}
        self._warming: dict[_Key, asyncio.Task[None]] = {}
        self._warmed_ns: dict[_Key, int] = {}  # speed: when each client's last ok warm finished
        self._closed = False

    def __repr__(self) -> str:
        return f"ClientPool(clients={len(self._clients)}, closed={self._closed})"  # no URL, host or path

    @property
    def closed(self) -> bool:
        return self._closed

    def clients(self) -> tuple[httpx.AsyncClient, ...]:
        return tuple(self._clients.values())

    @staticmethod
    def register_for_tests(client: httpx.AsyncClient) -> httpx.AsyncClient:
        """Tests only (a guardrail forbids any use under brain/): accept a MockTransport client. It still
        has to pass every `check_client` setting check."""
        _OWNERS[client] = None
        return client

    def client_factory(self, job: str, route: JobRoute) -> httpx.AsyncClient | None:
        """The Router's ClientFactory: the shared client for the route's (provider, base URL)."""
        config = route.connection  # a model job's config, or an HTTP [stt] route's (F095)
        if config is None or isinstance(config, FluxConfig):  # ADR 0088: a WebSocket, not an httpx client
            return None
        if self._closed:
            raise ValueError("the connection pool is closed")
        key = (route.provider_name, config.base_url)
        client = self._clients.get(key)
        if client is None:
            client = http.new_client(config.connect_s, config.read_s, transport=self._transport())
            _OWNERS[client] = self
            self._clients[key] = client
            self._roots[key] = http.check_base_url(config.base_url)[0].copy_with(path="/")
        self._jobs[job] = key
        return client

    def _transport(self) -> httpx.AsyncHTTPTransport | None:
        if self._uds is None:
            return None  # httpx builds its default transport from new_client's limits
        return httpx.AsyncHTTPTransport(uds=self._uds, limits=http.LIMITS, http2=False, trust_env=False)

    def warm(self, job: str, *, agent: AgentId, app: str | None = None,
             timing: SpanRecorder | None = None) -> asyncio.Task[None] | None:  # fmt: skip
        """Start (or join) the job's warm-up; None when the job isn't routed or the pool is closed."""
        if job not in WARM_JOBS:
            raise ValueError("warm takes a model job: planner or decisions")
        key = self._jobs.get(job)
        if key is None or self._closed:
            return None
        task = self._warming.get(key)
        if (task is None or task.done()) and self._fresh(key):
            return None  # speed: warmed a moment ago; a second HEAD would only delay the turn
        if task is None or task.done():
            task = asyncio.get_running_loop().create_task(self._warm(key, agent, app, timing))
            self._warming[key] = task
        return task

    async def _warm(self, key: _Key, agent: AgentId, app: str | None, timing: SpanRecorder | None) -> None:
        start = self._clock.monotonic_ns()
        outcome = "ok"
        try:
            async with asyncio.timeout(WARM_TIMEOUT_S):
                await self._head(key)
        except asyncio.CancelledError:
            self._span(timing, agent, app, start, "cancelled")
            raise
        except TimeoutError, httpx.TimeoutException:
            outcome = "timeout"
        except Exception:  # never raised to the caller, never echoed
            outcome = "error"
        if outcome != "ok":
            _log.info(WARM_FAILED.format(outcome=outcome))
        else:
            self._warmed_ns[key] = self._clock.monotonic_ns()
        self._span(timing, agent, app, start, outcome)

    def _fresh(self, key: _Key) -> bool:
        done = self._warmed_ns.get(key)
        return done is not None and self._clock.monotonic_ns() - done < WARM_FRESH_S * 1e9

    async def _head(self, key: _Key) -> None:
        client = self._clients[key]
        timeout = httpx.Timeout(WARM_TIMEOUT_S, pool=http.POOL_TIMEOUT_S)
        request = client.build_request("HEAD", self._roots[key], headers={"Accept-Encoding": "identity"},
                                       timeout=timeout)  # fmt: skip
        try:
            response = await client.send(request, stream=True, follow_redirects=False)
            try:
                # A HEAD response has no body (RFC 9110 section 9.3.2). Stepping the stream to its end, with
                # no byte expected or kept, lets HTTP/1.1 mark the message done so the connection stays in
                # the pool; a byte would mean a broken server, and the connection is then closed.
                async for piece in response.aiter_raw():
                    if piece:
                        break
            finally:
                await response.aclose()
        finally:
            client.cookies.clear()

    def _span(self, timing: SpanRecorder | None, agent: AgentId, app: str | None, start: int,
              outcome: str) -> None:  # fmt: skip
        if timing is None:
            return
        ms = max(0, self._clock.monotonic_ns() - start) / 1e6
        with contextlib.suppress(Exception):  # a timing problem never reaches the caller
            timing.span(agent=agent, span="warm", ms=ms, app=app, outcome=outcome)

    async def _settle(self, client: httpx.AsyncClient) -> None:
        tasks = [self._warming.get(key) for key, owned in self._clients.items() if owned is client]
        pending = {task for task in tasks if task is not None and not task.done()}
        if pending:
            await asyncio.wait(pending, timeout=TURN_WAIT_S)  # never cancels the warm, never raises

    async def aclose(self) -> None:
        """Session end: cancel and await in-flight warms, then close every client. Idempotent."""
        self._closed = True
        tasks = [task for task in self._warming.values() if not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._warming.clear()
        for client in self._clients.values():
            await client.aclose()

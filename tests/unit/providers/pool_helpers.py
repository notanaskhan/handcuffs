"""Shared fakes for the F090 warm-connection tests: routes, a pool on the in-process Unix-socket server, and
small stream helpers. Offline: the only socket is the test's own AF_UNIX server under the temp dir."""

import asyncio
from collections.abc import Iterator
from contextlib import aclosing, contextmanager
from typing import Any

from hc.providers.pool import ClientPool

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.providers.base import ProviderError
from hc.providers.routing import Router
from hc.providers.routing_config import parse_routing
from unit.providers.compat_helpers import DONE, delta, request
from unit.providers.uds_server import SSE, Reply, Seen

OLLAMA = "http://localhost:11434/v1"
LMSTUDIO = "http://localhost:1234/v1"
AGENT = AgentId("agt_cli")
APP = "com.apple.Notes"
OLLAMA_KEY_ENV = "HC_OLLAMA_KEY"
LOCAL_FAKE_KEY = "sk-test-FAKE0000poolkey000000000000000"


def table(provider: str = "ollama", base_url: str = OLLAMA, **settings: Any) -> dict[str, Any]:
    return {"provider": provider, "model": "fake-chat-model", "base_url": base_url, **settings}


def router(pool: ClientPool, planner: dict[str, Any] | None = None,
           decisions: dict[str, Any] | None = None) -> Router:  # fmt: skip
    data: dict[str, Any] = {"planner": planner or table()}
    if decisions is not None:
        data["decisions"] = decisions
    return Router(parse_routing(data), clock=FakeClock(), client_factory=pool.client_factory)


def sse_reply(seen: Seen) -> Reply:
    """HEAD: 404 with no body (a typical API root). POST: a short OpenAI-compatible stream."""
    if seen.method == "HEAD":
        return Reply(404, {"content-type": "text/plain"})
    return Reply(200, SSE, [delta("hi"), DONE], chunked=True)


async def text_of(provider: Any) -> str:
    out = []
    async with aclosing(provider.stream(request())) as chunks:
        async for chunk in chunks:
            out.append(chunk.text)
    return "".join(out)


async def failure_of(provider: Any) -> ProviderError:
    try:
        await text_of(provider)
    except ProviderError as err:
        return err
    raise AssertionError("expected a ProviderError")


async def until(check: Any, limit_s: float = 5.0) -> None:
    """Wait (on the loop, never sleeping the thread) until `check()` is true."""
    async with asyncio.timeout(limit_s):
        while not check():
            await asyncio.sleep(0.005)


class Spans:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def span(self, **fields: Any) -> None:
        self.rows.append(fields)


@contextmanager
def no_unraisable() -> Iterator[list[str]]:
    """Collects unraisable exceptions (e.g. a ResourceWarning from an unclosed socket in `__del__`)."""
    import sys

    seen: list[str] = []
    old = sys.unraisablehook
    sys.unraisablehook = lambda u: seen.append(repr(u.exc_value))
    try:
        yield seen
    finally:
        sys.unraisablehook = old

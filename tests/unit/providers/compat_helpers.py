"""Shared fakes for the OpenAI-compatible adapter tests (F084). httpx MockTransport only: no sockets."""

import asyncio
import datetime
import json
from collections.abc import AsyncGenerator, Callable, Iterable
from pathlib import Path
from typing import Any

import httpx

from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef
from hc.providers import vision
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.openai_compat import OpenAICompatConfig, OpenAICompatProvider
from hc.providers.pool import ClientPool
from hc.providers.run import stream_turn
from hc.telemetry.timing import TimingLog

FAKE_KEY = "sk-test-FAKE0000notarealkey0000000000"
ENV = "HC_TEST_OPENAI_KEY"
HTTPS = "https://api.example.test/v1"
LOCAL = "http://localhost:11434/v1"
SSE_DIR = Path(__file__).parent / "sse"
GOLDEN = Path(__file__).parent / "openai_compat"
SSE_TYPE = "text/event-stream; charset=utf-8"
PROMPT = (
    "click save\n<<<UNTRUSTED SCREEN DATA BEGIN 0123abcd4567>>>\nbutton: Save\n"
    "<<<UNTRUSTED SCREEN DATA END 0123abcd4567>>>\n"
)
PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-1"
APP = AppRef(bundle_id="com.apple.Notes", pid=1, name="Notes")


def request(**kw: Any) -> ProviderRequest:
    base: dict[str, Any] = {"agent": AgentId("agt_1"), "turn": TurnId("trn_1"), "app": APP,
                            "model": "fake-chat-model", "system": "You are a fake planner.",
                            "prompt": PROMPT, "max_output_tokens": 256}  # fmt: skip
    return ProviderRequest(**{**base, **kw})


def sse(name: str) -> bytes:
    return (SSE_DIR / name).read_bytes()


def event(obj: object) -> bytes:
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def delta(content: object = None, finish: str | None = None, **extra: Any) -> bytes:
    d: dict[str, Any] = {} if content is None else {"content": content}
    return event({"choices": [{"index": 0, "delta": d, "finish_reason": finish}], **extra})


DONE = b"data: [DONE]\n\n"


class Body(httpx.AsyncByteStream):
    """A response body that records what was pulled and whether it was closed."""

    def __init__(self, pieces: Iterable[bytes], *, before: Callable[[], None] | None = None,
                 stall: bool = False, fail: Exception | None = None) -> None:  # fmt: skip
        self.pieces = pieces
        self.before = before
        self.stall = stall
        self.fail = fail
        self.pulled = 0
        self.closed = False

    async def __aiter__(self) -> AsyncGenerator[bytes]:
        for piece in self.pieces:
            if self.before is not None:
                self.before()
            self.pulled += 1
            yield piece
        if self.fail is not None:
            raise self.fail
        if self.stall:
            await asyncio.Event().wait()

    async def aclose(self) -> None:
        self.closed = True


class Server:
    """A MockTransport that answers every request with `respond(request)` and records requests."""

    def __init__(self, respond: Callable[[httpx.Request], httpx.Response]) -> None:
        self.respond = respond
        self.requests: list[httpx.Request] = []

    async def handle(self, req: httpx.Request) -> httpx.Response:
        await req.aread()
        self.requests.append(req)
        return self.respond(req)

    def client(self, **kw: Any) -> httpx.AsyncClient:
        """A MockTransport client registered with the pool's test-only registry (F090 rev 2.1). It gets the
        same checks as a pooled client, so it must be safe too: no env proxies, no redirects."""
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.handle), **{"trust_env": False, **kw})
        return ClientPool.register_for_tests(client)


def stream_server(body: Body, status: int = 200, ctype: str = SSE_TYPE,
                  headers: dict[str, str] | None = None) -> Server:  # fmt: skip
    return Server(lambda _req: httpx.Response(status, headers={"content-type": ctype, **(headers or {})},
                                              stream=body))  # fmt: skip


class Env:
    def __init__(self, tmp: Path, monkeypatch: Any, key: str | None = FAKE_KEY) -> None:
        self.clock = FakeClock(date=datetime.date(2026, 12, 16))
        self.log = TimingLog(tmp / "logs", self.clock)
        self.path = tmp / "logs" / "timing-20261216.jsonl"
        if key is None:
            monkeypatch.delenv(ENV, raising=False)
        else:
            monkeypatch.setenv(ENV, key)

    def tick(self, ms: int = 10) -> Callable[[], None]:
        return lambda: self.clock.advance(ms * 1_000_000)

    def provider(self, server: Server, *, client: httpx.AsyncClient | None = None,
                 **cfg: Any) -> OpenAICompatProvider:  # fmt: skip
        config = OpenAICompatConfig(**{"base_url": HTTPS, "key_env": ENV, "name": "openai", **cfg})
        return OpenAICompatProvider(config, clock=self.clock, client=client or server.client())

    def run(self, provider: Any, req: ProviderRequest | None = None) -> AsyncGenerator[Chunk]:
        req = req or request()
        # F089: these tests exercise the adapter's image encoding, so images come with a supported verdict
        support = (vision._make("planner", provider.name, req.model, provider.url_hash, True, "config")
                   if req.images else None)  # fmt: skip
        return stream_turn(provider, req, timing=self.log, clock=self.clock, first_chunk_timeout_s=5,
                           idle_timeout_s=5, image_support=support, job="planner")  # fmt: skip

    def spans(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines()]


def without_usage(chunks: list[Chunk]) -> list[Chunk]:
    """The chunks minus F116's usage-only chunk (empty text, usage set, not truncated), which these older
    tests don't expect; usage itself is checked in test_usage_readers. A truncated marker keeps its place."""
    return [c for c in chunks if not (c.usage is not None and c.text == "" and not c.truncated)]


async def collect(gen: AsyncGenerator[Chunk]) -> list[Chunk]:
    return without_usage([c async for c in gen])


async def failure(gen: AsyncGenerator[Chunk]) -> tuple[list[Chunk], BaseException]:
    got: list[Chunk] = []
    try:
        async for c in gen:
            got.append(c)
    except Exception as err:
        return got, err
    raise AssertionError("expected the stream to fail")

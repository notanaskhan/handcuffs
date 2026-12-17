"""Per-adapter specs so the shared HTTP rules (F085 rev 2, shared item 3) run against every adapter.

Each `Adapter` knows how to build its provider against a MockTransport server, what a good stream looks
like, how one text event and one no-text event are spelled, and where the key travels. Gemini joined in F086.
httpx MockTransport only: no sockets.
"""

import datetime
import json
import logging
import traceback
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from hc.core import redact
from hc.core.clock import FakeClock
from hc.providers import vision
from hc.providers.anthropic import AnthropicConfig, AnthropicProvider
from hc.providers.base import Chunk, ProviderError, ProviderRequest
from hc.providers.gemini import GeminiConfig, GeminiProvider
from hc.providers.openai_compat import OpenAICompatConfig, OpenAICompatProvider
from hc.providers.run import stream_turn
from hc.telemetry.timing import TimingLog
from unit.providers import compat_helpers as compat

ANTHROPIC_KEY = "sk-ant-test-FAKE0000notarealkey000000000000"
ANTHROPIC_ENV = "HC_TEST_ANTHROPIC_KEY"
ANTHROPIC_DIR = Path(__file__).parent / "anthropic"


def assert_clean(err: BaseException, *secrets: str) -> None:
    """A fresh ProviderError (no __cause__/__context__) whose str, repr, formatted traceback and
    TracebackException(capture_locals=True) hold no fake key of any adapter and none of `secrets`."""
    assert isinstance(err, ProviderError)
    assert err.__cause__ is None and err.__context__ is None
    with_locals = traceback.TracebackException.from_exception(err, capture_locals=True)
    texts = [str(err), repr(err), repr(err.args), "".join(traceback.format_exception(err)),
             "".join(with_locals.format())]  # fmt: skip
    for text in texts:
        for secret in (ANTHROPIC_KEY, GEMINI_KEY, compat.FAKE_KEY, "sk-", "notarealkey", *secrets):
            assert secret not in text, secret


def echo_body(key: str) -> bytes:
    """An error body that echoes the key three ways: in the message, an Authorization header, ?key=."""
    message = f"Invalid key {key}; you sent Authorization: Bearer {key} to /v1/x?alt=sse&key={key}"
    return json.dumps({"error": {"message": message, "type": "weird_type", "code": "bad"}}).encode()


def logged(err: BaseException, *extra: object) -> str:
    """What the `hc` log holds after a caller logs the error (with traceback) and `extra` raw text, through
    a handler carrying the production scrub filter (F087)."""
    lines: list[str] = []
    handler = redact.install(logging.Handler(logging.DEBUG))
    handler.setFormatter(logging.Formatter("%(name)s %(message)s"))
    handler.emit = lambda record: lines.append(handler.format(record))  # type: ignore[method-assign]
    logger = logging.getLogger("hc")
    logger.addHandler(handler)
    try:
        logging.getLogger("hc.providers").error("turn failed: %s %r %s", err, err, extra, exc_info=err)
    finally:
        logger.removeHandler(handler)
    return "\n".join(lines)


def anthropic_event(obj: dict[str, Any], name: str | None = None) -> bytes:
    """One named event; the name defaults to the data's `type` (Anthropic always sends both)."""
    return f"event: {name or obj['type']}\ndata: ".encode() + json.dumps(obj).encode() + b"\n\n"


def text_delta(text: str, index: int = 0) -> bytes:
    return anthropic_event({"type": "content_block_delta", "index": index,
                            "delta": {"type": "text_delta", "text": text}})  # fmt: skip


START = anthropic_event({"type": "message_start", "message": {
    "id": "msg_fake0002", "type": "message", "role": "assistant", "content": [], "model": "fake-claude-model",
    "stop_reason": None, "stop_sequence": None,
    "usage": {"input_tokens": 3, "output_tokens": 1}}})  # fmt: skip
BLOCK = anthropic_event(
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}
)
PING = anthropic_event({"type": "ping"})
STOP = anthropic_event({"type": "message_stop"})


def stop_reason(reason: str | None) -> bytes:
    return anthropic_event({"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
                            "usage": {"output_tokens": 5}})  # fmt: skip


def anthropic_fixture(name: str) -> bytes:
    return (ANTHROPIC_DIR / name).read_bytes()


GEMINI_KEY = "AIza-test-FAKE0000notarealkey00000000"
GEMINI_ENV = "HC_TEST_GEMINI_KEY"
GEMINI_DIR = Path(__file__).parent / "gemini"
GEMINI_PATH = "/v1beta/models/fake-chat-model:streamGenerateContent"


def gemini_event(obj: object) -> bytes:
    """One data-only event holding one `GenerateContentResponse`."""
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def gemini_candidate(parts: list[dict[str, Any]] | None = None, finish: object = None,
                     **extra: Any) -> bytes:  # fmt: skip
    candidate: dict[str, Any] = {"index": 0, **extra}
    if parts is not None:
        candidate["content"] = {"role": "model", "parts": parts}
    if finish is not None:
        candidate["finishReason"] = finish
    return gemini_event({"candidates": [candidate], "modelVersion": "fake-gemini-model"})


def gemini_text(text: str) -> bytes:
    return gemini_candidate([{"text": text}])


def gemini_finish(reason: object = "STOP") -> bytes:
    return gemini_candidate(finish=reason)


GEMINI_USAGE = gemini_event({"usageMetadata": {"promptTokenCount": 9, "totalTokenCount": 9},
                             "modelVersion": "fake-gemini-model"})  # fmt: skip


def gemini_fixture(name: str) -> bytes:
    return (GEMINI_DIR / name).read_bytes()


@dataclass(frozen=True)
class Adapter:
    name: str
    env_var: str
    key: str
    ok_body: bytes  # a complete good stream
    ok_texts: list[str]
    prefix: bytes  # what a stream must start with before text (Anthropic: message_start)
    text: Callable[[str], bytes]  # one event carrying text
    filler: bytes  # one event that yields nothing
    end: bytes  # a clean end
    endpoint: str  # the URL path posted to
    sent_key: Callable[[httpx.Request], str | None]  # the key as found in the request, or None
    build: Callable[..., Any]  # (base_url, key_env, clock, client, **cfg) -> provider
    module: str  # where `new_client` is looked up at call time


def _openai(base_url: str, key_env: str, clock: FakeClock, client: httpx.AsyncClient | None,
            **cfg: Any) -> OpenAICompatProvider:  # fmt: skip
    config = OpenAICompatConfig(**{"base_url": base_url, "key_env": key_env, "name": "openai", **cfg})
    return OpenAICompatProvider(config, clock=clock, client=client)


def _anthropic(base_url: str, key_env: str, clock: FakeClock, client: httpx.AsyncClient | None,
               **cfg: Any) -> AnthropicProvider:  # fmt: skip
    config = AnthropicConfig(**{"base_url": base_url, "key_env": key_env, **cfg})
    return AnthropicProvider(config, clock=clock, client=client)


def _gemini(base_url: str, key_env: str, clock: FakeClock, client: httpx.AsyncClient | None,
            **cfg: Any) -> GeminiProvider:  # fmt: skip
    config = GeminiConfig(**{"base_url": base_url, "key_env": key_env, **cfg})
    return GeminiProvider(config, clock=clock, client=client)


def _bearer(req: httpx.Request) -> str | None:
    value = req.headers.get("authorization")
    return value.removeprefix("Bearer ") if value is not None else None


OPENAI = Adapter(
    name="openai", env_var=compat.ENV, key=compat.FAKE_KEY, ok_body=compat.sse("openai_done.txt"),
    ok_texts=["tap ", "the blue button"], prefix=b"", text=lambda t: compat.delta(t),
    filler=compat.event({"choices": []}), end=compat.DONE, endpoint="/chat/completions",
    sent_key=_bearer, build=_openai, module="hc.providers.openai_compat",
)  # fmt: skip
ANTHROPIC = Adapter(
    name="anthropic", env_var=ANTHROPIC_ENV, key=ANTHROPIC_KEY, ok_body=compat.sse("anthropic.txt"),
    ok_texts=["Open", " the", " notes app"], prefix=START, text=text_delta, filler=PING,
    end=stop_reason("end_turn") + STOP, endpoint="/v1/messages",
    sent_key=lambda req: req.headers.get("x-api-key"), build=_anthropic, module="hc.providers.anthropic",
)  # fmt: skip
GEMINI = Adapter(
    name="gemini", env_var=GEMINI_ENV, key=GEMINI_KEY, ok_body=compat.sse("gemini_crlf.txt"),
    ok_texts=["Type ", "hello into", " the search field"], prefix=b"", text=gemini_text,
    filler=gemini_event({"usageMetadata": {}}), end=gemini_finish("STOP"), endpoint=GEMINI_PATH,
    sent_key=lambda req: req.headers.get("x-goog-api-key"), build=_gemini, module="hc.providers.gemini",
)  # fmt: skip
ADAPTERS = [OPENAI, ANTHROPIC, GEMINI]
IDS = [a.name for a in ADAPTERS]
HTTPS = "https://api.example.test"
LOCAL = "http://localhost:8080"


class AdapterEnv:
    """A fake clock, a timing log and the adapter's key in the environment (or none)."""

    def __init__(self, tmp: Path, monkeypatch: Any, adapter: Adapter, key: str | None = "default") -> None:
        self.adapter = adapter
        self.clock = FakeClock(date=datetime.date(2026, 12, 16))
        self.log = TimingLog(tmp / "logs", self.clock)
        self.path = tmp / "logs" / "timing-20261216.jsonl"
        value = adapter.key if key == "default" else key
        if value is None:
            monkeypatch.delenv(adapter.env_var, raising=False)
        else:
            monkeypatch.setenv(adapter.env_var, value)

    def tick(self, ms: int = 10) -> Callable[[], None]:
        return lambda: self.clock.advance(ms * 1_000_000)

    def provider(self, server: compat.Server | None, *, client: httpx.AsyncClient | None = None,
                 base_url: str = HTTPS, **cfg: Any) -> Any:  # fmt: skip
        if client is None and server is not None:
            client = server.client()
        return self.adapter.build(base_url, self.adapter.env_var, self.clock, client, **cfg)

    def run(self, provider: Any, req: ProviderRequest | None = None) -> AsyncGenerator[Chunk]:
        req = req or compat.request()
        # F089: these tests exercise the adapter's image encoding, so images come with a supported verdict
        support = (vision._make("planner", provider.name, req.model, provider.url_hash, True, "config")
                   if req.images else None)  # fmt: skip
        return stream_turn(provider, req, timing=self.log, clock=self.clock, first_chunk_timeout_s=5,
                           idle_timeout_s=5, image_support=support, job="planner")  # fmt: skip

    def spans(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def log_text(self) -> str:
        return self.path.read_text() if self.path.exists() else ""

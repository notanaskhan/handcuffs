"""OpenAI-compatible chat completions streaming adapter (F084, docs/sprints/F084.md rev 2).

One adapter for OpenAI, OpenRouter, Ollama, LM Studio and vLLM: POST `{base_url}/chat/completions` with
`stream: true`, parse the server-sent events (F081 `SSEParser`), yield `choices[0].delta.content` as
`Chunk`s. Run it under `stream_turn` (F016) for timing, first-chunk/idle timeouts and cancellation.

Docs checked 2026-12-16:
- OpenAI chat completions + streaming (`max_tokens` is deprecated in favour of `max_completion_tokens`;
  `data: [DONE]` ends the stream; `image_url` parts take base64 data URLs):
  https://developers.openai.com/api/reference/resources/chat
- OpenRouter streaming (`: OPENROUTER PROCESSING` comments; a mid-stream error is a top-level `error`
  object with `finish_reason: "error"`; pre-stream errors are HTTP status + `{"error": {"code": ...}}`):
  https://openrouter.ai/docs/api/reference/streaming
- Ollama OpenAI compatibility (local `http://localhost:11434/v1`, key "required but ignored"):
  https://docs.ollama.com/api/openai-compatibility
- LM Studio OpenAI compatibility (local `http://localhost:1234/v1`):
  https://lmstudio.ai/docs/developer/openai-compat
- vLLM OpenAI-compatible server (`--api-key` is checked as a Bearer token; default port 8000):
  https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/
- httpx 0.29.0: https://www.python-httpx.org/api/ and https://www.python-httpx.org/advanced/transports/

The request, client lifecycle, limits, deadline and error boundary are the shared core in `http_stream`
(F085 rev 2); this module supplies only the URL, headers, body and event reader.

Security (spec S-11):
- the key is read from `os.environ[config.key_env]` on every call; it lives only in the request headers
  and is never stored, logged or put in an error. A local base URL gets no key unless
  `send_key_locally=True`;
- every request passes `follow_redirects=False`, so even an injected client can't forward the key
  elsewhere. Every client has `trust_env=False`: an injected one must come from the connection pool
  with safe settings (`pool.check_client`, F090), or the constructor raises ValueError;
- `Accept-Encoding: identity` is sent, but a server may ignore it, and httpx inflates a compressed body
  inside `aiter_bytes()` before any of our limits apply. So any `Content-Encoding` other than identity
  is refused with a fixed error before a byte of the body (stream or error body) is read;
- every failure leaves `stream()` as a fresh `ProviderError` with a fixed message, raised outside any
  handler: no `__cause__`/`__context__`, and no frame on its traceback holds the key.
"""

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

import httpx

from hc.core.clock import Clock
from hc.providers import http_common as http
from hc.providers.base import Chunk, ProviderError, ProviderRequest, url_hash
from hc.providers.http_common import new_client
from hc.providers.http_stream import (
    DEADLINE,
    ENDED_EARLY,
    EVENT_TYPE,
    MALFORMED,
    MID_STREAM,
    SHAPE,
    TOO_MANY,
    ChunkCounter,
    HTTPStream,
    Prepared,
    decode_object,
)
from hc.providers.sse import SSEEvent
from hc.telemetry.timing import PROVIDERS

__all__ = ["DEADLINE", "ENDED_EARLY", "EVENT_TYPE", "MALFORMED", "MID_STREAM", "SHAPE", "TOO_MANY",
           "OpenAICompatConfig", "OpenAICompatProvider", "request_body"]  # fmt: skip

TOKEN_FIELDS = frozenset({"max_completion_tokens", "max_tokens"})
EVENT_TYPES = frozenset({None, "message"})


@dataclass(frozen=True, slots=True)
class OpenAICompatConfig:
    base_url: str
    key_env: str = field(repr=False)  # F087: no key env name in a repr
    name: str
    token_field: str | None = None  # None: max_completion_tokens for openai, max_tokens for the others
    connect_s: float = 5
    read_s: float = 30
    total_s: float = 120
    send_key_locally: bool = False

    def __post_init__(self) -> None:
        if self.name not in PROVIDERS:
            raise ValueError(f"name must be one of {sorted(PROVIDERS)}")
        http.check_connection(self.base_url, self.key_env, self.connect_s, self.read_s, self.total_s,
                              self.send_key_locally)  # fmt: skip
        if self.token_field is None:
            chosen = "max_completion_tokens" if self.name == "openai" else "max_tokens"
            object.__setattr__(self, "token_field", chosen)
        elif self.token_field not in TOKEN_FIELDS:
            raise ValueError(f"token_field must be one of {sorted(TOKEN_FIELDS)}")


def request_body(request: ProviderRequest, token_field: str) -> bytes:
    user: str | list[dict[str, Any]] = request.prompt
    if request.images:
        user = [{"type": "text", "text": request.prompt}]
        user += [{"type": "image_url", "image_url": {"url": http.png_data_url(i)}} for i in request.images]
    body = {
        "model": request.model,
        "stream": True,
        token_field: request.max_output_tokens,
        "messages": [{"role": "system", "content": request.system}, {"role": "user", "content": user}],
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


class OpenAICompatProvider:
    def __init__(self, config: OpenAICompatConfig, *, clock: Clock,
                 client: httpx.AsyncClient | None = None) -> None:  # fmt: skip
        if not isinstance(config, OpenAICompatConfig):
            raise TypeError("OpenAICompatProvider needs an OpenAICompatConfig")
        url, self._local = http.check_base_url(config.base_url)
        self._config = config
        self.url_hash = url_hash(config.base_url)  # F089: a vision verdict must name this route
        self._core = HTTPStream(http.endpoint(url, "chat/completions"), clock=clock, client=client,
                                new_client=self._new_client, total_s=config.total_s,
                                timeout=http.request_timeout(config.connect_s, config.read_s))  # fmt: skip
        self.name = config.name

    def __repr__(self) -> str:
        return f"OpenAICompatProvider(name={self.name!r})"  # no URL, header, key or key env (F087)

    def _new_client(self) -> httpx.AsyncClient:
        return new_client(self._config.connect_s, self._config.read_s)  # looked up at call time

    def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        if not isinstance(request, ProviderRequest):
            raise TypeError("stream needs a ProviderRequest")
        return self._core.stream(lambda: self._prepare(request), _Reader())

    def _prepare(self, request: ProviderRequest) -> Prepared:
        """Headers and body. `auth_headers` returns a key problem instead of raising it, so the error is
        raised here, in a frame that never held the key (and the core replaces it with a fresh one)."""
        cfg = self._config
        headers, problem = http.auth_headers(cfg.key_env, local=self._local,
                                             send_key_locally=cfg.send_key_locally,
                                             header="Authorization", prefix="Bearer ")  # fmt: skip
        if problem is not None:
            raise ProviderError(problem)
        return headers, request_body(request, str(cfg.token_field))


class _Reader:
    """Turns `data` events into chunks. `seq` counts the chunks actually yielded."""

    def __init__(self) -> None:
        self._chunks = ChunkCounter()
        self.truncated = False
        self.done = False

    def read(self, event: SSEEvent) -> list[Chunk]:
        if event.event not in EVENT_TYPES:
            raise ProviderError(EVENT_TYPE)
        if event.is_done:
            self.done = True
            return [self._chunks.chunk("", truncated=True)] if self.truncated else []
        text, finish = _content(_decode(event.data))
        if finish == "length":
            self.truncated = True
        return [self._chunks.chunk(text)] if text else []

    def end(self) -> list[Chunk]:
        raise ProviderError(ENDED_EARLY)


def _decode(data: str) -> dict[str, Any]:
    obj = decode_object(data)
    if obj.get("error") is not None:
        code = http.error_code(obj)
        raise ProviderError(MID_STREAM + (f" (code {code})" if code is not None else ""))
    return obj


def _content(obj: dict[str, Any]) -> tuple[str, object]:
    """(text, finish_reason) from `choices[0]`; ("", None) for shapes that carry no text."""
    choices = obj.get("choices")
    if not isinstance(choices, list):
        raise ProviderError(SHAPE)
    if not choices:
        return "", None
    choice = choices[0]
    if not isinstance(choice, dict):
        raise ProviderError(SHAPE)
    delta = choice.get("delta")
    if delta is None:
        delta = {}
    if not isinstance(delta, dict):
        raise ProviderError(SHAPE)
    text = delta.get("content")
    if text is None:
        text = ""
    if not isinstance(text, str):
        raise ProviderError(SHAPE)
    return text, choice.get("finish_reason")

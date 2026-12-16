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

Security (spec S-11):
- the key is read from `os.environ[config.key_env]` on every call; it lives only in the request headers
  and is never stored, logged or put in an error. A local base URL gets no key unless
  `send_key_locally=True`;
- every request passes `follow_redirects=False`, so even an injected client can't forward the key
  elsewhere. An adapter-made client also has `trust_env=False`; proxy and `.netrc` settings on an
  injected client (F090 warm connections) are the caller's responsibility;
- `Accept-Encoding: identity` is sent, but a server may ignore it, and httpx inflates a compressed body
  inside `aiter_bytes()` before any of our limits apply. So any `Content-Encoding` other than identity
  is refused with a fixed error before a byte of the body (stream or error body) is read;
- every failure leaves `stream()` as a fresh `ProviderError` with a fixed message, raised outside any
  handler: no `__cause__`/`__context__`, and no frame on its traceback holds the key.

Reading: `aiter_bytes()` without `chunk_size`. httpx 0.29.0's `ByteChunker` buffers until a whole
`chunk_size` is filled, which would hold small token events back. With identity bodies only (above),
each piece is one network read of at most 64 KiB; pieces are fed to the parser in READ_SLICE slices so
the per-feed event cap still applies.
"""

import json
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, aclosing
from dataclasses import dataclass
from typing import Any

import httpx

from hc.core.clock import Clock
from hc.providers import http_common as http
from hc.providers.base import Chunk, ProviderError, ProviderRequest, check_timeout
from hc.providers.http_common import new_client
from hc.providers.sse import SSEEvent, SSEParser
from hc.telemetry.timing import PROVIDERS

TOKEN_FIELDS = frozenset({"max_completion_tokens", "max_tokens"})
EVENT_TYPES = frozenset({None, "message"})

MALFORMED = "malformed JSON in stream"
SHAPE = "unexpected stream shape"
EVENT_TYPE = "unexpected event type"
ENDED_EARLY = "stream ended early"
TOO_MANY = "too many events in one read"
DEADLINE = "turn took longer than the total deadline"
MID_STREAM = "provider reported an error mid-stream"


@dataclass(frozen=True, slots=True)
class OpenAICompatConfig:
    base_url: str
    key_env: str
    name: str
    token_field: str | None = None  # None: max_completion_tokens for openai, max_tokens for the others
    connect_s: float = 5
    read_s: float = 30
    total_s: float = 120
    send_key_locally: bool = False

    def __post_init__(self) -> None:
        if self.name not in PROVIDERS:
            raise ValueError(f"name must be one of {sorted(PROVIDERS)}")
        http.check_key_env(self.key_env)
        http.check_base_url(self.base_url)
        if self.token_field is None:
            field = "max_completion_tokens" if self.name == "openai" else "max_tokens"
            object.__setattr__(self, "token_field", field)
        elif self.token_field not in TOKEN_FIELDS:
            raise ValueError(f"token_field must be one of {sorted(TOKEN_FIELDS)}")
        for name in ("connect_s", "read_s", "total_s"):
            check_timeout(getattr(self, name), name)
        if type(self.send_key_locally) is not bool:
            raise TypeError("send_key_locally must be a bool")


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
        if client is not None and not isinstance(client, httpx.AsyncClient):
            raise TypeError("client must be an httpx.AsyncClient")
        url, self._local = http.check_base_url(config.base_url)
        self._url = http.endpoint(url, "chat/completions")
        self._config = config
        self._clock = clock
        self._client = client
        self.name = config.name

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        """The boundary: anything that goes wrong comes out as a fresh, fixed-message ProviderError."""
        if not isinstance(request, ProviderRequest):
            raise TypeError("stream needs a ProviderRequest")
        failure: str | None = None
        try:
            async with aclosing(self._stream(request)) as chunks:
                async for chunk in chunks:
                    yield chunk
        except ProviderError as err:
            failure = str(err)  # every ProviderError on this path carries a fixed message
        except Exception as err:
            failure = http.transport_message(err)
        if failure is not None:
            raise ProviderError(failure)

    async def _stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        headers, problem = self._headers()
        if problem is not None:
            raise ProviderError(problem)
        content = request_body(request, str(self._config.token_field))
        async with AsyncExitStack() as stack:
            client = self._client
            if client is None:  # ours: closed on every exit; an injected client is never closed here
                client = await stack.enter_async_context(
                    new_client(self._config.connect_s, self._config.read_s)
                )
            chunks = await stack.enter_async_context(aclosing(self._send(client, headers, content)))
            async for chunk in chunks:
                yield chunk

    def _headers(self) -> tuple[dict[str, str], str | None]:
        """Headers, or an error message (returned, not raised: no traceback frame holds the key)."""
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream",
                   "Accept-Encoding": "identity"}  # fmt: skip
        if self._local and not self._config.send_key_locally:
            return headers, None
        key, problem = http.read_key(self._config.key_env, required=not self._local)
        if key is not None:
            headers["Authorization"] = f"Bearer {key}"
        return headers, problem

    async def _send(self, client: httpx.AsyncClient, headers: dict[str, str],
                    content: bytes) -> AsyncGenerator[Chunk]:  # fmt: skip
        start = self._clock.monotonic_ns()
        async with client.stream("POST", self._url, headers=headers, content=content,
                                 follow_redirects=False) as response:  # fmt: skip
            if response.status_code != 200:
                raise ProviderError(await http.status_message(response))
            http.check_encoding(response)
            if not http.content_type_ok(response):
                raise ProviderError(http.CONTENT_TYPE)
            async with aclosing(self._events(response, start)) as chunks:
                async for chunk in chunks:
                    yield chunk

    async def _events(self, response: httpx.Response, start: int) -> AsyncGenerator[Chunk]:
        parser = SSEParser()
        reader = _Reader()
        limit_ns = int(self._config.total_s * 1e9)
        async for piece in response.aiter_bytes():
            for i in range(0, len(piece), http.READ_SLICE):
                events = parser.feed(piece[i : i + http.READ_SLICE])
                if len(events) > http.MAX_EVENTS_PER_FEED:
                    raise ProviderError(TOO_MANY)
                for event in events:
                    for chunk in reader.read(event):
                        yield chunk
                    if reader.done:
                        return
            if self._clock.monotonic_ns() - start > limit_ns:
                raise ProviderError(DEADLINE)
        parser.close()
        raise ProviderError(ENDED_EARLY)


class _Reader:
    """Turns `data` events into chunks. `seq` counts the chunks actually yielded."""

    def __init__(self) -> None:
        self.seq = 0
        self.truncated = False
        self.done = False

    def _chunk(self, text: str, truncated: bool = False) -> Chunk:
        chunk = Chunk(self.seq, text, truncated)
        self.seq += 1
        return chunk

    def read(self, event: SSEEvent) -> list[Chunk]:
        if event.event not in EVENT_TYPES:
            raise ProviderError(EVENT_TYPE)
        if event.is_done:
            self.done = True
            return [self._chunk("", truncated=True)] if self.truncated else []
        text, finish = _content(_decode(event.data))
        if finish == "length":
            self.truncated = True
        return [self._chunk(text)] if text else []


def _decode(data: str) -> dict[str, Any]:
    bad = False
    try:
        obj = json.loads(data)
    except ValueError:
        bad = True  # raised outside the handler: no context holding the data
    if bad:
        raise ProviderError(MALFORMED)
    if not isinstance(obj, dict):
        raise ProviderError(SHAPE)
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

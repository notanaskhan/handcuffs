"""Anthropic Messages streaming adapter (F085, docs/sprints/F085.md rev 2).

POST `{base_url}/v1/messages` with `stream: true`, parse the server-sent events (F081 `SSEParser`, ending
at `message_stop`), yield `text_delta` text as `Chunk`s (`anthropic_events`). Run it under `stream_turn`
(F016). Every F084 rule (URL, key, redirects, encoding, limits, deadline, fresh errors, client lifecycle)
comes from the shared core in `http_stream` and the checks in `http_common`.

Docs checked 2026-12-16:
- Messages API (`POST /v1/messages`; headers `x-api-key`, `anthropic-version`, `content-type`; body
  `model`, `max_tokens`, `system`, `messages`, `stream`): https://platform.claude.com/docs/en/api/messages
- Versions: `anthropic-version` is a date; `2023-06-01` introduced the current streaming format (named
  events, no `[DONE]`); `2026-10-21` is the latest and removes `temperature`/`top_p`/`top_k`, which this
  adapter never sends. The value is pinned in config (default `2023-06-01`, per the contract):
  https://platform.claude.com/docs/en/api/versioning
- Streaming events and error events: https://platform.claude.com/docs/en/build-with-claude/streaming
- Errors (`{"type": "error", "error": {"type", "message"}, "request_id"}`; 529 `overloaded_error`):
  https://platform.claude.com/docs/en/api/errors
- Vision (base64 image block `{"type": "image", "source": {"type": "base64", "media_type", "data"}}`;
  per-image limit 10 MB base64 on the Claude API and 5 MB base64 on Amazon Bedrock; images before text
  work best): https://platform.claude.com/docs/en/build-with-claude/vision
- httpx 0.29.0: https://www.python-httpx.org/api/
- Effort and thinking (checked 2026-12-22, chrome-task): current models think adaptively when `thinking` is
  omitted, and thinking counts toward `max_tokens` (a tight cap can end with `stop_reason: "max_tokens"` and
  no answer text); `output_config: {"effort": "low"|"medium"|"high"|"xhigh"|"max"}` controls how much they
  think: https://platform.claude.com/docs/en/build-with-claude/thinking/adaptive and
  https://platform.claude.com/docs/en/build-with-claude/effort. `effort` is sent only when routing.toml sets
  it (older models reject it).
- Thinking and caching (checked 2026-12-22, speed, ADR 0069): `thinking` is sent per model by
  `anthropic_thinking` when routing sets `thinking` (the planner defaults to off, effort low); the system
  prompt goes as one text block with `cache_control: {"type": "ephemeral"}` (GA, no beta header; prefix
  match over tools, system, messages; a prefix under the model's minimum silently isn't cached):
  https://platform.claude.com/docs/en/build-with-claude/prompt-caching

Security (spec S-11): the key is read from `os.environ[config.key_env]` on every call and sent only as
`x-api-key` (never in the URL, an error or a log); a local base URL gets no key unless
`send_key_locally=True`. No `anthropic-beta` header is sent. Upstream error text is never echoed: only an
allowlisted error type.
"""

import json
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

import httpx

from hc.core.clock import Clock
from hc.core.refs import require
from hc.providers import http_common as http
from hc.providers.anthropic_events import END_EVENTS, AnthropicReader, describe_error_body
from hc.providers.anthropic_thinking import THINKING, thinking_field
from hc.providers.base import Chunk, ProviderError, ProviderRequest, url_hash
from hc.providers.http_common import new_client
from hc.providers.http_stream import HTTPStream, Prepared

__all__ = ["IMAGE_TOO_LARGE", "MAX_IMAGE_BASE64", "AnthropicConfig", "AnthropicProvider", "request_body"]

MAX_IMAGE_BASE64 = 5_000_000  # bytes of base64 per image: the strictest documented limit (5 MB, Bedrock)
DEFAULT_VERSION = "2023-06-01"
IMAGE_TOO_LARGE = "image too large for the provider"
_VERSION = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})


@dataclass(frozen=True, slots=True)
class AnthropicConfig:
    base_url: str
    key_env: str = field(repr=False)  # F087: no key env name in a repr
    anthropic_version: str = DEFAULT_VERSION
    connect_s: float = 5
    read_s: float = 30
    total_s: float = 120
    max_tokens_cap: int = 8192
    send_key_locally: bool = False
    effort: str | None = None  # chrome-task: output_config.effort; None sends nothing (the model's default)
    thinking: str | None = None  # speed: "off" | "on" (anthropic_thinking); None sends nothing
    cache_system: bool = True  # speed: mark the system prompt as a cache breakpoint

    def __post_init__(self) -> None:
        http.check_connection(self.base_url, self.key_env, self.connect_s, self.read_s, self.total_s,
                              self.send_key_locally)  # fmt: skip
        if type(self.anthropic_version) is not str or not _VERSION.fullmatch(self.anthropic_version):
            raise ValueError("anthropic_version must be a date like 2023-06-01")
        require(self.max_tokens_cap, int, "max_tokens_cap")
        if self.max_tokens_cap < 1:
            raise ValueError("max_tokens_cap must be >= 1")
        if self.effort is not None and (type(self.effort) is not str or self.effort not in EFFORTS):
            raise ValueError("effort must be one of low, medium, high, xhigh, max")
        if self.thinking is not None and (type(self.thinking) is not str or self.thinking not in THINKING):
            raise ValueError("thinking must be off or on")
        require(self.cache_system, bool, "cache_system")


def request_body(request: ProviderRequest, max_tokens_cap: int, effort: str | None = None, *,
                 thinking: str | None = None, cache_system: bool = False) -> bytes:  # fmt: skip
    """Sorted-key JSON. Images go before the text, as base64 PNG blocks; one over MAX_IMAGE_BASE64 is
    refused here, before any request is sent. `effort` (checked by AnthropicConfig) goes in output_config;
    `thinking` becomes the model's own `thinking` object (or none); `cache_system` sends the fixed system
    prompt as a cached text block, so every turn after the first reads it from the cache."""
    user: str | list[dict[str, Any]] = request.prompt
    if request.images:
        user = [_image_block(image) for image in request.images]
        user.append({"type": "text", "text": request.prompt})
    body = {
        "model": request.model,
        "max_tokens": min(request.max_output_tokens, max_tokens_cap),
        "stream": True,
        "system": _system(request.system) if cache_system else request.system,
        "messages": [{"role": "user", "content": user}],
    }
    if effort is not None:
        body["output_config"] = {"effort": effort}
    sent = thinking_field(request.model, thinking)
    if sent is not None:
        body["thinking"] = sent
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def _system(text: str) -> str | list[dict[str, Any]]:
    if not text:
        return text  # an empty text block is an API error; nothing to cache
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def _image_block(image: bytes) -> dict[str, Any]:
    data = http.png_base64(image)
    if len(data) > MAX_IMAGE_BASE64:
        raise ProviderError(IMAGE_TOO_LARGE)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, config: AnthropicConfig, *, clock: Clock,
                 client: httpx.AsyncClient | None = None) -> None:  # fmt: skip
        if not isinstance(config, AnthropicConfig):
            raise TypeError("AnthropicProvider needs an AnthropicConfig")
        url, self._local = http.check_base_url(config.base_url)
        self._config = config
        self.url_hash = url_hash(config.base_url)  # F089: a vision verdict must name this route
        self._core = HTTPStream(http.endpoint(url, "v1/messages"), clock=clock, client=client,
                                new_client=self._new_client, total_s=config.total_s,
                                describe=describe_error_body, end_events=END_EVENTS,
                                timeout=http.request_timeout(config.connect_s, config.read_s))  # fmt: skip

    def __repr__(self) -> str:
        return f"AnthropicProvider(name={self.name!r})"  # no URL, header, key or key env (F087)

    def _new_client(self) -> httpx.AsyncClient:
        return new_client(self._config.connect_s, self._config.read_s)  # looked up at call time

    def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        if not isinstance(request, ProviderRequest):
            raise TypeError("stream needs a ProviderRequest")
        return self._core.stream(lambda: self._prepare(request), AnthropicReader())

    def _prepare(self, request: ProviderRequest) -> Prepared:
        """Headers and body; a key problem is returned by `auth_headers` and raised here, in a frame that
        never held the key (the core then raises a fresh error with the same fixed message)."""
        cfg = self._config
        headers, problem = http.auth_headers(cfg.key_env, local=self._local,
                                             send_key_locally=cfg.send_key_locally,
                                             header="x-api-key")  # fmt: skip
        if problem is not None:
            raise ProviderError(problem)
        headers["anthropic-version"] = cfg.anthropic_version
        return headers, request_body(request, cfg.max_tokens_cap, cfg.effort, thinking=cfg.thinking,
                                     cache_system=cfg.cache_system)  # fmt: skip

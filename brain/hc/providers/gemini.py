"""Gemini `streamGenerateContent` adapter over server-sent events (F086, docs/sprints/F086.md rev 2).

POST `{base_url}/v1beta/models/{model}:streamGenerateContent?alt=sse`, parse the data-only server-sent
events (F081 `SSEParser`), yield `candidates[0]` text as `Chunk`s (`gemini_events`). Run it under
`stream_turn` (F016). Every F084 rule (URL, key, redirects, encoding, limits, deadline, fresh errors,
client lifecycle) comes from the shared core in `http_stream` and the checks in `http_common`.

Docs checked 2026-12-16:
- `models.streamGenerateContent` (`POST /v1beta/models/{model}:streamGenerateContent`), request body
  (`contents[].role`/`parts`, `systemInstruction` as a `Content` of text parts,
  `generationConfig.maxOutputTokens`), `Part.inlineData {mimeType, data}` (base64), the response and its
  enums: https://aistudio.google.com/api-reference/generate-content (formerly
  https://ai.google.dev/api/generate-content, which now redirects there)
- Streaming with `?alt=sse` and the `x-goog-api-key` header:
  https://aistudio.google.com/docs/text-generation?generate-content=true
- Inline image data limits the whole request (prompt, system instruction and inline bytes) to 20 MB:
  https://aistudio.google.com/docs/image-understanding?generate-content=true
- httpx 0.29.0: https://www.python-httpx.org/api/

Configuration notes:
- `base_url` is the host root (e.g. `https://generativelanguage.googleapis.com`); the adapter adds
  `/v1beta`, so a base URL with a `v1beta` path segment anywhere (any case) is refused;
- the model is the bare id (`gemini-2.5-flash`), without the `models/` prefix: the path segment must
  fullmatch `[A-Za-z0-9._-]+` and not be `.` or `..`, checked before any request.

Security (spec S-11): the key is read from `os.environ[config.key_env]` on every call and sent only as
`x-goog-api-key`, never as a `key=` query parameter (URLs end up in logs), never in an error or a log; a
local base URL gets no key unless `send_key_locally=True`. Upstream error text is never echoed.
"""

import json
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

import httpx

from hc.core.clock import Clock
from hc.providers import http_common as http
from hc.providers.base import Chunk, ProviderError, ProviderRequest, url_hash
from hc.providers.gemini_events import GeminiReader
from hc.providers.http_common import new_client
from hc.providers.http_stream import HTTPStream, Prepared

__all__ = ["BAD_MODEL", "MAX_REQUEST_BYTES", "REQUEST_TOO_LARGE", "GeminiConfig", "GeminiProvider",
           "request_body"]  # fmt: skip

MAX_REQUEST_BYTES = 20_000_000  # the documented 20 MB cap on a request carrying inline data
REQUEST_TOO_LARGE = "request too large for the provider"
BAD_MODEL = "model name must be letters, digits, '.', '_' or '-'"
BASE_VERSIONED = "base URL must not contain a /v1beta segment (the adapter adds it)"
_MODEL = re.compile(r"[A-Za-z0-9._-]+")


@dataclass(frozen=True, slots=True)
class GeminiConfig:
    base_url: str
    key_env: str = field(repr=False)  # F087: no key env name in a repr
    connect_s: float = 5
    read_s: float = 30
    total_s: float = 120
    send_key_locally: bool = False

    def __post_init__(self) -> None:
        http.check_connection(self.base_url, self.key_env, self.connect_s, self.read_s, self.total_s,
                              self.send_key_locally)  # fmt: skip
        url, _ = http.check_base_url(self.base_url)
        if "v1beta" in url.path.lower().split("/"):  # decoded path: %76 is "v" too
            raise ProviderError(BASE_VERSIONED)


def model_ok(model: str) -> bool:
    return _MODEL.fullmatch(model) is not None and model not in (".", "..")


def request_body(request: ProviderRequest) -> bytes:
    """Sorted-key JSON: the user text part first, then one `inlineData` PNG part per image. A body over
    MAX_REQUEST_BYTES is refused here, before any request is sent."""
    parts: list[dict[str, Any]] = [{"text": request.prompt}]
    parts += [{"inlineData": {"mimeType": "image/png", "data": http.png_base64(i)}} for i in request.images]
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "systemInstruction": {"parts": [{"text": request.system}]},
        "generationConfig": {"maxOutputTokens": request.max_output_tokens},
    }
    content = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    if len(content) > MAX_REQUEST_BYTES:
        raise ProviderError(REQUEST_TOO_LARGE)
    return content


class GeminiProvider:
    name = "gemini"

    def __init__(self, config: GeminiConfig, *, clock: Clock,
                 client: httpx.AsyncClient | None = None) -> None:  # fmt: skip
        if not isinstance(config, GeminiConfig):
            raise TypeError("GeminiProvider needs a GeminiConfig")
        self._base, self._local = http.check_base_url(config.base_url)
        self._config = config
        self.url_hash = url_hash(config.base_url)  # F089: a vision verdict must name this route
        timeout = http.request_timeout(config.connect_s, config.read_s)
        # Checks an injected client once (pool-issued, safe settings: F090); each turn re-targets it.
        self._core = HTTPStream(self._base, clock=clock, client=client, new_client=self._new_client,
                                total_s=config.total_s, timeout=timeout)  # fmt: skip

    def __repr__(self) -> str:
        return f"GeminiProvider(name={self.name!r})"  # no URL, header, key or key env (F087)

    def _new_client(self) -> httpx.AsyncClient:
        return new_client(self._config.connect_s, self._config.read_s)  # looked up at call time

    def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        """The URL carries the model, so each turn gets the core at its own URL. A bad model segment is
        refused by `_prepare`, before any request (the never-sent URL is then the bare base)."""
        if not isinstance(request, ProviderRequest):
            raise TypeError("stream needs a ProviderRequest")
        url = self._base
        if model_ok(request.model):
            url = http.endpoint(self._base, f"v1beta/models/{request.model}:streamGenerateContent")
            url = url.copy_merge_params({"alt": "sse"})
        return self._core.at(url).stream(lambda: self._prepare(request), GeminiReader())

    def _prepare(self, request: ProviderRequest) -> Prepared:
        """Headers and body; a key problem is returned by `auth_headers` and raised here, in a frame that
        never held the key (the core then raises a fresh error with the same fixed message)."""
        if not model_ok(request.model):
            raise ProviderError(BAD_MODEL)
        cfg = self._config
        headers, problem = http.auth_headers(cfg.key_env, local=self._local,
                                             send_key_locally=cfg.send_key_locally,
                                             header="x-goog-api-key")  # fmt: skip
        if problem is not None:
            raise ProviderError(problem)
        return headers, request_body(request)

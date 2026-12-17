"""STT adapter for OpenAI-compatible transcription endpoints: OpenAI and a whisper.cpp server (F095,
docs/sprints/F095.md rev 2, ADR 0019).

One non-streaming request per utterance: `POST {base_url}/{path}` (`path` is `audio/transcriptions` or
whisper.cpp's default `inference`), multipart with exactly `model`, `response_format=json`, an optional
`language` and `file` = an in-memory WAV (`multipart`). Never `prompt`, `stream` or any other field. The
answer is one JSON body, parsed strictly (`stt_parse`).

Docs checked 2026-12-17:
- OpenAI create transcription (fields, `response_format`, `language` ISO-639-1, `stream` not supported for
  whisper-1): https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create
- OpenAI speech-to-text guide ("Files can be up to 25 MB"): https://developers.openai.com/api/docs/guides/speech-to-text
- whisper.cpp server v1.9.6 (`POST /inference`, `--request-path`, `--inference-path`, `{"text": ...}` as
  application/json, `{"error": ...}` on failure, no auth of its own):
  https://github.com/ggml-org/whisper.cpp/blob/master/examples/server/README.md
- httpx 0.29.0 (`build_request`, `send(stream=True)`, `content=`): https://www.python-httpx.org/api/

Security (spec S-11, S-14), as the chat adapters:
- the key is read from the env on every call and lives only in the request headers; a local host gets no key
  unless `send_key_locally` (whisper_cpp on a local host only, enforced here and by routing). A remote
  whisper.cpp server (behind the user's own proxy) needs its key in HC_WHISPER_CPP_KEY;
- no redirects; an injected client must come from the pool (`check_client`); cookies cleared after each
  response; any `Content-Encoding` but identity refused before a byte is read; at most 64 KiB read;
- the whole call is bounded by `total_s`; every failure leaves `transcribe()` as a fresh ProviderError with a
  fixed message, raised outside any handler. Cancellation passes through;
- audio and transcript never reach a log, an error, a repr or a file.
"""

import asyncio
import secrets
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field

import httpx

from hc.core.clock import Clock
from hc.providers import http_common as http
from hc.providers import multipart, pool, stt_parse
from hc.providers.base import ProviderError, ProviderTimeout
from hc.providers.stt import (
    STT_DEFAULT_PATHS,
    STT_LOCAL_PROVIDERS,
    STT_PATHS,
    STT_PROVIDERS,
    SttRequest,
    SttResult,
    stt_usual_host,
)

__all__ = ["BUILD", "DEADLINE", "MAX_TOTAL_S", "TOO_LARGE", "OpenAISttProvider", "SttConfig"]

DEADLINE = "transcription took longer than the total deadline"
TOO_LARGE = "response too large"
BUILD = "could not build the request"
MAX_TOTAL_S = 120.0  # F095 security LOW 5: routing can't hold a speech request open longer
_LANGUAGE = frozenset(chr(c) for c in range(ord("a"), ord("z") + 1))


@dataclass(frozen=True, slots=True)
class SttConfig:
    base_url: str
    key_env: str = field(repr=False)  # F087: no key env name in a repr
    name: str
    path: str | None = None  # None: the provider's default (STT_DEFAULT_PATHS)
    language: str | None = None
    connect_s: float = 5
    read_s: float = 15
    total_s: float = 20
    send_key_locally: bool = False

    def __post_init__(self) -> None:
        if self.name not in STT_PROVIDERS:
            raise ValueError(f"name must be one of {list(STT_PROVIDERS)}")
        http.check_connection(self.base_url, self.key_env, self.connect_s, self.read_s, self.total_s,
                              self.send_key_locally)  # fmt: skip
        if self.path is None:
            object.__setattr__(self, "path", STT_DEFAULT_PATHS[self.name])
        elif self.path not in STT_PATHS:
            raise ValueError(f"path must be one of {sorted(STT_PATHS)}")
        if self.total_s > MAX_TOTAL_S:
            raise ValueError(f"total_s must be at most {MAX_TOTAL_S:g}")
        if self.send_key_locally and not self._local_whisper():
            raise ValueError("send_key_locally is only for whisper_cpp on a local host")
        if self.language is not None and not language_ok(self.language):
            raise ValueError("language must be a two-letter ISO-639-1 code")

    def _local_whisper(self) -> bool:
        url, local = http.check_base_url(self.base_url)
        return self.name in STT_LOCAL_PROVIDERS and stt_usual_host(self.name, url, local)


def language_ok(value: object) -> bool:
    return type(value) is str and len(value) == 2 and all(c in _LANGUAGE for c in value)


def _token() -> str:
    return secrets.token_hex(16)


class OpenAISttProvider:
    def __init__(self, config: SttConfig, *, clock: Clock, client: httpx.AsyncClient | None = None,
                 token: Callable[[], str] = _token) -> None:  # fmt: skip
        if not isinstance(config, SttConfig):
            raise TypeError("OpenAISttProvider needs an SttConfig")
        if client is not None:
            pool.check_client(client)
        url, self._local = http.check_base_url(config.base_url)
        self._url = http.endpoint(url, str(config.path))
        self._config = config
        self._clock = clock
        self._client = client
        self._token = token
        self._timeout = http.request_timeout(config.connect_s, config.read_s)
        self.name = config.name
        self.leaves_mac = not self._local or not stt_usual_host(config.name, url, self._local)

    def __repr__(self) -> str:
        return f"OpenAISttProvider(name={self.name!r})"  # no URL, header, key or key env (F087)

    def _new_client(self) -> httpx.AsyncClient:
        return http.new_client(self._config.connect_s, self._config.read_s)

    async def transcribe(self, request: SttRequest) -> SttResult:
        """The boundary: anything that goes wrong comes out as a fresh, fixed-message ProviderError."""
        if not isinstance(request, SttRequest):
            raise TypeError("transcribe needs an SttRequest")
        text: str | None = None
        failure: str | None = None
        timeout: str | None = None
        try:
            async with asyncio.timeout(self._config.total_s):
                text = await self._call(request)
        except ProviderError as err:
            failure = str(err)  # every ProviderError on this path carries a fixed message
        except TimeoutError:
            timeout = DEADLINE
        except httpx.TimeoutException as err:
            timeout = http.transport_message(err)  # "timed out"
        except Exception as err:
            failure = http.transport_message(err)
        if timeout is not None:
            raise ProviderTimeout(timeout)
        if failure is not None or text is None:
            raise ProviderError(failure or BUILD)
        return SttResult(text, request.audio.duration_ms)

    async def _call(self, request: SttRequest) -> str:
        cfg = self._config
        auth, problem = http.auth_headers(cfg.key_env, local=self._local,
                                          send_key_locally=cfg.send_key_locally, header="Authorization",
                                          prefix="Bearer ")  # fmt: skip
        if problem is not None:
            raise ProviderError(problem)
        fields: tuple[tuple[str, str], ...] = (("model", request.model), ("response_format", "json"))
        if cfg.language is not None:
            fields += (("language", cfg.language),)
        built = multipart.build(fields, multipart.wav_bytes(request.audio), self._token)
        if built is None:
            raise ProviderError(BUILD)
        content_type, body = built
        headers = {"Content-Type": content_type, "Accept": "application/json", "Accept-Encoding": "identity",
                   **auth}  # fmt: skip
        async with AsyncExitStack() as stack:
            client = self._client
            if client is None:  # ours: closed on every exit; an injected client is never closed here
                client = await stack.enter_async_context(self._new_client())
            elif client.is_closed:
                raise ProviderError(http.CLIENT_CLOSED)
            else:
                await pool.settle(client)
            try:
                return await self._send(client, headers, body)
            finally:
                client.cookies.clear()  # a shared client never carries one request's cookies into the next

    async def _send(self, client: httpx.AsyncClient, headers: dict[str, str], body: bytes) -> str:
        built = client.build_request("POST", self._url, headers=headers, content=body, timeout=self._timeout)
        response = await client.send(built, stream=True, follow_redirects=False)
        try:
            if response.status_code != 200:
                raise ProviderError(await http.status_message(response))
            http.check_encoding(response)
            if not _json_type(response):
                raise ProviderError(http.CONTENT_TYPE)
            data = await _read_capped(response)
        finally:
            await response.aclose()
        return stt_parse.parse_transcript(data)


def _json_type(response: httpx.Response) -> bool:
    kind = str(response.headers.get("content-type", ""))
    return kind.split(";", 1)[0].strip().lower() == "application/json"


async def _read_capped(response: httpx.Response) -> bytes:
    data = bytearray()
    async for piece in response.aiter_bytes():
        if len(data) + len(piece) > stt_parse.MAX_RESPONSE_BYTES:
            raise ProviderError(TOO_LARGE)
        data += piece
    return bytes(data)

"""The streaming core shared by the HTTP provider adapters (F085 rev 2 shared item 1; F084 rules).

An adapter supplies only its URL, a `prepare` callable (headers and body, built at call time so the key
is read fresh) and an `EventReader` that turns parsed server-sent events into `Chunk`s. Everything else
lives here, once:

- the boundary: anything that goes wrong leaves `stream()` as a fresh `ProviderError` with a fixed
  message, raised outside every handler, so it has no `__cause__`/`__context__` and no traceback frame
  that held the key (spec S-11);
- the client lifecycle: an adapter-made client (`new_client`, looked up by the adapter at call time) is
  closed on every exit, including cancellation; an injected client is never closed here;
- `follow_redirects=False` on every request, so even an injected client can't forward the key;
- status (`HTTP <status>` plus the adapter's safe detail), `check_encoding` before any byte of a body is
  read, and the `text/event-stream` content type;
- the body read unbuffered (`aiter_bytes()` without `chunk_size`: httpx 0.29.0's `ByteChunker` would hold
  small events back), fed to `SSEParser` in READ_SLICE slices, at most MAX_EVENTS_PER_FEED events per feed
  (every event counts, including ones the reader ignores), and a total per-turn deadline checked after
  every network read, so keep-alives or ignored events can't hold a turn open;
- the end: when the reader says `done`, nothing more is read; at EOF a stream cut inside an event (the
  parser's `ended_mid_event`) is "stream ended early", otherwise the reader's `end()` decides (an error
  for OpenAI and Anthropic, a truncated marker after `finishReason` for Gemini, F086). This is strict and
  fail-safe: even a final comment line (`: keep-alive`) without a line end counts as ending mid-event.

httpx 0.29.0: https://www.python-httpx.org/api/ and https://www.python-httpx.org/advanced/transports/
"""

import json
from collections.abc import AsyncGenerator, Callable
from contextlib import AsyncExitStack, aclosing
from typing import Any, Protocol

import httpx

from hc.core.clock import Clock
from hc.providers import http_common as http
from hc.providers.base import Chunk, ProviderError, check_timeout
from hc.providers.sse import SSEEvent, SSEParser

MALFORMED = "malformed JSON in stream"
SHAPE = "unexpected stream shape"
EVENT_TYPE = "unexpected event type"
ENDED_EARLY = "stream ended early"
TOO_MANY = "too many events in one read"
DEADLINE = "turn took longer than the total deadline"
MID_STREAM = "provider reported an error mid-stream"

BASE_HEADERS = {"Content-Type": "application/json", "Accept": "text/event-stream",
                "Accept-Encoding": "identity"}  # fmt: skip

Prepared = tuple[dict[str, str], bytes]


class EventReader(Protocol):
    """Per-turn state that turns events into chunks. Raise `ProviderError` with a fixed message on a bad
    event; set `done` on the clean end."""

    @property
    def done(self) -> bool: ...

    def read(self, event: SSEEvent) -> list[Chunk]: ...

    def end(self) -> list[Chunk]: ...


class HTTPStream:
    def __init__(self, url: httpx.URL, *, clock: Clock, client: httpx.AsyncClient | None,
                 new_client: Callable[[], httpx.AsyncClient], total_s: float,
                 describe: Callable[[bytes], str | None] = http.code_suffix,
                 end_events: frozenset[str] = frozenset()) -> None:  # fmt: skip
        if client is not None and not isinstance(client, httpx.AsyncClient):
            raise TypeError("client must be an httpx.AsyncClient")
        check_timeout(total_s, "total_s")
        self._url = url
        self._clock = clock
        self._client = client
        self._new_client = new_client
        self._limit_ns = int(total_s * 1e9)
        self._describe = describe
        self._end_events = end_events

    def __repr__(self) -> str:
        return "HTTPStream()"  # no URL (Gemini's holds the model), header or key (F087)

    async def stream(self, prepare: Callable[[], Prepared], reader: EventReader) -> AsyncGenerator[Chunk]:
        """The boundary: anything that goes wrong comes out as a fresh, fixed-message ProviderError."""
        failure: str | None = None
        try:
            async with aclosing(self._stream(prepare, reader)) as chunks:
                async for chunk in chunks:
                    yield chunk
        except ProviderError as err:
            failure = str(err)  # every ProviderError on this path carries a fixed message
        except Exception as err:
            failure = http.transport_message(err)
        if failure is not None:
            raise ProviderError(failure)

    async def _stream(self, prepare: Callable[[], Prepared], reader: EventReader) -> AsyncGenerator[Chunk]:
        headers, content = prepare()
        async with AsyncExitStack() as stack:
            client = self._client
            if client is None:  # ours: closed on every exit; an injected client is never closed here
                client = await stack.enter_async_context(self._new_client())
            chunks = await stack.enter_async_context(aclosing(self._send(client, headers, content, reader)))
            async for chunk in chunks:
                yield chunk

    async def _send(self, client: httpx.AsyncClient, headers: dict[str, str], content: bytes,
                    reader: EventReader) -> AsyncGenerator[Chunk]:  # fmt: skip
        start = self._clock.monotonic_ns()
        async with client.stream("POST", self._url, headers={**BASE_HEADERS, **headers}, content=content,
                                 follow_redirects=False) as response:  # fmt: skip
            if response.status_code != 200:
                raise ProviderError(await http.status_message(response, self._describe))
            http.check_encoding(response)
            if not http.content_type_ok(response):
                raise ProviderError(http.CONTENT_TYPE)
            async with aclosing(self._events(response, start, reader)) as chunks:
                async for chunk in chunks:
                    yield chunk

    async def _events(self, response: httpx.Response, start: int,
                      reader: EventReader) -> AsyncGenerator[Chunk]:  # fmt: skip
        parser = SSEParser(self._end_events)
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
            if self._clock.monotonic_ns() - start > self._limit_ns:
                raise ProviderError(DEADLINE)
        parser.close()
        if parser.ended_mid_event:  # cut inside an event: never a clean end, whatever came before
            raise ProviderError(ENDED_EARLY)
        for chunk in reader.end():
            yield chunk


def decode_object(data: str) -> dict[str, Any]:
    """One event's JSON data as an object; a fixed error otherwise (the data is never echoed)."""
    bad = False
    try:
        obj = json.loads(data)
    except ValueError, RecursionError:  # also: too deep for a recursive decoder
        bad = True  # raised outside the handler: no context holding the data
    if bad:
        raise ProviderError(MALFORMED)
    if not isinstance(obj, dict):
        raise ProviderError(SHAPE)
    return obj


class ChunkCounter:
    """`seq` counts the chunks actually yielded, from 0."""

    def __init__(self) -> None:
        self.seq = 0

    def chunk(self, text: str, truncated: bool = False) -> Chunk:
        chunk = Chunk(self.seq, text, truncated)
        self.seq += 1
        return chunk

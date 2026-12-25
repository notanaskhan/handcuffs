"""The streaming core shared by the HTTP provider adapters (F085 rev 2 shared item 1; F084 rules).

An adapter supplies only its URL, a `prepare` callable (headers and body, built at call time so the key
is read fresh) and an `EventReader` that turns parsed server-sent events into `Chunk`s. Everything else
lives here, once:

- the boundary: anything that goes wrong leaves `stream()` as a fresh `ProviderError` with a fixed
  message, raised outside every handler, so it has no `__cause__`/`__context__` and no traceback frame
  that held the key (spec S-11);
- the client lifecycle: an adapter-made client (`new_client`, looked up by the adapter at call time) is
  closed on every exit, including cancellation; an injected client must come from the pool (`pool.
  check_client`, F090), is never closed here, and a closed one is the fixed CLIENT_CLOSED error;
- a pooled client's in-flight warm-up is awaited briefly before the request (`pool.settle`), the route's
  own timeouts go with every request (`timeout=`, so jobs sharing a client keep theirs), and cookies are
  cleared after every response;
- `follow_redirects=False` on every request, so even an injected client can't forward the key;
- status (`HTTP <status>` plus the adapter's safe detail), `check_encoding` before any byte of a body is
  read, and the `text/event-stream` content type;
- the body read unbuffered (`aiter_bytes()` without `chunk_size`: httpx 0.29.0's `ByteChunker` would hold
  small events back), fed to `SSEParser` in READ_SLICE slices, at most MAX_EVENTS_PER_FEED events per feed
  (every event counts, including ones the reader ignores), and a total per-turn deadline checked after
  every network read, so keep-alives or ignored events can't hold a turn open;
- the end: when the reader says `done`, nothing more is parsed. F085 rule 8 now means "nothing after the
  end marker is *parsed*" (F090, ADR 0010): to return the keep-alive connection to the pool, the rest of
  the body (normally only the chunked terminator) is stepped through, reading at most one more network
  piece within DRAIN_S; a piece that holds any byte is discarded and the connection closed. When bytes
  follow the end marker in the same read, nothing more is read at all. Cost: a server that keeps the body
  open after the end marker delays the turn's end by up to DRAIN_S (0.25 s). At EOF a stream cut inside
  an event (the
  parser's `ended_mid_event`) is "stream ended early", otherwise the reader's `end()` decides (an error
  for OpenAI and Anthropic, a truncated marker after `finishReason` for Gemini, F086). This is strict and
  fail-safe: even a final comment line (`: keep-alive`) without a line end counts as ending mid-event.

httpx 0.29.0: https://www.python-httpx.org/api/ and https://www.python-httpx.org/advanced/transports/
"""

import asyncio
import contextlib
import copy
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import AsyncExitStack, aclosing
from typing import Any, Protocol

import httpx

from hc.core.clock import Clock
from hc.providers import http_common as http
from hc.providers import pool
from hc.providers.base import Chunk, ProviderError, check_timeout
from hc.providers.sse import SSEEvent, SSEParser
from hc.telemetry.usage import Usage

MALFORMED = "malformed JSON in stream"
SHAPE = "unexpected stream shape"
EVENT_TYPE = "unexpected event type"
ENDED_EARLY = "stream ended early"
TOO_MANY = "too many events in one read"
DEADLINE = "turn took longer than the total deadline"
MID_STREAM = "provider reported an error mid-stream"

DRAIN_S = 0.25

BASE_HEADERS = {"Content-Type": "application/json", "Accept": "text/event-stream",
                "Accept-Encoding": "identity"}  # fmt: skip

Prepared = tuple[dict[str, str], bytes]


class EventReader[T](Protocol):
    """Per-turn state that turns events into chunks (the computer-use stream: calls, then a turn). Raise
    `ProviderError` with a fixed message on a bad event; set `done` on the clean end."""

    @property
    def done(self) -> bool: ...

    def read(self, event: SSEEvent) -> list[T]: ...

    def end(self) -> list[T]: ...


class HTTPStream:
    def __init__(self, url: httpx.URL, *, clock: Clock, client: httpx.AsyncClient | None,
                 new_client: Callable[[], httpx.AsyncClient], total_s: float,
                 describe: Callable[[bytes], str | None] = http.code_suffix,
                 end_events: frozenset[str] = frozenset(),
                 timeout: httpx.Timeout | None = None) -> None:  # fmt: skip
        if client is not None:
            pool.check_client(client)
        check_timeout(total_s, "total_s")
        self._timeout = timeout if timeout is not None else http.request_timeout(5, 30)
        self._url = url
        self._clock = clock
        self._client = client
        self._new_client = new_client
        self._limit_ns = int(total_s * 1e9)
        self._describe = describe
        self._end_events = end_events

    def at(self, url: httpx.URL) -> HTTPStream:
        """The same core (client already checked, same limits) at another URL: Gemini's per-model path."""
        core = copy.copy(self)
        core._url = url
        return core

    def __repr__(self) -> str:
        return "HTTPStream()"  # no URL (Gemini's holds the model), header or key (F087)

    async def stream[T](self, prepare: Callable[[], Prepared], reader: EventReader[T]) -> AsyncGenerator[T]:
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

    async def _stream[T](self, prepare: Callable[[], Prepared], reader: EventReader[T]) -> AsyncGenerator[T]:
        headers, content = prepare()
        async with AsyncExitStack() as stack:
            client = self._client
            if client is None:  # ours: closed on every exit; an injected client is never closed here
                client = await stack.enter_async_context(self._new_client())
            elif client.is_closed:
                raise ProviderError(http.CLIENT_CLOSED)
            else:
                await pool.settle(client)
            chunks = await stack.enter_async_context(aclosing(self._send(client, headers, content, reader)))
            async for chunk in chunks:
                yield chunk

    async def _send[T](self, client: httpx.AsyncClient, headers: dict[str, str], content: bytes,
                       reader: EventReader[T]) -> AsyncGenerator[T]:  # fmt: skip
        start = self._clock.monotonic_ns()
        try:
            async with client.stream("POST", self._url, headers={**BASE_HEADERS, **headers}, content=content,
                                     follow_redirects=False, timeout=self._timeout) as response:  # fmt: skip
                if response.status_code != 200:
                    raise ProviderError(await http.status_message(response, self._describe))
                http.check_encoding(response)
                if not http.content_type_ok(response):
                    raise ProviderError(http.CONTENT_TYPE)
                async with aclosing(self._events(response, start, reader)) as chunks:
                    async for chunk in chunks:
                        yield chunk
        finally:
            client.cookies.clear()  # a shared client never carries one turn's cookies into the next

    async def _events[T](self, response: httpx.Response, start: int,
                         reader: EventReader[T]) -> AsyncGenerator[T]:  # fmt: skip
        parser = SSEParser(self._end_events)
        pieces = response.aiter_bytes()  # one iterator: the drain continues it (a second would refuse)
        async for piece in pieces:
            for i in range(0, len(piece), http.READ_SLICE):
                rest = piece[i + http.READ_SLICE :]
                events = parser.feed(piece[i : i + http.READ_SLICE])
                if len(events) > http.MAX_EVENTS_PER_FEED:
                    raise ProviderError(TOO_MANY)
                for event in events:
                    for chunk in reader.read(event):
                        yield chunk
                    if reader.done:
                        if not parser.trailing and not rest.strip(b"\r\n"):
                            await _drain(pieces)  # clean end: step to the message end for keep-alive
                        return
            if self._clock.monotonic_ns() - start > self._limit_ns:
                raise ProviderError(DEADLINE)
        parser.close()
        if parser.ended_mid_event:  # cut inside an event: never a clean end, whatever came before
            raise ProviderError(ENDED_EARLY)
        for chunk in reader.end():
            yield chunk


async def _drain(pieces: AsyncIterator[bytes]) -> None:
    """Step a cleanly ended stream to its HTTP message end so the connection can be reused. No body byte is
    expected (the end marker was the last one): the first non-empty piece, any error, or DRAIN_S passing
    stops here and the connection is then closed instead. Nothing read here is parsed or kept."""
    with contextlib.suppress(Exception):
        async with asyncio.timeout(DRAIN_S):
            async for piece in pieces:
                if piece:
                    return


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

    def chunk(self, text: str, truncated: bool = False, usage: Usage | None = None) -> Chunk:
        chunk = Chunk(self.seq, text, truncated, usage)
        self.seq += 1
        return chunk

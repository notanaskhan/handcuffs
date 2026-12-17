"""F090: after a stream's clean end the rest of the HTTP message (normally just the chunked terminator) is
stepped through, so the keep-alive connection is reused. F085 rule 8 still holds: nothing after the end
marker is parsed, and when bytes follow the marker in the same read nothing more is read at all (the
connection is closed instead). A server that sends more body after the end is never waited on for long."""

import asyncio
from pathlib import Path

import pytest

from hc.core.clock import FakeClock
from hc.providers import http_stream
from hc.providers.pool import ClientPool
from hc.providers.sse import SSEParser
from unit.providers.compat_helpers import DONE, delta, request
from unit.providers.pool_helpers import router, sse_reply, text_of
from unit.providers.uds_server import SSE, Reply, Seen, UDSServer


def test_parser_reports_bytes_after_the_end_marker() -> None:
    clean = SSEParser()
    clean.feed(delta("a") + DONE)
    assert clean.trailing is False
    crlf = SSEParser()
    crlf.feed(b"data: [DONE]\r\n\r\n")
    assert crlf.trailing is False
    dirty = SSEParser()
    dirty.feed(DONE + b"data: junk\n\n")
    assert dirty.trailing is True
    named = SSEParser(frozenset({"message_stop"}))
    named.feed(b"event: message_stop\ndata: {}\n\n: comment\n")
    assert named.trailing is True
    assert SSEParser().trailing is False


@pytest.mark.asyncio
async def test_bytes_after_done_close_the_connection_and_are_never_parsed(short_tmp: Path) -> None:
    def respond(seen: Seen) -> Reply:
        if b"dirty" in seen.body:
            return Reply(200, SSE, [delta("hi") + DONE + b"data: {not json\n\n"], chunked=True)
        return sse_reply(seen)

    async with UDSServer(short_tmp / "s", respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        assert await text_of(provider) == "hi"
        chunks = [c.text async for c in provider.stream(request(prompt="dirty"))]
        assert chunks == ["hi"]  # the junk after [DONE] never reached the parser
        assert await text_of(provider) == "hi"
        await pool.aclose()
    assert server.accepts == 2  # the dirty stream's connection was not reused


@pytest.mark.timing
@pytest.mark.asyncio
async def test_more_body_after_a_clean_end_is_not_waited_on(short_tmp: Path) -> None:
    def respond(seen: Seen) -> Reply:
        return Reply(200, SSE, [delta("hi") + DONE, b": late\n\n", b": later\n\n"], chunked=True, gap_s=0.1)

    async with UDSServer(short_tmp / "s", respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        loop = asyncio.get_running_loop()
        start = loop.time()
        assert await text_of(provider) == "hi"
        assert loop.time() - start < 0.1 + http_stream.DRAIN_S + 0.1  # one gap, then at most the drain bound
        assert await text_of(provider) == "hi"  # a second turn
        await pool.aclose()
    assert server.accepts == 2  # the first connection was dropped (a body byte after the end), not reused


def test_drain_bounds_are_small() -> None:
    assert http_stream.DRAIN_S <= 0.25

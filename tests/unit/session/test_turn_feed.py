"""F066 TurnFeed unit tests (docs/sprints/F066.md § 1.4-1.7, § 4.3; Rev 2 R2, R4, R5, R9, R11; security LOWs
L1, L4, L5): the reader, its queue, its end kinds and its close."""

import asyncio
import gc
import time
from collections.abc import AsyncGenerator
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef
from hc.lang.dedupe import DispatchLedger, NumberedLine
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import Fail, FakeProvider, Text
from hc.providers.vision import VisionRefused
from hc.session import turn_feed
from hc.session.run_cost import Tally
from hc.session.turn_feed import MAX_QUEUED_CHARS, MAX_QUEUED_LINES, End, TurnFeed
from unit.session.run_support import Spans

pytestmark = pytest.mark.asyncio
CANARY = "CANARY-f066-feed-do-not-print"
APP = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")


class Boom(BaseException):
    """Escapes the reader's `except Exception`: only a done-callback keeps it from being logged."""


def request() -> ProviderRequest:
    return ProviderRequest(agent=AgentId("agt_cli"), turn=TurnId.new(), app=APP, model="fake-model",
                           system="s",
                           prompt="p", max_output_tokens=1024)  # fmt: skip


def make(
    provider: Any, *, close_s: float = turn_feed.FEED_CLOSE_S
) -> tuple[TurnFeed, DispatchLedger, list[Tally]]:
    ledger = DispatchLedger()
    priced: list[Tally] = []
    feed = TurnFeed(provider, request(), ledger=ledger, clock=FakeClock(), timing=Spans(),
                    record=priced.append,
                    first_chunk_timeout_s=5.0, idle_timeout_s=5.0, close_s=close_s)  # fmt: skip
    return feed, ledger, priced


async def drain(feed: TurnFeed) -> tuple[list[NumberedLine], End]:
    got: list[NumberedLine] = []
    while True:
        item = await feed.next()
        if isinstance(item, End):
            return got, item
        got.append(item)


async def ended(feed: TurnFeed) -> None:
    for _ in range(2000):
        if feed.end is not None:
            return
        await asyncio.sleep(0.001)
    raise AssertionError("the feed never ended")


class Chunks:
    name = "fake"
    url_hash = None

    def __init__(self, *chunks: Chunk) -> None:
        self.chunks = chunks
        self.closed = False

    async def stream(self, _request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            for chunk in self.chunks:
                yield chunk
        finally:
            self.closed = True


async def test_lines_come_in_order_then_ok() -> None:
    feed, _, priced = make(FakeProvider([Text("tap e1\ntap"), Text(" e2\n"), Text('say "x"')]))
    feed.start()
    lines, end = await drain(feed)
    assert [(n.line_no, n.text) for n in lines] == [(1, "tap e1"), (2, "tap e2"), (3, 'say "x"')]
    assert end is End.OK
    await feed.aclose()
    assert len(priced) == 1


async def test_truncated_chunk_text_is_never_fed() -> None:  # Rev 2 R2, mutant 23
    provider = Chunks(Chunk(0, "tap e8\n"), Chunk(1, "tap e9\n", truncated=True))
    feed, _, _ = make(provider)
    feed.start()
    first = await feed.next()
    assert isinstance(first, NumberedLine) and first.text == "tap e8"
    await ended(feed)
    assert await feed.next() is End.TRUNCATED
    assert feed.complete == 1  # the truncated chunk's line was never split out
    await feed.aclose()


@pytest.mark.parametrize(("script", "kind"), [
    ([Text("tap e1\n"), Fail("x")], End.PROVIDER),
    ([Text("tap e1\n"), Fail("provider stopped the response")], End.REFUSED),
    ([Text("tap e1\n"), Fail("provider stopped the response (SAFETY)")], End.REFUSED),
    ([Text("tap e1\n"), Fail("provider stopped the response (made up)")], End.REFUSED),
    ([Text("tap e1\n"), Fail("provider stopped the responses")], End.PROVIDER),
    ([Text("tap e1\n"), Fail(f"provider stopped the response {CANARY}")], End.PROVIDER),
])  # fmt: skip
async def test_end_kinds_keep_no_provider_text(script: list[Any], kind: End) -> None:  # L1, I9, mutant 12
    feed, _, _ = make(FakeProvider(script))
    feed.start()
    await ended(feed)
    assert await feed.next() is kind  # a failure drops the queued line too
    blob = repr(vars(feed))
    assert CANARY not in blob and "stopped the response" not in blob
    assert not any(isinstance(v, BaseException) for v in vars(feed).values())
    await feed.aclose()


async def test_a_failure_drops_the_queue() -> None:  # mutant 5
    feed, _, _ = make(FakeProvider([Text("tap e1\ntap e2\ntap e3\n"), Fail("x")]))
    feed.start()
    await ended(feed)
    assert await feed.next() is End.PROVIDER
    assert await feed.next() is End.PROVIDER


def fake_stream(chunks: list[Chunk], then: BaseException) -> Any:
    async def stream_turn(*_a: Any, **_k: Any) -> AsyncGenerator[Chunk]:
        for chunk in chunks:
            yield chunk
        raise then

    return stream_turn


@pytest.mark.parametrize("kind", ["vision", "internal"])
async def test_vision_and_internal_drop_the_queue(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:  # R11
    error: BaseException = (VisionRefused(job=None, provider="fake", model="m", source="unknown")
                            if kind == "vision" else RuntimeError(CANARY))  # fmt: skip
    monkeypatch.setattr(turn_feed, "stream_turn", fake_stream([Chunk(0, "tap e1\ntap e2\n")], error))
    feed, _, priced = make(None)
    feed.start()
    await ended(feed)
    if kind == "vision":
        with pytest.raises(VisionRefused):
            await feed.next()
        await feed.aclose()
        assert priced == [] or all(t.not_sent for t in priced)
    else:
        assert await feed.next() is End.INTERNAL
        assert CANARY not in repr(vars(feed))
        await feed.aclose()


async def test_blank_line_flood_is_not_queued() -> None:  # Rev 2 R9
    feed, _, _ = make(FakeProvider([Text("\n" * 1000), Text(" \t\n" * 1000), Text("tap e8\n")]))
    feed.start()
    lines, end = await drain(feed)
    assert end is End.OK and [(n.line_no, n.text) for n in lines] == [(2001, "tap e8")]
    assert feed.complete == 2001


async def test_only_spaces_and_tabs_count_as_blank() -> None:  # a pure whitespace check, not a parse
    odd = ["\u00a0", "\r", "\x0b", "\u2028x", "#"]  # "\r\r\n": the splitter takes one \r with the newline
    feed, _, _ = make(FakeProvider([Text("".join(f"{x}\r\n" if x == "\r" else f"{x}\n" for x in odd))]))
    feed.start()
    lines, end = await drain(feed)
    assert end is End.OK and [n.text for n in lines] == odd


@pytest.mark.parametrize(("count", "kind"), [(MAX_QUEUED_LINES, End.OK), (MAX_QUEUED_LINES + 1, End.STREAM)])
async def test_the_line_cap(count: int, kind: End) -> None:  # mutant 8
    provider = Chunks(*(Chunk(i, "# x\n") for i in range(count)))
    feed, _, _ = make(provider)
    feed.start()
    await ended(feed)
    assert feed.end is kind and provider.closed
    if kind is End.OK:
        lines, end = await drain(feed)
        assert len(lines) == count and end is End.OK


@pytest.mark.parametrize(("extra", "kind"), [(0, End.OK), (1, End.STREAM)])
async def test_the_char_cap(extra: int, kind: End) -> None:  # mutant 8: exactly at the cap, then one over
    line = 65_536  # TurnStream's per-line cap (hc.lang.lines.DEFAULT_MAX_LINE): each line stays within it
    assert MAX_QUEUED_CHARS % line == 0
    chunks = [Chunk(i, "#" * line + "\n") for i in range(MAX_QUEUED_CHARS // line)]
    if extra:
        chunks.append(Chunk(len(chunks), "#" * extra + "\n"))
    feed, _, _ = make(Chunks(*chunks))
    feed.start()
    await ended(feed)
    assert feed.end is kind
    if kind is End.OK:
        lines, end = await drain(feed)
        assert sum(len(n.text) for n in lines) == MAX_QUEUED_CHARS and end is End.OK


async def test_aclose_is_idempotent_and_safe_before_start() -> None:
    feed, ledger, priced = make(FakeProvider([Text("tap e1\n")]))
    await feed.aclose()
    await feed.aclose()
    assert feed.closed and priced == []
    assert await feed.next() is End.CLOSED
    assert ledger.accept(feed.turn, 1, "x") is False


def hung(*, hold_s: float, then: BaseException | None, started: asyncio.Event) -> Any:
    """A stream_turn stand-in that, once cancelled, keeps running `hold_s` (shielded), then raises `then`."""

    async def stream_turn(*_a: Any, **_k: Any) -> AsyncGenerator[Chunk]:
        yield Chunk(0, "tap e1\n")
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            loop = asyncio.get_running_loop()
            end = loop.time() + hold_s
            while loop.time() < end:
                try:
                    await asyncio.shield(asyncio.sleep(end - loop.time()))
                except asyncio.CancelledError:
                    continue
            if then is not None:
                raise then from None
            return

    return stream_turn


@pytest.mark.timing
async def test_abandoned_reader_is_priced_once(monkeypatch: pytest.MonkeyPatch) -> None:  # R5, L4, mutant 25
    started = asyncio.Event()
    monkeypatch.setattr(turn_feed, "stream_turn", hung(hold_s=0.4, then=None, started=started))
    feed, _, priced = make(None, close_s=0.02)
    feed.start()
    await started.wait()
    begun = time.monotonic()
    await feed.aclose()
    assert (
        time.monotonic() - begun < 0.2
    )  # bounded: asyncio.wait, never wait_for (which waits the cancel out)
    assert len(priced) == 1
    await asyncio.sleep(0.6)  # the abandoned reader finishes now
    assert len(priced) == 1


@pytest.mark.timing
async def test_double_cancel_during_aclose(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:  # R4, L5, mutant 24
    started = asyncio.Event()
    monkeypatch.setattr(turn_feed, "stream_turn", hung(hold_s=0.3, then=Boom(CANARY), started=started))
    feed, ledger, _ = make(None, close_s=5.0)
    feed.start()
    await started.wait()
    outer = asyncio.ensure_future(feed.aclose())
    await asyncio.sleep(0.01)
    outer.cancel()
    await asyncio.sleep(0)
    outer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await outer
    assert ledger.accept(feed.turn, 99, "x") is False and feed.closed
    assert await feed.next() is End.CLOSED
    begun = time.monotonic()
    await asyncio.wait_for(feed.aclose(), 1.0)  # a second close is a no-op
    assert time.monotonic() - begun < 0.05
    await asyncio.sleep(0.5)  # the hung reader now raises Boom(CANARY)
    gc.collect()
    await asyncio.sleep(0)
    out = capsys.readouterr()
    assert CANARY not in caplog.text + out.out + out.err
    assert "never retrieved" not in caplog.text + out.err


async def test_stream_end_instant_is_kept() -> None:  # Rev 2 R10
    clock = FakeClock(start_ns=5_000)
    ledger = DispatchLedger()
    feed = TurnFeed(FakeProvider([Text("tap e1\n")]), request(), ledger=ledger, clock=clock, timing=Spans(),
                    record=lambda _t: None, first_chunk_timeout_s=5.0, idle_timeout_s=5.0)  # fmt: skip
    feed.start()
    assert feed.requested_ns == 5_000
    clock.advance(900_000_000)
    await drain(feed)
    assert feed.ended_ns == feed.requested_ns + 900_000_000
    assert feed.model_ms() == 900.0
    await feed.aclose()


@pytest.mark.parametrize("ending", ["truncated", "provider"])
async def test_a_failure_never_flushes_the_partial_line(ending: str) -> None:  # mutant 6
    provider = (Chunks(Chunk(0, "tap e8\ntap e9"), Chunk(1, "", truncated=True)) if ending == "truncated"
                else FakeProvider([Text("tap e8\ntap e9"), Fail("x")]))  # fmt: skip
    feed, _, _ = make(provider)
    feed.start()
    await ended(feed)
    assert feed.complete == 1  # `tap e9` never became a line
    assert await feed.next() is (End.TRUNCATED if ending == "truncated" else End.PROVIDER)
    await feed.aclose()


@pytest.mark.timing
async def test_a_cancelled_aclose_still_prices_the_reader_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Security L3 (F066 build review): the bounded wait runs under try/finally, so a cancel of aclose
    itself (a second stop, F185's scope cancel) still records the cost at once; the reader adds none later."""
    started = asyncio.Event()
    monkeypatch.setattr(turn_feed, "stream_turn", hung(hold_s=0.3, then=None, started=started))
    feed, _, priced = make(None, close_s=5.0)
    feed.start()
    await started.wait()
    outer = asyncio.ensure_future(feed.aclose())
    await asyncio.sleep(0.01)
    outer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await outer
    assert len(priced) == 1  # priced when the cancel ended the wait, not when the reader finishes
    await asyncio.sleep(0.5)  # the reader finishes now and prices through the once-flag: a no-op
    assert len(priced) == 1

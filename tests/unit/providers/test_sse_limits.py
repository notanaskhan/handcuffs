"""F081: SSE parser limits, errors, state, fuzz and import guardrail (docs/sprints/F081.md, rev 2.1)."""

import ast
import random
import sys
import time
from pathlib import Path

import pytest

from hc.providers import sse
from hc.providers.base import ProviderError
from hc.providers.sse import (
    BAD_UTF8,
    CLOSED,
    ERRORS,
    EVENT_TOO_LARGE,
    LINE_TOO_LONG,
    MAX_BUFFER_BYTES,
    MAX_LINE_BYTES,
    SSEEvent,
    SSEParser,
)

KIB = 1 << 10
MIB = 1 << 20
SECRET = b"sk-fake-not-a-key-0123456789abcdef"


def check_error(err: pytest.ExceptionInfo[ProviderError], message: str) -> None:
    assert str(err.value) == message
    assert message in ERRORS
    assert err.value.__cause__ is None
    assert err.value.__suppress_context__
    assert err.value.__context__ is None
    assert "sk-" not in str(err.value)


def test_error_messages_are_module_constants() -> None:
    assert {LINE_TOO_LONG, EVENT_TOO_LARGE, BAD_UTF8, CLOSED} == ERRORS
    assert all(isinstance(m, str) and m for m in ERRORS)
    assert (MAX_LINE_BYTES, MAX_BUFFER_BYTES) == (MIB, 4 * MIB)


def test_line_over_limit_raises_as_bytes_arrive() -> None:
    parser = SSEParser()
    chunk = b"data: " + SECRET + b"x" * (64 * KIB - 6 - len(SECRET))
    fed = 0
    with pytest.raises(ProviderError) as err:
        for _ in range(32):  # 2 MiB with no newline
            parser.feed(chunk)
            fed += len(chunk)
            chunk = b"x" * (64 * KIB)
    check_error(err, LINE_TOO_LONG)
    assert MIB - 64 * KIB <= fed <= MIB  # raised on the chunk that crossed 1 MiB


def test_line_of_exactly_the_limit_is_accepted() -> None:
    line = b"data: " + b"y" * (MIB - 6)
    assert SSEParser().feed(line + b"\n\n") == [SSEEvent(None, "y" * (MIB - 6))]


def test_whole_over_long_line_in_one_chunk_raises() -> None:
    with pytest.raises(ProviderError) as err:
        SSEParser().feed(b"data: " + b"z" * MIB + b"\n\n")
    check_error(err, LINE_TOO_LONG)


def test_undispatched_buffer_over_cap_raises() -> None:
    parser = SSEParser()
    line = b"data: " + b"q" * (MIB - 100) + b"\n"
    with pytest.raises(ProviderError) as err:
        for _ in range(8):  # many sub-1 MiB lines, never a blank line
            parser.feed(line)
    check_error(err, EVENT_TOO_LARGE)


def test_cap_counts_utf8_bytes() -> None:
    parser = SSEParser()
    line = (
        "data: " + "你" * (MIB // 3 - 10) + "\n"
    ).encode()  # under 1 MiB in bytes, about 1/3 in characters
    for _ in range(3):
        parser.feed(line)
    with pytest.raises(ProviderError) as err:
        parser.feed(line + line)
    check_error(err, EVENT_TOO_LARGE)


def test_dispatch_frees_the_buffer() -> None:
    parser = SSEParser()
    line = b"data: " + b"q" * (MIB - 100) + b"\n"
    for _ in range(12):
        assert len(parser.feed(line + line + b"\n")) == 1
    assert parser.close() == []


def test_comments_and_unknown_fields_do_not_grow_the_buffer() -> None:
    parser = SSEParser()
    for _ in range(10):
        assert parser.feed(b":" + b"c" * (MIB - 2) + b"\nfoo: " + b"f" * (MIB - 10) + b"\n") == []
    assert parser.feed(b"data: ok\n\n") == [SSEEvent(None, "ok")]


@pytest.mark.parametrize(
    "stream",
    [
        b"data: \xff\n\n",
        b"data: \xc3\x28\n\n",
        b"\xed\xa0\x80\n",
        b"data: a\xf0\x9f\n\n",
        b"data: " + SECRET + b"\x80\n",
    ],
)
def test_invalid_utf8_raises(stream: bytes) -> None:
    with pytest.raises(ProviderError) as err:
        SSEParser().feed(stream)
    check_error(err, BAD_UTF8)


def test_invalid_utf8_split_across_chunks_raises() -> None:
    parser = SSEParser()
    parser.feed(b"data: \xe4\xbd")
    with pytest.raises(ProviderError) as err:
        parser.feed(b"x\n\n")
    check_error(err, BAD_UTF8)


@pytest.mark.parametrize("tail", [b"data: \xf0\x9f\x8e", b"\xef\xbb", b"\xe4"])
def test_incomplete_sequence_at_close_raises(tail: bytes) -> None:
    parser = SSEParser()
    assert parser.feed(tail) == []
    with pytest.raises(ProviderError) as err:
        parser.close()
    check_error(err, BAD_UTF8)


def test_failed_parser_stays_failed() -> None:
    parser = SSEParser()
    with pytest.raises(ProviderError):
        parser.feed(b"data: \xff\n\n")
    for call in (lambda: parser.feed(b"data: ok\n\n"), parser.close, lambda: parser.feed(b"")):
        with pytest.raises(ProviderError) as err:
            call()
        check_error(err, BAD_UTF8)


def test_failed_on_limit_stays_failed() -> None:
    parser = SSEParser()
    with pytest.raises(ProviderError):
        parser.feed(b"x" * (MIB + 1))
    with pytest.raises(ProviderError) as err:
        parser.close()
    check_error(err, LINE_TOO_LONG)


def test_feed_after_close_raises() -> None:
    parser = SSEParser()
    assert parser.feed(b"data: a\n\n") == [SSEEvent(None, "a")]
    assert parser.close() == []
    with pytest.raises(ProviderError) as err:
        parser.feed(b"data: b\n\n")
    check_error(err, CLOSED)
    with pytest.raises(ProviderError) as err:
        parser.close()
    check_error(err, CLOSED)


def _byte_at_a_time(size: int) -> tuple[int, float]:
    blob = (b'data: {"t": "hello \xe4\xbd\xa0\xe5\xa5\xbd"}\r\n\r\n' * 40_000)[:size]
    pieces = [blob[i : i + 1] for i in range(len(blob))]
    parser = SSEParser()
    start = time.perf_counter()
    count = sum(len(parser.feed(p)) for p in pieces)
    return count, time.perf_counter() - start


@pytest.mark.timing
def test_one_mib_one_byte_at_a_time_is_linear() -> None:
    """No quadratic rescan: 4x the input takes well under 16x the time. A wall-clock budget alone flakes
    under parallel-build load, so the ratio is the real check and 5 s is only a backstop."""
    small = min(_byte_at_a_time(MIB // 4)[1] for _ in range(3))
    runs = [_byte_at_a_time(MIB) for _ in range(3)]
    count, full = runs[0][0], min(t for _, t in runs)
    assert count > 20_000
    assert full < 8 * max(small, 1e-3)
    assert full < 30.0  # loose backstop only; load averages past 100 seen during parallel builds


TOKENS = [b"data:", b"data: ", b"event: ", b"id: 1", b"retry: 9", b":", b"\r", b"\n", b"\r\n", b"[DONE]",
          b"{\"a\": 1}", b"\xef\xbb\xbf", b"\xff", b"\xc3", b"\xa9", "🎉".encode(), b"x" * 50,
          b" "]  # fmt: skip


def test_seeded_fuzz_yields_only_events_or_provider_error() -> None:
    rng = random.Random(81)
    outcomes = {"events": 0, "errors": 0}
    for _ in range(400):
        stream = b"".join(rng.choice(TOKENS) for _ in range(rng.randrange(1, 80)))
        parser = SSEParser()
        try:
            pos = 0
            while pos < len(stream):
                step = rng.randrange(1, 12)
                for event in parser.feed(stream[pos : pos + step]):
                    assert isinstance(event, SSEEvent) and isinstance(event.data, str)
                    assert event.event is None or isinstance(event.event, str)
                    outcomes["events"] += 1
                pos += step
            assert parser.close() == []
        except ProviderError as err:
            assert str(err) in ERRORS
            outcomes["errors"] += 1
    assert outcomes["events"] > 0 and outcomes["errors"] > 0


def test_fuzz_chunking_matches_whole_stream() -> None:
    rng = random.Random(1081)
    clean = [t for t in TOKENS if t not in (b"\xff", b"\xc3", b"\xa9")]
    for _ in range(200):
        stream = b"".join(rng.choice(clean) for _ in range(rng.randrange(1, 60)))
        whole = SSEParser()
        expected = whole.feed(stream) + whole.close()
        parser = SSEParser()
        got: list[SSEEvent] = []
        pos = 0
        while pos < len(stream):
            step = rng.randrange(1, 9)
            got += parser.feed(stream[pos : pos + step])
            pos += step
        assert got + parser.close() == expected
        assert parser.ended_mid_event == whole.ended_mid_event


def test_module_imports_only_stdlib_and_providers_base() -> None:
    tree = ast.parse(Path(sse.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert name == "hc.providers.base" or name.split(".")[0] in sys.stdlib_module_names, name

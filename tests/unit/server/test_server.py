"""F020: BrainServer over a real AF_UNIX socket (offline: temp-dir sockets only)."""

import asyncio
import json
import logging
import os
import stat
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from hc.server.server import NotConnected, SessionEvent, WrongDirection
from hc.wire.codec import Message, parse
from unit.server.support import (
    ISSUED,
    TOKEN,
    closed,
    heartbeat_line,
    line,
    running,
    stop_line,
    until,
)  # fmt: skip

STOP = parse(stop_line())


@pytest.fixture(autouse=True)
def no_secrets_logged(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """Every server test: nothing at DEBUG on any logger carries the token or a ticket key."""
    caplog.set_level(logging.DEBUG)
    yield
    text = caplog.text
    assert TOKEN not in text and "cd" * 32 not in text
    assert not any(key in text for key in ISSUED)
    assert "never retrieved" not in text and "Unhandled exception" not in text


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_modes_and_hello_ok(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            assert h.server.path is not None
            assert stat.S_IMODE(os.lstat(short_tmp / "run").st_mode) == 0o700
            assert stat.S_IMODE(os.lstat(h.server.path).st_mode) == 0o600
            _, writer, reply = await h.authed()
            assert reply["agent"] == "agt_session" and reply["body"]["ticket_key"] == h.keys_issued[0]
            assert "act" in reply["body"]["types"] and reply["v"] == 1
            writer.write(heartbeat_line(1) + stop_line())
            await writer.drain()
            await until(lambda: len(h.got) == 2)
            assert [m.type for m in h.got] == ["heartbeat", "stop"]
            assert h.events == [SessionEvent("authenticated")]
            writer.close()
            await until(lambda: len(h.events) == 2)
            assert h.events[1] == SessionEvent("disconnected", "eof")
        assert not (short_tmp / "run" / "brain.sock").exists()

    run(main())


@pytest.mark.parametrize(
    ("first", "code"),
    [
        (line(token="cd" * 32), "bad_token"),
        (line(v=2), "version_mismatch"),
        (b'{"v":2}\n', "version_mismatch"),
        (line(type="heartbeat"), "malformed"),
        (b'{"v":1,"v":1}\n', "malformed"),
        (b"\xff garbage\n", "malformed"),
        (b"x" * (70 * 1024) + b"\n", "malformed"),
    ],
)
def test_bad_hello_gets_hello_err_and_close_and_nothing_after_is_processed(
    short_tmp: Path, first: bytes, code: str
) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            reader, writer = await h.connect()
            writer.write(first + stop_line())
            await writer.drain()
            rest = (await closed(reader)).splitlines()
            assert len(rest) == 1 and json.loads(rest[0])["body"]["code"] == code
            assert h.got == [] and h.events == [] and h.keys_issued == []

    run(main())


def test_no_hello_in_time_closes(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run", hello_timeout_s=0.05) as h:
            reader, _ = await h.connect()
            assert await closed(reader) == b""
            await h.authed()  # the slot is free again

    run(main())


def test_second_client_refused_then_slot_reusable(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            first_reader, first_writer = await h.connect()  # still mid-hello
            second_reader, _ = await h.connect()
            assert await closed(second_reader) == b""
            first_writer.write(line(token="cd" * 32))  # failed hello frees the slot
            await first_writer.drain()
            await closed(first_reader)
            _, writer, _ = await h.authed()
            third_reader, _ = await h.connect()
            assert await closed(third_reader) == b""
            writer.close()
            await until(lambda: len(h.events) == 2)
            await h.authed()
            assert len(set(h.keys_issued)) == 2  # a fresh ticket key per session (ADR 0003)

    run(main())


def test_peer_uid_mismatch_closes_before_reading(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run", peer_uid_reader=lambda sock: os.getuid() + 1) as h:
            reader, writer = await h.connect()
            writer.write(line())
            assert await closed(reader) == b""
            assert h.keys_issued == []
        async with running(short_tmp / "run2", peer_uid_reader=lambda sock: None) as h:
            reader, _ = await h.connect()
            assert await closed(reader) == b""

    run(main())


def test_bad_lines_wrong_direction_and_second_hello_are_dropped(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            reader, writer, _ = await h.authed()
            act_like = json.dumps({**json.loads(stop_line()), "type": "observe"}).encode() + b"\n"
            junk = [b"nope\n", line(), act_like, b'{"v":1}\n'] * 3 + [b"x\n"] * 3  # 15 bad
            writer.write(b"".join(junk) + stop_line() + b"".join(junk))
            await writer.drain()
            await until(lambda: len(h.got) == 1)
            writer.write(heartbeat_line())
            await writer.drain()
            await until(lambda: len(h.got) == 2)  # 15 bad, good, 15 bad, good: still up
            writer.write(b"bad\n" * 16)
            await writer.drain()
            await closed(reader)
            await until(lambda: len(h.events) == 2)
            assert h.events[1] == SessionEvent("disconnected", "bad_lines")

    run(main())


def test_partial_line_at_eof_is_discarded(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            _, writer, _ = await h.authed()
            writer.write(stop_line().rstrip(b"\n"))
            writer.close()
            await until(lambda: len(h.events) == 2)
            assert h.got == [] and h.events[1].reason == "eof"

    run(main())


def test_oversize_line_after_hello_closes(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            reader, writer, _ = await h.authed()
            writer.write(b"x" * (4 * 1024 * 1024 + 10))
            await writer.drain()
            await closed(reader, 5)
            await until(lambda: len(h.events) == 2)
            assert h.events[1].reason == "oversize"

    run(main())


def test_send_rules(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            observe = parse(
                json.dumps({**json.loads(stop_line()), "type": "stopped", "body": {"cancelled": 0}})
            )
            with pytest.raises(NotConnected):
                await h.server.send(observe)
            reader, writer, _ = await h.authed()
            await h.server.send(observe)
            assert json.loads(await reader.readline())["type"] == "stopped"
            with pytest.raises(WrongDirection):
                await h.server.send(STOP)
            writer.close()
            await until(lambda: len(h.events) == 2)
            with pytest.raises(NotConnected):
                await h.server.send(observe)

    run(main())


@pytest.mark.parametrize("provider_result", [RuntimeError(TOKEN), "not-hex", "AB" * 32, None])
def test_ticket_key_provider_failure_gives_internal(short_tmp: Path, provider_result: object) -> None:
    def provider() -> str:
        if isinstance(provider_result, Exception):
            raise provider_result
        return provider_result  # type: ignore[return-value]

    async def main() -> None:
        async with running(short_tmp / "run", provider=provider) as h:
            reader, writer = await h.connect()
            writer.write(line())
            rest = (await closed(reader)).splitlines()
            assert json.loads(rest[0])["body"]["code"] == "internal" and h.events == []

    run(main())


def test_slow_and_raising_handlers_do_not_block_stop(
    short_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[str] = []

    async def handler(message: Message) -> None:
        if message.type == "heartbeat" and message.body.seq == 1:
            await asyncio.sleep(10)
        if message.type == "heartbeat" and message.body.seq == 2:
            raise RuntimeError(f"leak {TOKEN}")
        seen.append(message.type)

    async def main() -> None:
        async with running(short_tmp / "run", handler=handler, handler_timeout_s=0.05) as h:
            _, writer, _ = await h.authed()
            writer.write(heartbeat_line(1) + heartbeat_line(2) + stop_line())
            await writer.drain()
            await until(lambda: seen == ["stop"])

    caplog.set_level(logging.DEBUG)
    run(main())
    assert TOKEN not in caplog.text and "timeout for heartbeat" in caplog.text


@pytest.mark.parametrize("authed", [True, False])
def test_close_with_a_client_connected_or_mid_hello(short_tmp: Path, authed: bool) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            if authed:
                reader, _, _ = await h.authed()
            else:
                reader, _ = await h.connect()
            async with asyncio.timeout(1.5):
                await h.server.close()
            assert await closed(reader) == b""
            if authed:
                assert h.events[-1] == SessionEvent("disconnected", "server_close")

    run(main())


def test_close_leaves_a_replaced_socket_alone(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            assert h.server.path is not None
            os.unlink(h.server.path)
            h.server.path.write_text("newer")
        assert (short_tmp / "run" / "brain.sock").read_text() == "newer"

    run(main())


def test_no_secrets_in_any_log(short_tmp: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    async def main() -> None:
        async with running(short_tmp / "run") as h:
            for first in (line(token="cd" * 32), line(v=2), b"garbage " + TOKEN.encode() + b"\n"):
                reader, writer = await h.connect()
                writer.write(first)
                await closed(reader)
            reader, writer, reply = await h.authed()
            writer.write(b'{"leak":"' + TOKEN.encode() + b'"}\n')
            writer.close()
            await until(lambda: len(h.events) == 2)
            return reply["body"]["ticket_key"]

    key = run(main())
    text = caplog.text
    assert TOKEN not in text and "cd" * 32 not in text and key not in text
    assert "never retrieved" not in text and "Unhandled exception" not in text


@pytest.mark.timing
def test_close_during_a_running_handler_ends_the_session_first(short_tmp: Path) -> None:
    started = asyncio.Event()
    got: list[str] = []

    async def handler(message: Message) -> None:
        got.append(message.type)
        started.set()
        await asyncio.sleep(0.5)

    async def main() -> None:
        async with running(short_tmp / "run", handler=handler, handler_timeout_s=5) as h:
            _, writer, _ = await h.authed()
            writer.write(stop_line() + heartbeat_line())
            await writer.drain()
            await started.wait()
            t = time.perf_counter()
            await h.server.close()
            assert time.perf_counter() - t < 0.4  # the running handler is cancelled, not waited out
            assert h.events == [SessionEvent("authenticated"), SessionEvent("disconnected", "server_close")]
            await asyncio.sleep(0.6)
            assert got == ["stop"]  # the buffered heartbeat never reaches the handler

    run(main())


@pytest.mark.timing
def test_pre_hello_cap_applies_while_reading(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run", hello_timeout_s=5) as h:
            reader, writer = await h.connect()
            writer.write(b"x" * (70 * 1024))  # no newline
            await writer.drain()
            t = time.perf_counter()
            rest = (await closed(reader)).splitlines()
            assert json.loads(rest[0])["body"]["code"] == "malformed"
            assert time.perf_counter() - t < 1.0

    run(main())


def test_hello_replies_take_ts_from_the_injected_clock(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            _, _, reply = await h.authed()
            assert reply["ts_ns"] == 1_000_000_000  # FakeClock start
        async with running(short_tmp / "run2") as h:
            reader, writer = await h.connect()
            writer.write(line(v=2))
            rest = (await closed(reader)).splitlines()
            assert json.loads(rest[0])["ts_ns"] == 1_000_000_000

    run(main())

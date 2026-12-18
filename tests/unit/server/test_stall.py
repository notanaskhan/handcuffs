"""The flake diagnostic (tests/unit/server/stall.py) itself: a missed deadline fails with the connection
snapshot, and a met one returns quietly."""

import asyncio
import os
from pathlib import Path

import pytest

from unit.server.stall import until_or_snapshot
from unit.server.support import running, stop_line


def test_a_missed_deadline_fails_with_the_connection_snapshot(short_tmp: Path) -> None:
    async def main() -> str:
        async with running(short_tmp / "run") as h:
            _, writer, _ = await h.authed()
            writer.write(b'{"partial":')  # no newline: the server is left waiting in its reader
            await writer.drain()
            with pytest.raises(AssertionError) as caught:
                await until_or_snapshot(h, writer, lambda: False, timeout=0.05)
            assert not asyncio.current_task().cancelling()  # type: ignore[union-attr]
            return str(caught.value)

    text = asyncio.run(main())
    assert text.startswith("deadline passed\n")
    parts = (
        "got=0",
        "events=[SessionEvent(kind='authenticated'",
        "server task: done=False stack:",
        "_read_line",
        "readuntil",
        "server fd: fd=",
        "dev=",
        "server reader: buffer=11 newline_at=-1 paused=False",
        "server transport: is_reading=True",
        "client fd: fd=",
        "client transport: write_buffer=0",
        "threads=[",
    )
    for part in parts:
        assert part in text, part
    assert "partial" not in text  # buffered bytes are counted, never shown


def test_a_met_deadline_returns(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            _, writer, _ = await h.authed()
            writer.write(stop_line())
            await writer.drain()
            await until_or_snapshot(h, writer, lambda: len(h.got) == 1, timeout=2.0)

    asyncio.run(main())


def test_a_closed_fd_shows_as_an_fstat_failure() -> None:
    from unit.server.stall import _fstat

    class Sock:
        def fileno(self) -> int:
            return fd

    class Transport:
        def get_extra_info(self, name: str) -> object:
            return Sock()

    read, write = os.pipe()
    os.close(write)
    os.close(read)
    fd = read
    assert _fstat(Transport()).startswith(f"fd={fd} fstat failed: OSError errno=9")

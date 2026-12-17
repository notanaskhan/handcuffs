"""Batch A bug: two brains started at the same moment. The run directory is locked (flock on the directory
itself) for the server's whole life, so the stale check and the bind can't interleave with another brain's;
the loser gets RunDirError (exit 7 in the CLI) and never unlinks the winner's socket."""

import asyncio
import fcntl
import os
import socket
import threading
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any

import pytest

from hc.server import paths, server
from hc.server.paths import RunDirError, lock_run_dir, unlock_run_dir
from unit.server.support import Harness, closed


class OtherLoop:
    """A second brain's event loop on its own thread, so it can start while ours is mid-`start()`."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()

    def run(self, coro: Coroutine[Any, Any, Any]) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(10)

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)
        self.loop.close()


@pytest.fixture
def other() -> Iterator[OtherLoop]:
    loop = OtherLoop()
    yield loop
    loop.stop()


def inode(path: Path) -> tuple[int, int]:
    info = os.lstat(path)
    return info.st_dev, info.st_ino


def test_one_lock_per_run_dir_and_it_is_freed_on_unlock(short_tmp: Path) -> None:
    run_dir = short_tmp / "run"
    first = lock_run_dir(run_dir)
    try:
        with pytest.raises(RunDirError, match="already running"):
            lock_run_dir(run_dir)
    finally:
        unlock_run_dir(first)
    unlock_run_dir(lock_run_dir(run_dir))


def test_a_dir_swapped_before_the_lock_is_never_the_one_locked(
    short_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The winner removes the run dir on close; a brain that opened the old dir just before must not lock
    the dead inode while a third locks the new one."""
    run_dir = short_tmp / "run"
    real = fcntl.flock
    swaps: list[int] = []

    def flock(fd: int, op: int) -> None:
        if not swaps:
            swaps.append(fd)
            os.rmdir(run_dir)
            os.mkdir(run_dir, 0o700)
        real(fd, op)

    monkeypatch.setattr(paths.fcntl, "flock", flock)
    fd = lock_run_dir(run_dir)
    try:
        assert len(swaps) == 1
        assert (os.fstat(fd).st_dev, os.fstat(fd).st_ino) == inode(run_dir)
    finally:
        unlock_run_dir(fd)


def seam(monkeypatch: pytest.MonkeyPatch, between: Callable[[Path], None]) -> list[Path]:
    """Runs `between` once, right after our stale check and before our bind (the batch A window)."""
    real, calls = server.clear_stale, []

    def check(path: Path) -> None:
        real(path)
        if not calls:
            calls.append(path)
            between(path)

    monkeypatch.setattr(server, "clear_stale", check)
    return calls


def test_a_brain_starting_inside_the_check_bind_window_loses(
    short_tmp: Path, other: OtherLoop, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = short_tmp / "run"
    second = Harness(run_dir)
    lost: list[BaseException] = []

    def start_second(_: Path) -> None:
        try:
            other.run(second.server.start())
        except RunDirError as err:
            lost.append(err)

    calls = seam(monkeypatch, start_second)

    async def main() -> None:
        first = Harness(run_dir, hello_timeout_s=0.1)
        await first.server.start()
        try:
            assert calls and len(lost) == 1 and "already running" in str(lost[0])
            assert second.server.path is None
            assert first.server.path is not None and first.server.path.exists()
            reader, _ = await first.connect()  # the winner still answers on its own socket
            assert await closed(reader) == b""  # (no hello: the server drops it after the timeout)
        finally:
            await first.server.close()
        assert not run_dir.exists()

    asyncio.run(main())


def test_start_never_unlinks_a_socket_bound_inside_the_window(
    short_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A brain that doesn't take the lock (an older build) binds between our check and our bind: we refuse
    with RunDirError and leave its socket exactly as it was."""
    run_dir = short_tmp / "run"
    intruder = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    def bind_intruder(path: Path) -> None:
        intruder.bind(os.fspath(path))
        intruder.listen(1)

    seam(monkeypatch, bind_intruder)

    async def main() -> None:
        h = Harness(run_dir)
        with pytest.raises(RunDirError, match="already running"):
            await h.server.start()
        await h.server.close()

    try:
        asyncio.run(main())
        assert (run_dir / "brain.sock").exists()
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe.connect(os.fspath(run_dir / "brain.sock"))  # still the intruder's live socket
        probe.close()
        unlock_run_dir(lock_run_dir(run_dir))  # the failed start released the lock
    finally:
        intruder.close()


def test_close_removes_the_empty_run_dir_and_frees_it_for_the_next_brain(short_tmp: Path) -> None:
    run_dir = short_tmp / "run"

    async def main() -> None:
        for _ in range(2):
            h = Harness(run_dir)
            await h.server.start()
            await h.server.close()
            assert not run_dir.exists()

    asyncio.run(main())


def test_close_keeps_a_run_dir_that_is_not_empty(short_tmp: Path) -> None:
    run_dir = short_tmp / "run"

    async def main() -> None:
        h = Harness(run_dir)
        await h.server.start()
        (run_dir / "held-input-1.json").write_text("{}")
        await h.server.close()

    asyncio.run(main())
    assert (run_dir / "held-input-1.json").exists()
    assert not (run_dir / "brain.sock").exists()

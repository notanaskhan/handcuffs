"""Test support only: a snapshot of one server connection, for the failure message when a server test times
out (the deeply-nested stop-line flake, docs/progress.md 2026-12-18 fix-server-long-line). It reads private
asyncio and BrainServer state on purpose; it never changes anything and production code never imports it.

It tells "the bytes never arrived" (client still buffering, a closed or foreign fd, a paused reader) from "the
server is waiting somewhere else" (the task's stack)."""

import asyncio
import os
import threading
from typing import Any

from unit.server.support import Harness


def _fstat(transport: Any) -> str:
    sock = transport.get_extra_info("socket") if transport is not None else None
    if sock is None:
        return "no socket"
    fd = sock.fileno()
    try:
        st = os.fstat(fd)
    except OSError as err:
        return f"fd={fd} fstat failed: {type(err).__name__} errno={err.errno}"
    return f"fd={fd} dev={st.st_dev} ino={st.st_ino} mode={oct(st.st_mode)}"


def _server_side(h: Harness) -> list[str]:
    conn = h.server._conn
    if conn is None:
        return ["server: no connection"]
    transport: Any = conn.transport
    reader = transport.get_protocol()._stream_reader
    lines = [f"server fd: {_fstat(transport)}"]
    if reader is None:
        return [*lines, "server reader: gone"]
    lines.append(f"server reader: buffer={len(reader._buffer)} newline_at={reader._buffer.find(b'\n')} "
                 f"paused={reader._paused} eof={reader._eof} waiting={reader._waiter is not None} "
                 f"limit={reader._limit}")  # fmt: skip
    lines.append(f"server transport: is_reading={transport.is_reading()} closing={transport.is_closing()}")
    return lines


def _task_stack(h: Harness) -> list[str]:
    task = h.server._task
    if task is None:
        return ["server task: none"]
    # Task.get_stack shows only the outermost frame of a suspended task; follow the await chain instead.
    shown, step = [], task.get_coro()
    while step is not None and len(shown) < 30:
        frame = getattr(step, "cr_frame", None) or getattr(step, "gi_frame", None)
        if frame is None:
            shown.append(f"  awaiting {type(step).__name__}")
            break
        code = frame.f_code
        shown.append(f"  {code.co_filename.rsplit('/', 1)[-1]}:{frame.f_lineno} {code.co_name}")
        step = getattr(step, "cr_await", None) or getattr(step, "gi_yieldfrom", None)
    return [f"server task: done={task.done()} stack:", *shown]


def snapshot(h: Harness, client: asyncio.StreamWriter) -> str:
    """Connection state at the moment a deadline passed (message bodies are never included)."""
    client_transport: Any = client.transport
    lines = [
        f"got={len(h.got)} ({[m.type for m in h.got]})",
        f"events={h.events}",
        *_task_stack(h),
        *_server_side(h),
        f"client fd: {_fstat(client_transport)}",
        f"client transport: write_buffer={client_transport.get_write_buffer_size()} "
        f"closing={client_transport.is_closing()}",
        f"threads={sorted(t.name for t in threading.enumerate())}",
    ]
    return "\n".join(lines)


async def until_or_snapshot(h: Harness, client: asyncio.StreamWriter, predicate: Any, timeout: float) -> None:
    """`until`, but a timeout fails with `snapshot` as the assertion message (pytest failure output only)."""
    async with asyncio.timeout(timeout) as scope:
        try:
            while not predicate():
                await asyncio.sleep(0.005)
        except asyncio.CancelledError:
            if scope.expired():  # the snapshot is synchronous: nothing in it can be cancelled again
                raise AssertionError("deadline passed\n" + snapshot(h, client)) from None
            raise

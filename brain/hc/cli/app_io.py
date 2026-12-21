"""The brain's end of the app channel (F101, ADR 0032): an inherited AF_UNIX stream fd, read and written with
plain `os.read`/`os.write` (no socket is opened here; the fd came from the menu-bar app).

Reading: one daemon thread owns every read. It frames lines (at most `channel.MAX_LINE` bytes each), decodes
them and hands each result to the event loop with `call_soon_threadsafe`. EOF (the app quit or crashed) is
handed over the same way and also starts the lifeline: if the process is still alive `grace_s` later (the loop
hung), the thread hard-exits it with `exit_now(EXIT_LIFELINE)`. That timer runs off the loop, so a hung loop
can't stop it (a thread blocked holding the GIL, or a SIGSTOPped process, can; ADR 0032 residual).

Writing: from the loop only, never blocking. The fd is non-blocking; a short or refused write keeps the rest
and waits for `add_writer`. The outbox is latest-wins for snapshots: at most one pending `state` (a newer
snapshot replaces an unsent one) and one `ended`. F180 adds a FIFO for per-task messages, flushed first: at
most PROGRESS_LIMIT pending `progress` lines (more are dropped and counted) and every `result` (one per
task, never dropped). F102 adds `mic` (never dropped) and `heard` (a partial counts against
PROGRESS_LIMIT and may be dropped; a final never is) to the same FIFO. Flush order is FIFO, then `state`,
then `ended`, so a task's result goes out before the `ready` that follows it and before `ended`. An app that
stops reading can never block the brain. A write error (the app is gone) drops everything pending.
"""

import asyncio
import contextlib
import os
import select
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Final

from hc.app import channel, task_messages, voice_messages

EXIT_LIFELINE: Final = 3
LIFELINE_GRACE_S: Final = 2.0
READ_CHUNK: Final = 65536
PROGRESS_LIMIT: Final = 32


class AppIO:
    def __init__(
        self, fd: int, loop: asyncio.AbstractEventLoop, *,
        on_message: Callable[[channel.AppMessage], None], on_error: Callable[[], None],
        on_eof: Callable[[], None], grace_s: float = LIFELINE_GRACE_S,
        exit_now: Callable[[int], None] = os._exit, sleep: Callable[[float], None] = time.sleep,
    ) -> None:  # fmt: skip
        self.fd, self.loop = fd, loop
        self._on_message, self._on_error, self._on_eof = on_message, on_error, on_eof
        self._grace_s, self._exit_now, self._sleep = grace_s, exit_now, sleep
        self._partial = b""
        self._state: bytes | None = None
        self._ended: bytes | None = None
        self._fifo: deque[tuple[bool, bytes]] = deque()  # (is_progress, line)
        self._progress_pending = 0
        self.dropped = 0  # progress lines dropped because the app wasn't reading
        self._writing = False
        self._dead = False
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        os.set_blocking(self.fd, False)
        self.thread = threading.Thread(target=self._read, name="hc-app-channel", daemon=True)
        self.thread.start()

    # --- reading (the reader thread) ---------------------------------------------------------------------

    def _call(self, fn: Callable[..., None], *args: object) -> None:
        with contextlib.suppress(RuntimeError):  # the loop already closed: the process is ending anyway
            self.loop.call_soon_threadsafe(fn, *args)

    def _read(self) -> None:
        buffer = b""
        failed = False
        while True:
            try:
                select.select([self.fd], [], [])
                data = os.read(self.fd, READ_CHUNK)
            except BlockingIOError, InterruptedError:
                continue
            except OSError:
                data = b""
            if not data:
                self._call(self._on_eof)
                self._sleep(self._grace_s)
                self._exit_now(EXIT_LIFELINE)
                return
            if failed:
                continue  # after a bad line nothing more is decoded; only the lifeline still matters
            buffer += data
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                try:
                    message = channel.decode(line)
                except channel.ChannelError:
                    failed = True
                    self._call(self._on_error)
                    break
                self._call(self._on_message, message)
            if not failed and len(buffer) > channel.MAX_LINE:
                failed = True
                self._call(self._on_error)

    # --- writing (the event loop) -------------------------------------------------------------------------

    def send_state(self, state: channel.State) -> None:
        self._state = channel.encode_state(state)
        self._flush()

    def send_progress(self, progress: task_messages.Progress) -> None:
        line = task_messages.encode_progress(progress)  # ValueError: never queued
        if self._dead:
            return
        if self._progress_pending >= PROGRESS_LIMIT:
            self.dropped += 1
            return
        self._fifo.append((True, line))
        self._progress_pending += 1
        self._flush()

    def send_result(self, result: task_messages.Result) -> None:
        line = task_messages.encode_result(result)
        if self._dead:
            return
        self._fifo.append((False, line))
        self._flush()

    def send_mic(self, mic: voice_messages.Mic) -> None:
        self._queue(voice_messages.encode_mic(mic), droppable=False)  # ValueError: never queued

    def send_heard(self, heard: voice_messages.Heard) -> None:
        self._queue(voice_messages.encode_heard(heard), droppable=not heard.final)

    def send_confirm(self, line: bytes) -> None:
        """F153: a `confirm_show` / `confirm_close` line (hc.app.confirm_card); never dropped, FIFO with the
        rest, so a close always goes out before `ended`."""
        self._queue(line, droppable=False)

    def _queue(self, line: bytes, *, droppable: bool) -> None:
        if self._dead:
            return
        if droppable:
            if self._progress_pending >= PROGRESS_LIMIT:
                self.dropped += 1
                return
            self._progress_pending += 1
        self._fifo.append((droppable, line))
        self._flush()

    def send_ended(self, reason: channel.EndReason) -> None:
        self._ended = channel.encode_ended(reason)
        self._flush()

    @property
    def pending(self) -> bool:
        return not self._dead and bool(self._partial or self._fifo or self._state or self._ended)

    def _next(self) -> bytes | None:
        if self._partial:
            data, self._partial = self._partial, b""
            return data
        if self._fifo:
            is_progress, data = self._fifo.popleft()
            self._progress_pending -= is_progress
            return data
        if self._state is not None:
            data, self._state = self._state, None
            return data
        if self._ended is not None:
            data, self._ended = self._ended, None
            return data
        return None

    def _flush(self) -> None:
        if self._dead:
            return
        while (data := self._next()) is not None:
            try:
                written = os.write(self.fd, data)
            except BlockingIOError:
                written = 0
            except OSError:  # the app is gone: nothing pending matters any more
                self._dead = True
                self._partial = b""
                self._fifo.clear()
                self._progress_pending = 0
                self._state = self._ended = None
                self._stop_writer()
                return
            if written < len(data):
                self._partial = data[written:]
                if not self._writing:
                    self._writing = True
                    self.loop.add_writer(self.fd, self._flush)
                return
        self._stop_writer()

    def _stop_writer(self) -> None:
        if self._writing:
            self._writing = False
            self.loop.remove_writer(self.fd)

    async def drain(self, timeout_s: float) -> None:
        """Wait (bounded) for what is pending to go out; used once, before the process exits."""
        deadline = self.loop.time() + timeout_s
        while self.pending and self.loop.time() < deadline:
            await asyncio.sleep(0.01)
        self._stop_writer()

"""The brain's cloud speech session for an app tree (ADR 0088): client audio in, turn events out.

The client streams an utterance's audio (protocol v1.23 `audio_begin` / `audio_frame` / `audio_end`) only
when the brain's `listen{start}` said `stream: true`, which `wanted()` decides: a streaming `[stt]` route in
`cloud` mode, not Private mode (`hc.audio.stt.check_stream`, checked again before every socket opens).

- One provider stream at a time, opened on the first `audio_begin` and kept across utterances (hands-free
  starts one per command) until `idle_s` (12 s) after the last audio, then closed. The next begin reopens.
- Frames go through a bounded queue (`max_frames`, about 4 s); when it is full the oldest audio is dropped,
  never the caller blocked. `audio_end` asks the provider to end the turn now (`end_turn`).
- Events are for the current utterance (the one whose audio flowed last): `partial`, `eager` (a stable
  partial: an early-start hint), `final`, and `failed` once on any provider error. On failure the stream is
  closed and the rest of that utterance's audio is dropped; the caller falls back to the client's on-device
  transcript, which keeps running in parallel. The next utterance tries again.
- Security pass (2026-12-25) H2: events go to the utterance the stream was serving. A new utterance whose
  predecessor has no final yet gets a fresh stream (the old one is detached first, so its late EndOfTurn
  can't become the new utterance's final); a kept stream drops events from turns at or before the last final.
- Security pass H1: `abort(utt)` (the client cancelled or stopped: no commit) drops that utterance's queued
  audio and closes the stream; nothing more of it reaches the provider and no final is reported.
- Nothing here logs or stores audio or text; spans carry outcomes and times only.
"""

import asyncio
import contextlib
from collections import deque
from collections.abc import Callable, Sequence
from typing import Protocol

from hc.audio.stt import SttRefused, check_stream
from hc.core.clock import Clock
from hc.providers.routing_config import JobRoute
from hc.providers.stt_stream import SpeechStream, StreamEvent, StreamingStt

__all__ = ["IDLE_S", "MAX_FRAMES", "CloudSink", "CloudSpeech"]

IDLE_S = 12.0
MAX_FRAMES = 50  # 80 ms frames: 4 s of audio
_END = object()


class CloudSink(Protocol):
    def partial(self, utt: str, text: str) -> None: ...
    def eager(self, utt: str, text: str) -> None: ...
    def final(self, utt: str, text: str) -> None: ...
    def failed(self, utt: str) -> None: ...


class CloudSpeech:
    def __init__(self, provider: StreamingStt | None, route: JobRoute | None, *, private_app: str | None,
                 sink: CloudSink, clock: Clock, span: Callable[[str, float, str], None] | None = None,
                 idle_s: float = IDLE_S, max_frames: int = MAX_FRAMES) -> None:  # fmt: skip
        self._provider, self._route, self._private = provider, route, private_app
        self._sink, self._clock, self._span = sink, clock, span
        self._idle_s = idle_s
        self._queue: deque[object] = deque(maxlen=max_frames)
        self._wake = asyncio.Event()
        self._utt: str | None = None
        self._keyterms: list[str] = []
        self._failed: set[str] = set()
        self._stream: SpeechStream | None = None
        self._worker: asyncio.Task[None] | None = None
        self._reader: asyncio.Task[None] | None = None
        self._failing: set[asyncio.Future[None]] = set()
        self._last_turn = -1  # the turn index of the last final on the current stream
        self._min_turn = 0  # events from earlier turns belong to an earlier utterance: dropped
        self._closed = False
        self.dropped = 0  # frames dropped because the queue was full (a count only)
        self.terminal: set[str] = set()  # utterances that already had their final or failure

    def wanted(self) -> bool:
        """Whether the client should stream this utterance's audio."""
        if self._closed or self._provider is None or self._route is None:
            return False
        try:
            check_stream(self._route, self._provider, private_app=self._private)
        except SttRefused:
            return False
        return True

    # --- from the client ------------------------------------------------------------------------------------

    def begin(self, utt: str, keyterms: Sequence[str]) -> None:
        if not self.wanted():
            return
        if self._utt != utt:
            self._queue.clear()
            previous = self._utt
            if self._stream is not None and previous is not None and previous not in self.terminal:
                self._detach()  # H2: the previous utterance never got its final: a fresh stream
            self._min_turn = self._last_turn + 1
        self._utt = utt
        self._keyterms = list(keyterms)
        self._ensure_worker()
        self._wake.set()

    def abort(self, utt: str) -> None:
        """H1: the utterance ended without a commit (cancel, stop, failure): drop its audio and stream."""
        if utt != self._utt or utt in self._failed:
            return
        self._failed.add(utt)
        self._mark(utt)
        self._queue.clear()
        self._detach()

    def frame(self, utt: str, pcm16: bytes) -> None:
        # re-check H2: nothing more of an utterance goes out after its final (its tail would open a new turn
        # that a kept stream could hand to the next utterance)
        if utt != self._utt or utt in self._failed or utt in self.terminal or self._worker is None:
            return
        self._ensure_worker()  # the idle close may have just ended the worker
        if len(self._queue) == self._queue.maxlen:
            self.dropped += 1  # deque(maxlen) drops the oldest
        self._queue.append(pcm16)
        self._wake.set()

    def end(self, utt: str) -> None:
        if utt != self._utt or utt in self._failed or utt in self.terminal or self._worker is None:
            return
        self._queue.append(_END)
        self._wake.set()

    def _ensure_worker(self) -> None:
        if not self._closed and (self._worker is None or self._worker.done()):
            self._worker = asyncio.ensure_future(self._work())

    def _detach(self) -> None:
        """Drop the stream now (its reader's later events are ignored) and close it in the background."""
        stream, self._stream = self._stream, None
        reader, self._reader = self._reader, None
        if reader is not None and reader is not asyncio.current_task():
            reader.cancel()
        self._last_turn, self._min_turn = -1, 0
        if stream is not None:
            task = asyncio.ensure_future(self._close_quietly(stream))
            self._failing.add(task)
            task.add_done_callback(self._failing.discard)

    @staticmethod
    async def _close_quietly(stream: SpeechStream) -> None:
        with contextlib.suppress(Exception):
            await stream.close()

    async def close(self) -> None:
        self._closed = True
        for task in (self._worker, self._reader):
            if task is not None:
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
        await self._shut()

    # --- the stream -----------------------------------------------------------------------------------------

    async def _work(self) -> None:
        while not self._closed:
            if not self._queue:
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), self._idle_s)
                except TimeoutError:
                    await self._shut()  # idle: no audio for idle_s
                    if not self._queue:
                        return
                continue
            item = self._queue.popleft()
            utt = self._utt
            if utt is None or utt in self._failed:
                continue
            if self._stream is None and not await self._open(utt):
                continue
            stream = self._stream
            if stream is None:
                continue
            try:
                await (stream.end_turn() if item is _END else stream.send(item))  # type: ignore[arg-type]
            except asyncio.CancelledError:
                raise
            except Exception:  # StreamFailed: fixed message, never used
                await self._fail(utt)

    async def _open(self, utt: str) -> bool:
        began = self._clock.monotonic_ns()
        stream: SpeechStream | None = None
        try:
            if self._provider is None or self._route is None:
                raise SttRefused("on_device", "")
            check_stream(self._route, self._provider, private_app=self._private)
            stream = await self._provider.start(keyterms=self._keyterms)
        except asyncio.CancelledError:
            raise
        except Exception:  # SttRefused or StreamFailed: the on-device transcript stands
            stream = None
        self._record("stt_stream_open", began, "ok" if stream is not None else "error")
        if stream is None:
            await self._fail(utt)
            return False
        if self._utt != utt or utt in self._failed:  # aborted or replaced while connecting
            await self._close_quietly(stream)
            return False
        self._stream = stream
        self._last_turn, self._min_turn = -1, 0
        self._reader = asyncio.ensure_future(self._read(stream))
        return True

    async def _read(self, stream: SpeechStream) -> None:
        async for event in stream.events():
            if stream is not self._stream:
                return
            self._deliver(event)
            if event.kind == "error":
                return

    def _deliver(self, event: StreamEvent) -> None:
        utt = self._utt
        if utt is None or utt in self._failed:
            return
        # re-check MEDIUM: an error is never filtered by turn (it ends the stream; fall back at once)
        if event.kind != "error" and event.turn < self._min_turn:
            return
        with contextlib.suppress(Exception):  # a sink problem never breaks the stream
            if event.kind == "error":
                task = asyncio.ensure_future(self._fail(utt))
                self._failing.add(task)
                task.add_done_callback(self._failing.discard)
            elif event.kind == "final":
                self._last_turn = max(self._last_turn, event.turn)
                if event.text and utt not in self.terminal:
                    self._mark(utt)
                    self._sink.final(utt, event.text)
            elif event.kind == "eager":
                self._sink.eager(utt, event.text)
            elif event.kind in ("partial", "resumed") and event.text:
                self._sink.partial(utt, event.text)

    async def _fail(self, utt: str) -> None:
        if utt in self._failed:
            return
        self._failed.add(utt)
        if len(self._failed) > 64:
            self._failed = {utt}
        self._queue.clear()
        await self._shut()
        if utt not in self.terminal:
            self._mark(utt)
            with contextlib.suppress(Exception):
                self._sink.failed(utt)

    def _mark(self, utt: str) -> None:
        if len(self.terminal) >= 256:
            self.terminal.clear()
        self.terminal.add(utt)

    async def _shut(self) -> None:
        stream, self._stream = self._stream, None
        reader, self._reader = self._reader, None
        if reader is not None and reader is not asyncio.current_task():
            reader.cancel()
        if stream is not None:
            with contextlib.suppress(Exception):
                await stream.close()

    def _record(self, name: str, began: int, outcome: str) -> None:
        if self._span is not None:
            with contextlib.suppress(Exception):
                self._span(name, max(0, self._clock.monotonic_ns() - began) / 1e6, outcome)

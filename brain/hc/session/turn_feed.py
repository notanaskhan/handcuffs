"""The planner turn's line feed (F066, ADR 0054; docs/sprints/F066.md): a reader task streams the planner's
answer into `TurnStream` and queues each complete line at once, while `run_once._turn`, the one consumer,
gates and dispatches the lines one at a time, in order.

The reader only reads: it gets the provider request, the session's `DispatchLedger` and a cost-record
callable, never the Session; it never prints, logs, acts or keeps provider text (guardrail
tests/guardrails/test_turn_feed_static.py). Its end is a closed `End` value:
- a line is complete when `TurnStream` emits it (its newline arrived, every earlier chunk arrived, the ledger
  took it once). The trailing text after the last newline becomes a line only at a clean end;
- a truncated chunk's text is never fed: truncation is decided before the chunk is split;
- lines of spaces and tabs only (the parser's blanks) are numbered by `TurnStream` but never queued;
- any failure (truncated, provider error, the provider's own stop (`refused`), an inconsistent stream, the
  queue caps, an internal error, the vision refusal) drops every queued line: `next()` returns the failure
  first. Only `ok` lets the queue drain;
- the reader never waits for the consumer; the caps (MAX_QUEUED_LINES, MAX_QUEUED_CHARS) fail closed.
`aclose()` does its synchronous steps first (closed, reader cancelled, ledger turn closed), then waits for the
reader with `asyncio.wait` bounded by `close_s` (never `wait_for`, which would wait the cancel out). A
reader still running is abandoned: priced at once, and its own later pricing is a no-op (one record per
call); a done-callback retrieves whatever it ends with, so nothing is ever logged from it.
"""

import asyncio
import contextlib
from collections import deque
from collections.abc import Callable
from enum import StrEnum
from typing import Any, Final

from hc.core.clock import Clock
from hc.core.ids import TurnId
from hc.core.spans import SpanRecorder
from hc.lang.dedupe import DispatchLedger, NumberedLine, TurnAborted, TurnStream
from hc.providers import anthropic_events, gemini_events
from hc.providers.base import ProviderError, ProviderRequest
from hc.providers.run import CLOSE_TIMEOUT_S, stream_turn
from hc.providers.vision import VisionRefused
from hc.session.run_cost import Tally
from hc.telemetry.timing import PromptCounts

MAX_QUEUED_LINES: Final = 256
MAX_QUEUED_CHARS: Final = 262_144
FEED_CLOSE_S: Final = 2 * CLOSE_TIMEOUT_S + 0.05
_BLANK = " \t"  # the parser's whitespace (hc.lang.parser): a line of only these parses to nothing
_STOPPED = frozenset({anthropic_events.STOPPED, gemini_events.STOPPED})


class End(StrEnum):
    OK = "ok"
    TRUNCATED = "truncated"
    PROVIDER = "provider"
    REFUSED = "refused"  # the provider stopped the response itself (a refusal or a safety stop)
    STREAM = "stream"
    VISION = "vision"
    INTERNAL = "internal"
    CLOSED = "closed"  # after aclose(): the consumer's own end, never printed


class TurnFeed:
    def __init__(
        self, provider: Any, request: ProviderRequest, *, ledger: DispatchLedger, clock: Clock,
        timing: SpanRecorder, record: Callable[[Tally], None], counts: PromptCounts | None = None,
        first_chunk_timeout_s: float, idle_timeout_s: float, close_s: float = FEED_CLOSE_S,
    ) -> None:  # fmt: skip
        self._provider, self._request, self._ledger = provider, request, ledger
        self._clock, self._timing, self._record, self._counts = clock, timing, record, counts
        self._first_s, self._idle_s, self._close_s = first_chunk_timeout_s, idle_timeout_s, close_s
        self.turn: TurnId = request.turn
        self._stream = TurnStream(request.turn, ledger)
        self._tally = Tally()
        self._lines: deque[NumberedLine] = deque()
        self._chars = 0
        self._wake = asyncio.Event()
        self._reader: asyncio.Task[None] | None = None
        self._refusal: VisionRefused | None = None
        self._priced = False
        self.end: End | None = None
        self.closed = False
        self.complete = 0  # complete lines the stream produced, blanks included
        self.requested_ns: int | None = None
        self.ended_ns: int | None = None

    def start(self) -> None:
        self.requested_ns = self._clock.monotonic_ns()
        self._reader = asyncio.ensure_future(self._read())
        self._reader.add_done_callback(_retrieve)

    def model_ms(self) -> float:
        """Request -> stream end (never the time spent on acts after it); 0 when the stream never ended."""
        if self.requested_ns is None or self.ended_ns is None:
            return 0.0
        return max(0, self.ended_ns - self.requested_ns) / 1e6

    def pending(self) -> int:
        """Complete lines queued and not yet taken (F192 D9: the count a launch drops); never their text."""
        return len(self._lines)

    async def next(self) -> NumberedLine | End:
        """The next line in order, or how the feed ended. A failure comes before any queued line."""
        while True:
            if self.closed:
                return End.CLOSED
            end = self.end
            if end is End.VISION and self._refusal is not None:
                raise self._refusal
            if end is not None and end is not End.OK:
                return end
            if self._lines:
                line = self._lines.popleft()
                self._chars -= len(line.text)
                return line
            if end is End.OK:
                return end
            self._wake.clear()
            await self._wake.wait()

    async def aclose(self) -> None:
        if self.closed:
            return
        self.closed = True  # synchronous steps first: a cancel during the wait below can't skip them
        self._finish(End.CLOSED)  # a no-op once the feed ended: the end it had stays readable
        self._lines.clear()
        reader = self._reader
        if reader is not None:
            reader.cancel()
        self._ledger.close(self.turn)
        if reader is None or reader.done():
            return
        try:
            await asyncio.wait({reader}, timeout=self._close_s)
        finally:  # also when this wait is itself cancelled (security L3)
            if not reader.done():
                self._price()  # abandoned: priced now with what it saw; its own later pricing is a no-op

    async def _read(self) -> None:
        try:
            async with contextlib.aclosing(stream_turn(self._provider, self._request, timing=self._timing,
                                                       clock=self._clock, first_chunk_timeout_s=self._first_s,
                                                       idle_timeout_s=self._idle_s,
                                                       prompt_counts=self._counts)) as chunks:  # fmt: skip
                async for chunk in chunks:
                    self._tally.see(chunk)
                    if chunk.truncated:  # decided before the chunk is split: its text is never fed
                        self._finish(End.TRUNCATED)
                        return
                    self._queue(self._stream.feed(chunk.seq, chunk.text))
                    if self.end is not None:
                        return
            self._queue(self._stream.finish())
            self._finish(End.OK)
        except VisionRefused as refusal:
            self._tally.not_sent = True
            self._refusal = refusal
            self._finish(End.VISION)
        except ProviderError as error:
            self._tally.provider_error = True
            self._finish(End.REFUSED if _stopped(error) else End.PROVIDER)
        except TurnAborted:
            self._finish(End.STREAM)
        except Exception:
            self._finish(End.INTERNAL)
        finally:
            if self.ended_ns is None:
                self.ended_ns = self._clock.monotonic_ns()
            self._price()

    def _queue(self, lines: list[NumberedLine]) -> None:
        for line in lines:
            self.complete += 1
            if not line.text.strip(_BLANK):
                continue
            self._lines.append(line)
            self._chars += len(line.text)
            if len(self._lines) > MAX_QUEUED_LINES or self._chars > MAX_QUEUED_CHARS:
                self._finish(End.STREAM)
                return
            self._wake.set()

    def _finish(self, end: End) -> None:
        """Record the feed's end once. A failure closes the turn in the ledger; `next()` returns it before any
        queued line (the one place that ordering lives); `aclose` closes the turn and drops the queue."""
        if self.end is not None:
            self._wake.set()
            return
        self.end = end
        if end is not End.OK and end is not End.CLOSED:
            self._ledger.close(self.turn)
        if self.ended_ns is None and end is not End.CLOSED:
            self.ended_ns = self._clock.monotonic_ns()
        self._wake.set()

    def _price(self) -> None:
        if self._priced:
            return
        self._priced = True
        with contextlib.suppress(Exception):
            self._record(self._tally)


def _stopped(error: ProviderError) -> bool:
    """The provider's own stop, told by our adapters' fixed STOPPED text (a closed name in parentheses may
    follow); the message is compared, never kept."""
    try:
        message = str(error)
    except Exception:
        return False
    named = any(message.startswith(f"{stop} (") and message.endswith(")") for stop in _STOPPED)
    return message in _STOPPED or named


def _retrieve(task: asyncio.Task[None]) -> None:
    """The reader's outcome is consumed here, never logged (it can't carry anything the feed would print)."""
    if not task.cancelled():
        with contextlib.suppress(BaseException):
            task.exception()

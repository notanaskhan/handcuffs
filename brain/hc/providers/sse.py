"""Incremental server-sent events parser shared by the provider adapters (F081, docs/sprints/F081.md).

Pure: no I/O, stdlib plus `hc.providers.base` only. Bytes go in through `feed`, `SSEEvent`s come out.
JSON decoding of `data` is the adapter's job.

Follows WHATWG HTML "Server-sent events", sections "Parsing an event stream" and "Interpreting an event
stream": https://html.spec.whatwg.org/multipage/server-sent-events.html#parsing-an-event-stream
- lines end in CRLF, LF or CR (a CR at a chunk end followed by LF in the next chunk is one line end);
- `name: value` with one leading space after the colon stripped; a line with no colon is a field with an
  empty value; field names are case-sensitive;
- `data` lines join with LF; a blank line dispatches; an event with an empty data buffer is not dispatched
  and resets the event type;
- `:` lines are comments (keep-alives, `: OPENROUTER PROCESSING`); `retry`, `id` and unknown fields are
  ignored (no adapter needs `id`);
- one leading UTF-8 BOM is stripped; a BOM later in the stream is data;
- at end of stream an unterminated event is discarded (`ended_mid_event` tells the adapter it was cut).

Deliberate deviations:
- invalid UTF-8 raises `ProviderError` instead of decoding to U+FFFD: a provider sending broken bytes is
  broken, and replacement characters would reach the planner silently;
- `event` is None when no (or an empty) `event:` field was sent, where WHATWG would say "message";
- an event whose data is exactly `[DONE]` (OpenAI-compatible end marker) is the last one: nothing after it
  is parsed, so trailing garbage can't fail a finished stream. An adapter can name more final events with
  `end_events` (Anthropic: `message_stop`, F085).

Lines are split on raw bytes and each complete line is decoded as strict UTF-8: CR and LF are single
ASCII bytes that never occur inside a multi-byte sequence, so any chunking (even mid-character or mid-BOM)
gives the same text, and only the bytes of the current line are held undecoded.

Limits, checked as bytes arrive so a hostile stream can't grow memory: a line over MAX_LINE_BYTES, or
more than MAX_BUFFER_BYTES in the pending line plus the undispatched data buffer, raises. Every error is a
fixed module constant raised `from None`; input is never echoed.

Provider stream formats the goldens follow (tests/unit/providers/sse/):
- OpenAI chat completions streaming: https://developers.openai.com/api/reference/resources/chat
- Anthropic Messages streaming: https://platform.claude.com/docs/en/build-with-claude/streaming
- Gemini streamGenerateContent (alt=sse): https://aistudio.google.com/api-reference/generate-content
- OpenRouter streaming: https://openrouter.ai/docs/api/reference/streaming
"""

import re
from dataclasses import dataclass
from typing import NoReturn

from hc.providers.base import ProviderError

MAX_LINE_BYTES = 1 << 20
MAX_BUFFER_BYTES = 4 << 20
DONE_DATA = "[DONE]"

LINE_TOO_LONG = "event stream line too long"
EVENT_TOO_LARGE = "event stream event too large"
BAD_UTF8 = "event stream is not valid UTF-8"
CLOSED = "event stream parser already closed"
ERRORS = frozenset({LINE_TOO_LONG, EVENT_TOO_LARGE, BAD_UTF8, CLOSED})

_SEGMENTS = re.compile(rb"[^\r\n]*[\r\n]|[^\r\n]+")  # each piece ends at one line terminator, or is a tail
_CR, _LF = 13, 10


@dataclass(frozen=True, slots=True)
class SSEEvent:
    event: str | None
    data: str

    @property
    def is_done(self) -> bool:
        return self.data == DONE_DATA


class SSEParser:
    """Feed raw bytes in any chunking; get the same events. Once failed or closed, every call raises."""

    def __init__(self, end_events: frozenset[str] = frozenset()) -> None:
        if not isinstance(end_events, frozenset) or not all(isinstance(e, str) for e in end_events):
            raise TypeError("end_events must be a frozenset of event names")
        self._end_events = end_events
        self._pending = bytearray()  # the line being received, raw bytes
        self._first_line = True  # a leading BOM is stripped from the first line only
        self._cr = False  # the last line ended in CR: a following LF belongs to it
        self._data: list[str] = []
        self._data_bytes = 0
        self._event: str | None = None
        self._done = False
        self._trailing = False
        self._closed = False
        self._error: str | None = None

    @property
    def ended_mid_event(self) -> bool:
        """True when bytes of an undispatched event (or a partial line) are pending: the stream was cut."""
        return not self._done and (bool(self._pending) or bool(self._data) or self._event is not None)

    @property
    def trailing(self) -> bool:
        """True when bytes other than line ends were fed after the end marker. They are never parsed: F085
        rule 8 means nothing after the end marker is parsed (F090, ADR 0010). The stream core then reads
        nothing more and closes the connection; on a clean end it may read at most one more network piece
        (within DRAIN_S, up to 0.25 s), which is discarded and, if it holds a byte, closes the connection."""
        return self._trailing

    def feed(self, chunk: bytes) -> list[SSEEvent]:
        self._check_usable()
        out: list[SSEEvent] = []
        if self._done or not chunk:
            self._trailing = self._trailing or (self._done and bool(chunk.strip(b"\r\n")))
            return out
        if _LF not in chunk and _CR not in chunk:  # fast path: the middle of a line
            self._cr = False
            self._grow(chunk)
            return out
        for match in _SEGMENTS.finditer(chunk):
            self._segment(match.group(), out)
            if self._done:
                self._trailing = bool(chunk[match.end() :].strip(b"\r\n"))
                break
        return out

    def close(self) -> list[SSEEvent]:
        """End of stream. Per WHATWG an unterminated event is discarded, so nothing is dispatched here."""
        self._check_usable()
        self._closed = True
        if not self._done and self._pending:
            self._decode()  # an unterminated line is dropped, but broken UTF-8 in it still raises
        return []

    def _check_usable(self) -> None:
        if self._error is not None:
            raise ProviderError(self._error) from None
        if self._closed:
            self._fail(CLOSED)

    def _fail(self, message: str) -> NoReturn:
        self._error = message
        raise ProviderError(message) from None

    def _grow(self, piece: bytes) -> None:
        self._pending += piece
        if len(self._pending) > MAX_LINE_BYTES:
            self._fail(LINE_TOO_LONG)
        if len(self._pending) + self._data_bytes > MAX_BUFFER_BYTES:
            self._fail(EVENT_TOO_LARGE)

    def _segment(self, seg: bytes, out: list[SSEEvent]) -> None:
        last = seg[-1]
        if self._cr:
            self._cr = False
            if seg == b"\n":
                return  # second half of a CRLF split across segments or chunks
        if last != _CR and last != _LF:
            self._grow(seg)
            return
        self._grow(seg[:-1])
        self._cr = last == _CR
        line = self._decode()
        self._pending.clear()
        self._line(line, out)

    def _decode(self) -> str:
        """Strict UTF-8. CR and LF never occur inside a multi-byte sequence, so a line is a whole text."""
        bad = False
        try:
            text = self._pending.decode("utf-8")
        except UnicodeDecodeError:
            bad = True  # raised outside the handler so the error carries no context holding the input
        if bad:
            self._fail(BAD_UTF8)
        if self._first_line:
            self._first_line = False
            text = text.removeprefix("\ufeff")
        return text

    def _line(self, line: str, out: list[SSEEvent]) -> None:
        if not line:
            self._dispatch(out)
            return
        if line[0] == ":":
            return
        name, _, value = line.partition(":")
        if value[:1] == " ":
            value = value[1:]
        if name == "data":
            self._data.append(value)
            self._data_bytes += len(value.encode("utf-8")) + 1
        elif name == "event":
            self._event = value or None

    def _dispatch(self, out: list[SSEEvent]) -> None:
        event, data = self._event, self._data
        self._event, self._data, self._data_bytes = None, [], 0
        if not data:
            return
        dispatched = SSEEvent(event, "\n".join(data))
        out.append(dispatched)
        self._done = dispatched.is_done or (event is not None and event in self._end_events)

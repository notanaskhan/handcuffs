"""Line dedupe: each (turn, line_no) is dispatched at most once, however chunks arrive (spec B-14).

Providers number chunks on arrival (seq 0, 1, 2, ...). A chunk reaches the line splitter only once every
earlier chunk has arrived; identical resends are ignored; lines are numbered by emission index from 1 and
must also pass a session-wide ledger, so a second stream for the same turn can't re-emit anything.
Anything inconsistent (conflicting resend, conflicting line text, missing chunk, runaway line, too much
buffered) aborts the turn and closes it in the ledger: nothing more is emitted, and the caller re-plans.
An abort raised inside a feed() call also drops lines that call had already accepted (at most once beats
at least once).
Single-threaded: call from the event loop only.
"""

import hashlib
from collections import OrderedDict
from dataclasses import dataclass
from typing import NoReturn

from hc.core.ids import TurnId
from hc.core.refs import require
from hc.lang.lines import LineSplitter, LineTooLongError


@dataclass(frozen=True, slots=True)
class NumberedLine:
    turn: TurnId
    line_no: int
    text: str


class TurnAborted(Exception):
    """The stream for a turn can't be trusted any more. Nothing after this point is dispatched."""


class LineConflict(TurnAborted):
    """The same (turn, line_no) arrived again with different text."""


class StreamFinished(TurnAborted):
    """feed() or finish() after finish()."""


def _digest(text: str) -> bytes:
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest()


class DispatchLedger:
    """Which (turn, line_no) were dispatched. Every turn id ever seen is remembered (ids only), so a turn
    that was closed or evicted from the live window of `max_turns` can never be reopened."""

    def __init__(self, max_turns: int = 256) -> None:
        if not isinstance(max_turns, int) or isinstance(max_turns, bool) or max_turns < 1:
            raise ValueError("max_turns must be an int >= 1")
        self._max_turns = max_turns
        self._live: OrderedDict[TurnId, dict[int, bytes]] = OrderedDict()
        self._ever: set[TurnId] = set()

    def accept(self, turn: TurnId, line_no: int, text: str) -> bool:
        """True the first time; False for a repeat with the same text; LineConflict for different text."""
        require(turn, TurnId, "turn")
        lines = self._live.get(turn)
        if lines is None:
            if turn in self._ever:
                return False  # closed or evicted: refused forever
            self._ever.add(turn)
            lines = self._live[turn] = {}
            while len(self._live) > self._max_turns:
                self._live.popitem(last=False)
        digest = _digest(text)
        if line_no in lines:
            if lines[line_no] != digest:
                self.close(turn)
                raise LineConflict(f"line {line_no} of {turn} arrived again with different text")
            return False
        lines[line_no] = digest
        return True

    def close(self, turn: TurnId) -> None:
        self._ever.add(turn)
        self._live.pop(turn, None)


def _check_seq(seq: object) -> None:
    if not isinstance(seq, int) or isinstance(seq, bool):
        raise TypeError("seq must be an int")
    if seq < 0:
        raise ValueError("seq must be >= 0")


class TurnStream:
    def __init__(
        self,
        turn: TurnId,
        ledger: DispatchLedger,
        max_pending_chunks: int = 1024,
        max_pending_chars: int = 1_048_576,
    ) -> None:
        require(turn, TurnId, "turn")
        require(ledger, DispatchLedger, "ledger")
        self.turn = turn
        self._ledger = ledger
        self._splitter = LineSplitter()
        self._next_seq = 0
        self._max_seq_seen = -1
        self._pending: dict[int, str] = {}
        self._pending_chars = 0
        self._seen: dict[int, bytes] = {}
        self._line_no = 0
        self._max_chunks = max_pending_chunks
        self._max_chars = max_pending_chars
        self._ended: TurnAborted | None = None

    def feed(self, seq: int, chunk: str) -> list[NumberedLine]:
        self._check_open()
        _check_seq(seq)
        require(chunk, str, "chunk")
        digest = _digest(chunk)
        if seq in self._seen:
            if self._seen[seq] != digest:
                self._abort(TurnAborted(f"conflicting resend of chunk {seq}"))
            return []
        self._seen[seq] = digest
        self._max_seq_seen = max(self._max_seq_seen, seq)
        if seq > self._next_seq:
            self._pending[seq] = chunk
            self._pending_chars += len(chunk)
            if len(self._pending) > self._max_chunks or self._pending_chars > self._max_chars:
                self._abort(TurnAborted("too many chunks waiting for a missing one"))
            return []
        out = self._split(chunk)
        self._next_seq += 1
        while self._next_seq in self._pending:
            waiting = self._pending.pop(self._next_seq)
            self._pending_chars -= len(waiting)
            out += self._split(waiting)
            self._next_seq += 1
        return out

    def finish(self, last_seq: int | None = None) -> list[NumberedLine]:
        """End of stream. A gap (missing chunk up to last_seq, anything still buffered, or a chunk beyond
        last_seq) aborts without flushing the partial last line, which may continue in the missing chunk."""
        self._check_open()
        if last_seq is not None:
            _check_seq(last_seq)
        if last_seq is not None and self._max_seq_seen > last_seq:
            self._abort(TurnAborted(f"chunk {self._max_seq_seen} arrived after last chunk {last_seq}"))
        expected_end = self._next_seq if last_seq is None else last_seq + 1
        if self._pending or self._next_seq < expected_end:
            self._abort(TurnAborted(f"missing chunk {self._next_seq}"))
        out = self._number(self._splitter.flush())
        self._ended = StreamFinished(f"{self.turn} already finished")
        return out

    def _split(self, chunk: str) -> list[NumberedLine]:
        try:
            return self._number(self._splitter.feed(chunk))
        except LineTooLongError:
            self._abort(TurnAborted("a line was longer than the cap"))

    def _number(self, lines: list[str]) -> list[NumberedLine]:
        out = []
        for text in lines:
            self._line_no += 1
            try:
                fresh = self._ledger.accept(self.turn, self._line_no, text)
            except LineConflict as conflict:
                self._abort(conflict)
            if fresh:
                out.append(NumberedLine(self.turn, self._line_no, text))
        return out

    def _abort(self, error: TurnAborted) -> NoReturn:
        self._ended = error
        self._pending.clear()
        self._ledger.close(self.turn)
        raise error

    def _check_open(self) -> None:
        if self._ended is not None:
            if isinstance(self._ended, StreamFinished):
                raise StreamFinished(str(self._ended))
            raise TurnAborted(f"turn already aborted: {self._ended}")

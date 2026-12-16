"""Line dedupe: each (turn, line_no) is dispatched at most once, however chunks arrive (spec B-14).

Providers number chunks on arrival (seq 0, 1, 2, ...). A chunk reaches the line splitter only once every
earlier chunk has arrived; resends of a seq are ignored; lines are numbered by emission index from 1 and
must also pass a session-wide ledger, so a second stream for the same turn can't re-emit anything.
Anything inconsistent (conflicting resend, missing chunk, runaway line, too much buffered) aborts the turn:
nothing more is emitted, and the caller re-plans.
"""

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


class DispatchLedger:
    """Remembers which (turn, line_no) pairs were dispatched, for the most recent `max_turns` turns."""

    def __init__(self, max_turns: int = 256) -> None:
        self._max_turns = max_turns
        self._turns: OrderedDict[TurnId, set[int]] = OrderedDict()
        self._closed: set[TurnId] = set()

    def accept(self, turn: TurnId, line_no: int) -> bool:
        """True exactly once per (turn, line_no). Turns evicted from the window are closed for good."""
        require(turn, TurnId, "turn")
        if turn in self._closed:
            return False
        seen = self._turns.get(turn)
        if seen is None:
            seen = self._turns[turn] = set()
            while len(self._turns) > self._max_turns:
                old, _ = self._turns.popitem(last=False)
                self._closed.add(old)
        if line_no in seen:
            return False
        seen.add(line_no)
        return True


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
        self._pending: dict[int, str] = {}
        self._pending_chars = 0
        self._seen: dict[int, str] = {}
        self._line_no = 0
        self._max_chunks = max_pending_chunks
        self._max_chars = max_pending_chars
        self._aborted: str | None = None

    def feed(self, seq: int, chunk: str) -> list[NumberedLine]:
        self._check_open()
        if not isinstance(seq, int) or isinstance(seq, bool):
            raise TypeError("seq must be an int")
        if seq < 0:
            raise ValueError("seq must be >= 0")
        require(chunk, str, "chunk")
        if seq in self._seen:
            if self._seen[seq] != chunk:
                self._abort(f"conflicting resend of chunk {seq}")
            return []
        self._seen[seq] = chunk
        if seq > self._next_seq:
            self._pending[seq] = chunk
            self._pending_chars += len(chunk)
            if len(self._pending) > self._max_chunks or self._pending_chars > self._max_chars:
                self._abort("too many chunks waiting for a missing one")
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
        """End of stream. Raises TurnAborted if any chunk up to last_seq (or any buffered one) is missing."""
        self._check_open()
        expected_end = self._next_seq if last_seq is None else last_seq + 1
        if self._pending or self._next_seq < expected_end:
            self._abort(f"missing chunk {self._next_seq}")
        out = self._number(self._splitter.flush())
        self._aborted = "finished"
        return out

    def _split(self, chunk: str) -> list[NumberedLine]:
        try:
            return self._number(self._splitter.feed(chunk))
        except LineTooLongError:
            self._abort("a line was longer than the cap")

    def _number(self, lines: list[str]) -> list[NumberedLine]:
        out = []
        for text in lines:
            self._line_no += 1
            if self._ledger.accept(self.turn, self._line_no):
                out.append(NumberedLine(self.turn, self._line_no, text))
        return out

    def _abort(self, why: str) -> NoReturn:
        self._aborted = why
        self._pending.clear()
        raise TurnAborted(why)

    def _check_open(self) -> None:
        if self._aborted is not None:
            raise TurnAborted(f"turn already ended: {self._aborted}")

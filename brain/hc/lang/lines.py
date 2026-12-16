"""Streaming line splitter: turns model output chunks into complete command lines (plan.md section 4.2).

Only `\\n` and `\\r\\n` end a line (never the other characters `str.splitlines` splits on), so quotes and
escapes split across chunks never matter. Lines carry no numbers: F011 numbers them by emission index,
starting at 1. Output is deterministic for a given chunk sequence.
An overflow raises before returning anything, so lines completed earlier in the same chunk are dropped too:
callers treat LineTooLongError as "abort the turn".
"""

DEFAULT_MAX_LINE = 64 * 1024


class LineTooLongError(ValueError):
    """A line passed the cap. The splitter stays poisoned (emits nothing) until flush()."""


class LineSplitter:
    def __init__(self, max_line: int = DEFAULT_MAX_LINE) -> None:
        if max_line < 1:
            raise ValueError("max_line must be at least 1")
        self._max_line = max_line
        self._parts: list[str] = []
        self._pending = 0
        self._poisoned = False

    def feed(self, chunk: str) -> list[str]:
        """Add a chunk; return the lines it completed, without terminators."""
        if not isinstance(chunk, str):
            raise TypeError(f"feed() takes str, got {type(chunk).__name__}")
        if self._poisoned:
            raise self._overflow()
        lines: list[str] = []
        start = 0
        while (end := chunk.find("\n", start)) != -1:
            self._append(chunk[start:end])
            lines.append(self._take())
            start = end + 1
        self._append(chunk[start:])
        return lines

    def flush(self) -> list[str]:
        """End of stream: return the trailing partial line, if any, and reset (also clears poisoning)."""
        line = "" if self._poisoned else self._take()
        self._parts.clear()
        self._pending = 0
        self._poisoned = False
        return [line] if line else []

    def _append(self, piece: str) -> None:
        if not piece:
            return
        self._parts.append(piece)
        self._pending += len(piece)
        held_cr = 1 if piece.endswith("\r") else 0
        if self._pending - held_cr > self._max_line:
            self._parts.clear()
            self._pending = 0
            self._poisoned = True
            raise self._overflow()

    def _overflow(self) -> LineTooLongError:
        limit = self._max_line
        return LineTooLongError(f"line longer than {limit} characters; stream discarded until flush()")

    def _take(self) -> str:
        line = "".join(self._parts)
        self._parts.clear()
        self._pending = 0
        return line.removesuffix("\r")

"""Streaming line splitter: turns model output chunks into complete command lines (plan.md section 4.2).

Only real newline characters end a line, so quotes and escapes split across chunks never matter.
"""

DEFAULT_MAX_LINE = 64 * 1024


class LineTooLongError(ValueError):
    """A partial line grew past the cap without a newline (a runaway model can't exhaust memory)."""


class LineSplitter:
    def __init__(self, max_line: int = DEFAULT_MAX_LINE) -> None:
        self._max_line = max_line
        self._parts: list[str] = []
        self._pending = 0

    def feed(self, chunk: str) -> list[str]:
        """Add a chunk; return the lines it completed, without terminators (`\\n` or `\\r\\n`)."""
        lines: list[str] = []
        start = 0
        while (end := chunk.find("\n", start)) != -1:
            self._parts.append(chunk[start:end])
            lines.append(self._take())
            start = end + 1
        rest = chunk[start:]
        if rest:
            self._parts.append(rest)
            self._pending += len(rest)
            if self._pending - self._held_cr() > self._max_line:
                raise LineTooLongError(f"line longer than {self._max_line} characters without a newline")
        return lines

    def flush(self) -> list[str]:
        """End of stream: return the trailing partial line, if any, and reset."""
        line = self._take()
        return [line] if line else []

    def _held_cr(self) -> int:
        return 1 if self._parts and self._parts[-1].endswith("\r") else 0

    def _take(self) -> str:
        line = "".join(self._parts)
        self._parts.clear()
        self._pending = 0
        return line.removesuffix("\r")

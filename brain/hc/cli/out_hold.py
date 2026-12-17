"""The run's stdout/stderr lines, held while a confirm card is up (F183, F044 re-check).

While held, every line is kept in order (both streams in one list) and written right after the card closes,
so nothing scrolls the card away. Nothing is ever dropped (F183 Rev 2 R4): stop records, `declined:` and
`denied:` lines and JSON records all come out once, in order. `release()` is idempotent and is called in a
`finally` by the card and again at the end of the run.
"""

from collections.abc import Callable
from typing import Any

Put = Callable[[Any, str], None]


class OutputHold:
    def __init__(self, put: Put) -> None:
        self._put = put  # the run's own line writer (run_cmd._line)
        self._held = False
        self._kept: list[tuple[Any, str]] = []

    @property
    def held(self) -> bool:
        return self._held

    def line(self, stream: Any, text: str) -> None:
        if self._held:
            self._kept.append((stream, text))
            return
        self._put(stream, text)

    def hold(self) -> None:
        self._held = True

    def release(self) -> None:
        self._held = False
        kept, self._kept = self._kept, []
        for stream, text in kept:
            self._put(stream, text)

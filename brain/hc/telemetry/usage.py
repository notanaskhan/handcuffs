"""Provider-reported token usage of one model call (F116). Counts only, never text.

`usage_from` is how the stream readers build one: every reported field is checked (an exact int from 0 to
COUNT_MAX, never a bool), then each sum. Anything wrong, or an input total of 0 (a planner prompt is never
empty), gives None: the turn then falls back to the approximate count. It never raises, so a malformed usage
object can't fail a turn whose text is fine.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from hc.core.spans import COUNT_MAX


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int

    def __post_init__(self) -> None:
        for name, value, low in (
            ("input_tokens", self.input_tokens, 1),
            ("output_tokens", self.output_tokens, 0),
        ):
            if type(value) is not int:
                raise TypeError(f"{name} must be an int")
            if not low <= value <= COUNT_MAX:
                raise ValueError(f"{name} must be from {low} to {COUNT_MAX}")


def _total(parts: Sequence[object]) -> int | None:
    total = 0
    for part in parts:
        if type(part) is not int or not 0 <= part <= COUNT_MAX:
            return None
        total += part
    return total if total <= COUNT_MAX else None


def usage_from(input_parts: Sequence[object], output_parts: Sequence[object]) -> Usage | None:
    """The Usage for these reported fields, or None when any field or sum is out of range."""
    got_in, got_out = _total(input_parts), _total(output_parts)
    if got_in is None or got_out is None or got_in == 0:
        return None
    return Usage(got_in, got_out)

"""Which list a position or an extreme points into (docs/engine/plan.md § 10.3-10.4). Pure over
hc.engine.lists results; the caller asks the fast model when the answer is `Ask`.

- "The first one": only a positional list (a real list of alike items with main actions; never an article's
  inline links or navigation). None when no list qualifies: the planner's.
- "The cheapest": the best list whose items carry the measured value; past a top list without values to the
  next list that has them. Two such lists scoring within 15 % of each other: ask.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from hc.engine import extremes
from hc.engine.lists import CLOSE_SCORES, Found, Item


@dataclass(frozen=True, slots=True)
class Chosen:
    found: Found
    item: Item | None  # None for a position: the caller picks the index (it keeps list memory)
    why: str


@dataclass(frozen=True, slots=True)
class Ask:
    """Two lists fit about equally: the fast model chooses among these (list, item) options."""

    options: tuple[tuple[Found, Item], ...]


def positional(found: Sequence[Found]) -> list[Found]:
    return [f for f in found if f.positional and f.real()]


def _close(a: Found, b: Found) -> bool:
    return a.score > 0 and b.score > CLOSE_SCORES * a.score


def for_position(found: Sequence[Found], index: int) -> Chosen | Ask | None:
    """The list "the n-th one" points into, or Ask with the n-th item of the top two, or None."""
    lists = positional(found)
    if not lists:
        return None
    top = lists[0]
    if len(lists) > 1 and _close(top, lists[1]):
        options = []
        for f in lists[:2]:
            items = f.real()
            at = index - 1 if index > 0 else len(items) + index
            if 0 <= at < len(items):
                options.append((f, items[at]))
        if len(options) > 1:
            return Ask(tuple(options))
        if options:
            return Chosen(options[0][0], None, "the only close list that long")
    return Chosen(top, None, "the main list")


def for_extreme(found: Sequence[Found], extreme: str) -> Chosen | Ask | None:
    """The item with the extreme value in the best list that carries that value."""
    valued: list[tuple[Found, Item, str]] = []
    for f in positional(found):
        item, why = extremes.pick(extreme, f.real())
        if item is not None and item.action is not None:
            valued.append((f, item, why))
    if not valued:
        return None
    if len(valued) > 1 and _close(valued[0][0], valued[1][0]):
        return Ask(tuple((f, i) for f, i, _ in valued[:2]))
    f, item, why = valued[0]
    return Chosen(f, item, why)


__all__ = ["Ask", "Chosen", "for_extreme", "for_position", "positional"]

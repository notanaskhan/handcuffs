"""List shapes (docs/engine/plan.md § 10.3, release 1 check): two-row items, the page's main list versus side
lists, and whether a list is real enough for "the first one". Pure helpers for hc.engine.lists; no site rules.

- Two-row items: a story's title row and its score / byline row are sibling rows. A one-column run of rows
  whose shapes alternate (left edge of the content, height) is merged pairwise; the row with the larger
  actions is the head and the item's main action comes from it, never from the byline row.
- Main content first: a list of single short links (categories, navigation) and a narrow list at the page's
  left or right edge score less; items that carry a price, time, duration or rating score more.
- Positional: "the first result" needs >= 3 alike items (2 when marked) whose main actions are real (a
  covering link, the item itself, or an action repeating across items), outside navigation, not links inside
  running text, and (unless the page marks it as a list) covering a fair part of the page.
"""

import itertools
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

from hc.engine import extremes

if TYPE_CHECKING:
    from hc.engine.lists import Box

PERIOD_OK: Final = 0.8  # share of rows that must follow the alternation
SHORT_WORDS: Final = 3
SHORT_LINKS: Final = 0.8  # share of items that are one short link
SHORT_PENALTY: Final = 0.3
EDGE_SHARE: Final = 0.25  # narrow: under a quarter of the page wide, within a quarter of its left or right
EDGE_PENALTY: Final = 0.5
VALUE_BONUS: Final = 1.5
VALUE_SHARE: Final = 0.5
REAL_WHY: Final = ("covering", "the item is the action", "repeats")
REAL_SHARE: Final = 0.6
AREA_SHARE: Final = 0.12  # an unmarked list covers at least this share of the page to be positional
PROSE_WORDS: Final = 4


def _sig(k: Any) -> tuple[int, int]:
    xs = [t.x for t in k.texts] + [e.x for e in k.elements if e.label]
    left = (min(xs) - k.box.x) if xs else 0
    return round(left / 16), int(k.box.h // 8)


def _best_area(k: Any, actionable: Any) -> float:
    return max((e.w * e.h for e in k.elements if actionable(e)), default=0.0)


def pairs(ordered: list[Any], make: Any, actionable: Any) -> list[Any]:
    """A one-column list whose rows alternate between two shapes, merged into (head, second row) items."""
    if len(ordered) < 4 or any(abs(k.box.x - ordered[0].box.x) > 8 for k in ordered):
        return ordered
    if any(b.box.y < a.box.y for a, b in itertools.pairwise(ordered)):
        return ordered
    sig = [_sig(k) for k in ordered]
    n = len(sig)
    same2 = sum(1 for i in range(n - 2) if sig[i] == sig[i + 2]) / (n - 2)
    diff1 = sum(1 for i in range(n - 1) if sig[i] != sig[i + 1]) / (n - 1)
    if same2 < PERIOD_OK or diff1 < PERIOD_OK:
        return ordered
    even = [_best_area(k, actionable) for k in ordered[0::2]]
    odd = [_best_area(k, actionable) for k in ordered[1::2]]
    head_parity = 0 if sum(even) / len(even) >= sum(odd) / len(odd) else 1
    head_sig = sig[head_parity]
    out: list[Any] = []
    current: Any = None
    for k, s in zip(ordered, sig, strict=True):
        if s == head_sig:
            if current is not None:
                out.append(current)
            current = k
        elif current is not None and current.head is None:
            current = make(current, k)
            out.append(current)
            current = None
        # a second row with no head above it (scrolled half out) is left out
    if current is not None:
        out.append(current)
    return out


def page_box(boxes: Sequence[Box]) -> tuple[float, float, float, float]:
    """(left, top, right, bottom) of everything on the map."""
    if not boxes:
        return 0, 0, 0, 0
    return (min(b.x for b in boxes), min(b.y for b in boxes), max(b.x + b.w for b in boxes),
            max(b.y + b.h for b in boxes))  # fmt: skip


def adjust(items: Sequence[Any], texts: Sequence[str], page: tuple[float, float, float, float],
           actionable: Any) -> tuple[float, list[str]]:  # fmt: skip
    """The score factor for the list's shape and its reasons."""
    factor, why = 1.0, []
    short = 0
    for k, text in zip(items, texts, strict=True):
        acts = [e for e in k.elements if actionable(e)]
        words = text.split()
        if len(acts) <= 1 and len(words) <= SHORT_WORDS and (not acts or (acts[0].label or "") in text):
            short += 1
    if short >= SHORT_LINKS * len(items):
        factor *= SHORT_PENALTY
        why.append("items are single short links")
    left, _, right, _ = page
    width = right - left
    x0 = min(k.box.x for k in items)
    x1 = max(k.box.x + k.box.w for k in items)
    if width > 0 and x1 - x0 < EDGE_SHARE * width and (
            x0 - left < EDGE_SHARE * width or right - x1 < EDGE_SHARE * width):  # fmt: skip
        factor *= EDGE_PENALTY
        why.append("a narrow list at the page's edge")
    valued = sum(
        1 for t in texts if any(extremes.value(kind, t) is not None for kind in extremes.VALUE_KINDS)
    )
    if valued >= VALUE_SHARE * len(items):
        factor *= VALUE_BONUS
        why.append("items show prices, times or ratings")
    return factor, why


def prose(parent_texts: Sequence[str]) -> bool:
    """Running text beside the items: they are links inside a paragraph, not a list."""
    return any(len(t.split()) >= PROSE_WORDS for t in parent_texts)


def positional(whys: Sequence[str], *, marked: bool, chrome: bool, inline: bool, area: float,
               page_area: float) -> tuple[bool, str | None]:  # fmt: skip
    """Whether "the first one" may point into this list, and why not."""
    real = sum(1 for w in whys if any(r in w for r in REAL_WHY))
    if chrome:
        return False, "navigation is not a results list"
    if inline:
        return False, "links inside running text"
    if real < (2 if marked else 3) or real < REAL_SHARE * len(whys):
        return False, "too few items with a main action"
    if not marked and page_area > 0 and area < AREA_SHARE * page_area:
        return False, "too small a part of the page"
    return True, None

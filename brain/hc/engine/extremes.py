"""Values inside list items for "the cheapest", "the earliest", "the shortest" (docs/engine/plan.md § 10.4
`extreme`): prices, clock times, durations and ratings read from an item's text. Pure; no site rules."""

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from hc.engine.lists import Item

CURRENCY: Final = r"(?:[$€£¥₹₩₺₽]|US\$|A\$|C\$|AED|USD|EUR|GBP|INR|JPY|CHF|SAR|QAR|CAD|AUD|Rs\.?|Dhs?\.?)"
NUMBER: Final = r"\d{1,3}(?:[,.\u00a0 ]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
PRICE: Final = re.compile(rf"{CURRENCY}\s?({NUMBER})|({NUMBER})\s?{CURRENCY}", re.IGNORECASE)
TIME: Final = re.compile(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\s*(am|pm|a\.m\.|p\.m\.)?", re.IGNORECASE)
DURATION: Final = re.compile(r"\b(\d{1,2})\s*h(?:rs?|ours?)?\s*(?:(\d{1,2})\s*m(?:in)?)?\b"
                             r"|\b(\d{1,3})\s*min\b", re.IGNORECASE)  # fmt: skip
RATING: Final = re.compile(r"\b([0-5](?:[.,]\d)?)\s*(?:/\s*5|out of 5|stars?|★)", re.IGNORECASE)

VALUE_KINDS: Final = ("price", "time", "duration", "rating")
# extreme name -> (value kind, pick the largest?)
KINDS: Final = {"cheapest": ("price", False), "priciest": ("price", True), "earliest": ("time", False),
                "latest": ("time", True), "shortest": ("duration", False), "longest": ("duration", True),
                "best_rated": ("rating", True), "worst_rated": ("rating", False)}  # fmt: skip


def _number(raw: str) -> float | None:
    s = raw.replace("\u00a0", "").replace(" ", "")
    cents = re.search(r"[,.](\d{1,2})$", s)
    try:
        if cents and not re.fullmatch(r"\d{1,3}([,.]\d{3})+", s):
            return float(re.sub(r"[,.]", "", s[: cents.start()]) + "." + cents.group(1))
        return float(re.sub(r"[,.]", "", s))
    except ValueError:
        return None


def value(kind: str, text: str) -> float | None:
    """The item's value of that kind (the lowest price shown, the first time or duration), or None."""
    if kind == "price":
        got = [_number(m.group(1) or m.group(2)) for m in PRICE.finditer(text)]
        nums = [g for g in got if g is not None]
        return min(nums) if nums else None
    if kind == "time":
        m = TIME.search(text)
        if m is None:
            return None
        h, mins, half = int(m.group(1)), int(m.group(2)), (m.group(3) or "").casefold().replace(".", "")
        if half == "pm" and h < 12:
            h += 12
        if half == "am" and h == 12:
            h = 0
        return h * 60 + mins
    if kind == "duration":
        m = DURATION.search(text)
        if m is None:
            return None
        if m.group(3):
            return float(m.group(3))
        return int(m.group(1)) * 60 + int(m.group(2) or 0)
    if kind == "rating":
        m = RATING.search(text)
        return float(m.group(1).replace(",", ".")) if m else None
    return None


def pick(extreme: str, items: Sequence[Item]) -> tuple[Item | None, str]:
    """The one item with the extreme value, or None and why (fewer than two values, or a tie)."""
    if extreme not in KINDS:
        return None, "unknown"
    kind, largest = KINDS[extreme]
    valued = [(v, it) for it in items if (v := value(kind, it.text)) is not None]
    if len(valued) < 2:
        return None, f"fewer than two items show a {kind}"
    valued.sort(key=lambda p: -p[0] if largest else p[0])
    if valued[0][0] == valued[1][0]:
        return None, f"two items share the same {kind}"
    return valued[0][1], f"the {kind} of {len(valued)} items"

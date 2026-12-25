"""Spoken dates for forms (docs/engine/plan.md § 5 R2.3): "3 January", "January 3rd", "the 3rd of Jan
2027", "tomorrow", "2027-01-03" -> a calendar day. A day without a year is the next one on or after today.
Month names are English here; anything else is the planner's. Pure; no site rules. Also reads a calendar's
shown month ("January 2027", "Jan 2027") for the picker route."""

import datetime as dt
import re
from typing import Final

MONTHS: Final = ("january", "february", "march", "april", "may", "june", "july", "august", "september",
                 "october", "november", "december")  # fmt: skip
_MON: Final = {m[:3]: i + 1 for i, m in enumerate(MONTHS)} | {"sept": 9}
_MONTH_RE: Final = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|" \
                   r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"  # fmt: skip
_DAY_RE: Final = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR_RE: Final = r"(?:,? (\d{4}))?"


def _month(word: str) -> int:
    return _MON.get(word[:4] if word.startswith("sept") else word[:3], 0)


def _make(year: int | None, month: int, day: int, today: dt.date) -> dt.date | None:
    try:
        if year is not None:
            return dt.date(year, month, day)
        got = dt.date(today.year, month, day)
        return got if got >= today else dt.date(today.year + 1, month, day)
    except ValueError:
        return None


def spoken(text: str, today: dt.date) -> dt.date | None:
    """The day `text` names, or None."""
    t = " ".join(text.casefold().replace(".", " ").split()).removeprefix("the ").strip()
    if t in ("today",):
        return today
    if t in ("tomorrow",):
        return today + dt.timedelta(days=1)
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t):
        return _make(int(m.group(1)), int(m.group(2)), int(m.group(3)), today)
    if m := re.fullmatch(rf"{_DAY_RE}(?: of)? {_MONTH_RE}{_YEAR_RE}", t):
        year = int(m.group(3)) if m.group(3) else None
        return _make(year, _month(m.group(2)), int(m.group(1)), today)
    if m := re.fullmatch(rf"{_MONTH_RE} (?:the )?{_DAY_RE}{_YEAR_RE}", t):
        year = int(m.group(3)) if m.group(3) else None
        return _make(year, _month(m.group(1)), int(m.group(2)), today)
    return None


def shown_month(text: str) -> tuple[int, int] | None:
    """(year, month) for a calendar heading like "January 2027" or "Jan 2027", else None."""
    t = " ".join(text.casefold().replace(",", " ").split())
    if m := re.fullmatch(rf"{_MONTH_RE} (\d{{4}})", t):
        return int(m.group(2)), _month(m.group(1))
    return None


def day_label(label: str, day: dt.date) -> int:
    """How well a calendar cell's label names `day`: 2 the full date in words ("3 January 2027", "Sunday,
    January 3, 2027"), 1 just the day number, 0 not it."""
    t = " ".join(label.casefold().replace(",", " ").split())
    if t == str(day.day):
        return 1
    words = t.split()
    named = any(_month(w) == day.month for w in words if w.isalpha())
    if str(day.day) in [w.rstrip("stndrh") for w in words] and str(day.year) in words and named:
        return 2
    return 0


__all__ = ["MONTHS", "day_label", "shown_month", "spoken"]

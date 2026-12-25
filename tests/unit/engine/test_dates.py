"""Spoken dates and calendar headings (hc.engine.dates, plan § 5 R2.3)."""

import datetime as dt

import pytest

from hc.engine import dates

TODAY = dt.date(2026, 12, 26)


@pytest.mark.parametrize(("said", "day"), [
    ("3 January", dt.date(2027, 1, 3)), ("January 3rd", dt.date(2027, 1, 3)),
    ("the 3rd of Jan", dt.date(2027, 1, 3)), ("30 december", dt.date(2026, 12, 30)),
    ("26 December", TODAY), ("3 Jan 2028", dt.date(2028, 1, 3)), ("March 5, 2027", dt.date(2027, 3, 5)),
    ("tomorrow", dt.date(2026, 12, 27)), ("2027-02-01", dt.date(2027, 2, 1)), ("sept 9", dt.date(2027, 9, 9)),
])  # fmt: skip
def test_spoken_days_are_the_next_such_day(said: str, day: dt.date) -> None:
    assert dates.spoken(said, TODAY) == day


@pytest.mark.parametrize("said", ["31 February", "next week", "3/1", "economy", "13th month"])
def test_anything_else_is_not_a_date(said: str) -> None:
    assert dates.spoken(said, TODAY) is None


def test_headings_and_day_cells() -> None:
    assert dates.shown_month("January 2027") == (2027, 1) and dates.shown_month("Jan, 2027") == (2027, 1)
    assert dates.shown_month("Book now") is None
    day = dt.date(2027, 1, 3)
    assert dates.day_label("3", day) == 1 and dates.day_label("3 January 2027", day) == 2
    assert dates.day_label("Sunday, January 3, 2027", day) == 2 and dates.day_label("13", day) == 0
    assert dates.day_label("3 February 2027", day) == 0

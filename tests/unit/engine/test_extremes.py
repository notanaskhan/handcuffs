"""Extremes (plan § 10.4): prices, times, durations and ratings read from item text."""

from hc.engine.extremes import pick, value
from hc.engine.lists import Box, Item


def item(i: int, text: str) -> Item:
    return Item(index=i, box=Box(0, 0, 1, 1), text=text, key=text, action=i, why="")


def test_values() -> None:
    assert value("price", "Was $1,250.00 now $999") == 999
    assert value("price", "€20,99 · 2 left") == 20.99
    assert value("price", "1.234,56 EUR") == 1234.56
    assert value("price", "AED 310") == 310
    assert value("time", "Departs 7:05 pm") == 19 * 60 + 5
    assert value("time", "12:30 am") == 30
    assert value("duration", "2h 15m nonstop") == 135 and value("duration", "45 min") == 45
    assert value("rating", "4.5 out of 5") == 4.5
    assert value("price", "no price here") is None


def test_pick_the_cheapest_and_refuse_ties() -> None:
    items = [item(1, "A · $420"), item(2, "B · $310"), item(3, "C · $385")]
    best, _ = pick("cheapest", items)
    assert best is not None and best.index == 2
    assert pick("priciest", items)[0].index == 1  # type: ignore[union-attr]
    tie, why = pick("cheapest", [item(1, "$5"), item(2, "$5")])
    assert tie is None and "same" in why
    assert pick("cheapest", [item(1, "$5")])[0] is None

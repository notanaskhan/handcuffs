"""Extremes past the visible part (plan § 10.4, Release 2): "the cheapest" reads a list longer than the screen
by scrolling, compares every item, then scrolls back to the winner; caps on scrolls and items."""

from hc.engine import lists, sweep
from hc.engine.sweep import Press, Step, Sweep
from unit.engine.maps import MapBuilder

VIEW_Y, VIEW_H = 80, 700
CARD = 140


def screen(prices: list[str], offset: int, *, unique: bool = True) -> MapBuilder:
    """The visible part of a page of result cards scrolled down by `offset` px: only cards whose middle
    shows are mapped (pass A reads visible controls only)."""
    b = MapBuilder(view={"x": 0, "y": VIEW_Y, "w": 1200, "h": VIEW_H})
    main = b.group(100, VIEW_Y, 900, VIEW_H, subrole="AXLandmarkMain")
    for i, price in enumerate(prices):
        y = VIEW_Y + 20 + CARD * i - offset
        if not (VIEW_Y <= y + 60 <= VIEW_Y + VIEW_H):
            continue
        card = b.group(110, y, 880, 120, parent=main)
        title = f"Flight {i + 1}" if unique else "Flight"
        b.element("AXLink", title, 130, y + 10, 300, 24, group=card)
        b.text(price, 700, y + 10, 80, 24, group=card)
        b.element("AXButton", "Select", 860, y + 40, 110, 40, group=card)
    return b


def drive(prices: list[str], *, px_per_unit: int = 100, unique: bool = True,
          extreme: str = "cheapest") -> tuple[Press | None, list[Step], int]:  # fmt: skip
    """Runs a sweep on the fake page like the reflex does: scroll, map again, advance again."""
    s = Sweep(extreme)
    offset, steps = 0, []
    bottom = max(0, VIEW_Y + 20 + CARD * len(prices) + 40 - (VIEW_Y + VIEW_H))
    for _ in range(12):
        b = screen(prices, offset, unique=unique)
        body = b.body()
        got = sweep.advance(s, body, lists.find(body))
        if not isinstance(got, Step):
            return got, steps, offset
        steps.append(got)
        move = got.amount * px_per_unit * (1 if got.direction == "down" else -1)
        offset = max(0, min(bottom, offset + move))
    raise AssertionError("the sweep never ended")


def test_the_cheapest_below_the_fold_is_found_and_scrolled_back_to() -> None:
    prices = ["$420", "$310", "$385", "$510", "$99", "$450", "$330", "$600", "$505", "$415"]
    press, steps, _ = drive(prices)
    assert press is not None and "$99" in press.item.text
    downs = [s for s in steps if s.direction == "down"]
    assert 1 <= len(downs) <= sweep.MAX_SCROLLS
    assert "read over" in press.why


def test_the_cheapest_seen_first_scrolls_back_up_to_it() -> None:
    prices = ["$420", "$15", "$385", "$510", "$99", "$450", "$330", "$600", "$505", "$415"]
    press, steps, _ = drive(prices)
    assert press is not None and "$15" in press.item.text
    assert steps[-1].direction == "up"  # back to the second card


def test_a_list_that_fits_is_pressed_at_once() -> None:
    press, steps, _ = drive(["$420", "$310", "$385"])
    assert steps == [] and press is not None and "$310" in press.item.text


def test_scrolls_and_items_are_capped() -> None:
    prices = [f"${500 - i}" for i in range(40)]  # the cheapest is the last one, far below
    press, steps, _ = drive(prices)
    assert len([s for s in steps if s.direction == "down"]) == sweep.MAX_SCROLLS
    assert press is not None and "$500" not in press.item.text  # the cheapest of what 4 screens showed
    full = Sweep("cheapest")
    body = screen(["$1", "$2", "$3", "$4", "$5"], 0).body()
    full.seen = {f"x{i}": (lists.find(body)[0].items[0], 0.0) for i in range(sweep.MAX_ITEMS)}
    got = sweep.advance(full, body, lists.find(body))
    assert not isinstance(got, Step)  # at the item cap: no more scrolling


def test_the_scroll_is_measured_when_the_page_moves_another_amount() -> None:
    prices = ["$420", "$310", "$385", "$510", "$99", "$450", "$330", "$600", "$505", "$415"]
    for per in (60, 100, 180):
        press, _, _ = drive(prices, px_per_unit=per)
        assert press is not None and "$99" in press.item.text, per


def test_without_anchors_the_asked_units_are_used() -> None:
    prices = ["$420", "$310", "$385", "$510", "$99", "$450"]
    press, _, _ = drive(prices, px_per_unit=120, unique=False)
    # identical titles: identity by text still tells the cards apart by their prices
    assert press is not None and "$99" in press.item.text


def test_a_tie_over_the_whole_list_hands_over() -> None:
    prices = ["$420", "$99", "$385", "$510", "$99", "$450"]
    press, _, _ = drive(prices)
    assert press is None

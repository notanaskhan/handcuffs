"""Extremes past the visible part (plan § 10.4, Release 2): "the cheapest" reads a list longer than the screen
by scrolling, compares every item, then scrolls back to the winner; caps on scrolls and items."""

from hc.engine import lists, sweep
from hc.engine.sweep import Press, Step, Sweep, Wait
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
    for _ in range(30):
        b = screen(prices, offset, unique=unique)
        body = b.body()
        got = sweep.advance(s, body, lists.find(body))
        if isinstance(got, Wait):  # the page didn't move (its end): look again
            continue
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
    full.keys = {"x"}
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


def test_a_scroll_still_moving_is_looked_at_again_until_it_stops() -> None:
    prices = ["$420", "$310", "$385", "$510", "$99", "$450", "$330", "$600"]
    s = Sweep("cheapest")
    first = screen(prices, 0).body()
    step = sweep.advance(s, first, lists.find(first))
    assert isinstance(step, Step)
    asked = int(step.amount * sweep.PX_PER_UNIT)
    # Chrome's frames lag the wheel scroll: the old places (with a few px of noise), then where it ended
    for at in (0, 9, 9):
        mid = screen(prices, at).body()
        assert isinstance(sweep.advance(s, mid, lists.find(mid)), Wait)
    end = screen(prices, asked).body()
    got = sweep.advance(s, end, lists.find(end))
    assert not isinstance(got, Wait) and s.offset == asked  # landed as asked: no further look
    assert "$99#0" in s.seen


def test_a_page_that_does_not_move_is_its_end_after_a_few_still_looks() -> None:
    prices = ["$420", "$310", "$385", "$510", "$99", "$450", "$330", "$600"]
    s = Sweep("cheapest")
    first = screen(prices, 0).body()
    assert isinstance(sweep.advance(s, first, lists.find(first)), Step)
    for _ in range(sweep.MIN_STILL):
        assert isinstance(sweep.advance(s, first, lists.find(first)), Wait)
    got = sweep.advance(s, first, lists.find(first))
    assert s.done and isinstance(got, Press) and "$99" in got.item.text


def test_an_item_clipped_at_the_top_is_not_a_second_item_with_the_same_price() -> None:
    prices = ["$420", "$99", "$385", "$510", "$450", "$330"]
    s = Sweep("cheapest")
    first = screen(prices, 0)
    g = next(t.group for t in first.texts if t.label == "$99")
    first.text("Nonstop", 130, 330, 100, 20, group=g)  # seen whole: "$99 · Nonstop"
    a = first.body()
    assert isinstance(sweep.advance(s, a, lists.find(a)), Step)
    b = screen(prices, 150).body()  # its second line is above the top edge now: "$99" alone
    got = sweep.advance(s, b, lists.find(b))
    while isinstance(got, Wait):  # moved less than half as far as asked: looks again until still
        got = sweep.advance(s, b, lists.find(b))
    assert len([k for k in s.seen if "99" in k]) == 1
    assert not isinstance(got, Wait)


def test_a_winner_clipped_at_the_top_edge_is_scrolled_back_to_before_the_press() -> None:
    """2026-12-26 live (a shop's cheapest book in the row cut by the view's top edge): its picture and title
    link were cut off, so its main action read as "Add to basket". Pressed only once wholly in view."""
    prices = ["$420", "$99", "$385", "$510", "$450"]
    s = Sweep("cheapest")
    a = screen(prices, 0).body()
    assert isinstance(sweep.advance(s, a, lists.find(a)), Step)
    b = MapBuilder(view={"x": 0, "y": VIEW_Y, "w": 1200, "h": VIEW_H})  # scrolled 200: card 2 is clipped
    main = b.group(100, VIEW_Y, 900, VIEW_H, subrole="AXLandmarkMain")
    clipped = b.group(110, VIEW_Y, 880, 60, parent=main)
    b.text("$99", 700, VIEW_Y + 5, 80, 24, group=clipped)
    b.element("AXButton", "Select", 860, VIEW_Y + 10, 110, 40, group=clipped)
    for i, price in enumerate(prices[2:], start=2):
        card = b.group(110, VIEW_Y + 20 + CARD * i - 200, 880, 120, parent=main)
        b.element("AXLink", f"Flight {i + 1}", 130, VIEW_Y + 30 + CARD * i - 200, 300, 24, group=card)
        b.text(price, 700, VIEW_Y + 30 + CARD * i - 200, 80, 24, group=card)
        b.element("AXButton", "Select", 860, VIEW_Y + 60 + CARD * i - 200, 110, 40, group=card)
    body = b.body()
    got = sweep.advance(s, body, lists.find(body))
    while isinstance(got, Wait):
        got = sweep.advance(s, body, lists.find(body))
    assert isinstance(got, Step) and got.direction == "up" and got.key == "the winner"

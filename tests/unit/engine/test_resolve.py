"""Resolver (plan § 10.4): simple commands parse to reflexes; names match exact > starts > contains >
close."""

import pytest

from hc.engine.resolve import Reflex, heard, item_index, match
from unit.engine.maps import MapBuilder


@pytest.mark.parametrize(("said", "want"), [
    ("select the first option", Reflex("press_item", index=1)),
    ("Click the second result.", Reflex("press_item", index=2)),
    ("the first one", Reflex("press_item", index=1)),
    ("open the last link", Reflex("press_item", index=-1)),
    ("please pick result 3", Reflex("press_item", index=3)),
    ("the cheapest", Reflex("extreme", extreme="cheapest")),
    ("book the cheapest flight", Reflex("extreme", extreme="cheapest")),
    ("select the earliest one", Reflex("extreme", extreme="earliest")),
    ("click Continue", Reflex("press", name="Continue")),
    ("press the Sign up button", Reflex("press", name="Sign up")),
    ("click on Add to cart", Reflex("press", name="Add to cart")),
    ("click that", Reflex("that")),
    ("go back", Reflex("back")),
    ("forward", Reflex("forward")),
    ("next tab", Reflex("tab", text="next")),
    ("close this tab", Reflex("tab", text="close")),
    ("scroll down a bit", Reflex("scroll", direction="down", amount="a bit")),
    ("scroll to the top", Reflex("scroll", direction="up", amount="to the top")),
    ("focus the email field", Reflex("focus", name="email")),
    ("type Dubai Marina into the search box", Reflex("type", name="search", text="Dubai Marina")),
    ("choose Economy from the cabin menu", Reflex("menu", parts=("cabin", "Economy"))),  # or a dropdown
    ("click File > New", Reflex("menu", parts=("File", "New"))),
    ("type 5 > 3", Reflex("type", text="5 > 3")),
    ("File > Open Recent > Clear Menu", Reflex("menu", parts=("File", "Open Recent", "Clear Menu"))),
    ("select Find and Replace in the Edit menu", Reflex("menu", parts=("Edit", "Find and Replace"))),
    ("tick I agree", Reflex("set", name="I agree", text="on")),
    ("untick the newsletter box", Reflex("set", name="newsletter", text="off")),
    ("turn flexible dates on", Reflex("set", name="flexible dates", text="on")),
    ("switch off notifications", Reflex("set", name="notifications", text="off")),
    ("set the date to 3 January", Reflex("choose", name="date", text="3 January")),
    ("set cabin to Business", Reflex("choose", name="cabin", text="Business")),
    ("choose economy", Reflex("press", name="economy", pick=True)),
])  # fmt: skip
def test_simple_commands_parse(said: str, want: Reflex) -> None:
    assert heard(said) == want


@pytest.mark.parametrize("said", [
    "click Continue and then fill in the form", "search for flights to Dubai, then book the cheapest",
    "what is the weather", "", "open Safari", "play some jazz", "type hello then press return",
    "a > b > c > d > e",
    "book me a table for two at eight tomorrow night "
    "somewhere nice near the marina with a view",
])  # fmt: skip
def test_bigger_requests_are_the_planners(said: str) -> None:
    assert heard(said) is None


def scene() -> MapBuilder:
    b = MapBuilder()
    b.element("AXButton", "Continue", 0, 0, 100, 30, group=None)
    b.element("AXButton", "Continue shopping", 0, 40, 100, 30, group=None)
    b.element("AXLink", "Contact us", 0, 80, 100, 30, group=None)
    b.element("AXButton", "Select", 0, 120, 100, 30, group=None)
    b.element("AXButton", "Select", 0, 160, 100, 30, group=None)
    b.element("AXTextField", "Search", 0, 200, 300, 30, group=None, press=False)
    b.element("AXButton", "Pay", 0, 240, 100, 30, group=None, enabled=False)
    return b


def test_an_exact_name_wins_over_a_longer_one() -> None:
    got = match("continue", scene().elements)
    assert got.winner is not None and got.winner.id == 1 and got.reason == "one exact match"


def test_two_equal_names_go_to_the_fast_model() -> None:
    got = match("Select", scene().elements)
    assert got.winner is None and [c.element.id for c in got.candidates] == [4, 5]


def test_close_spelling_and_starts_with() -> None:
    assert match("contnue shopping", scene().elements).winner.id == 2  # type: ignore[union-attr]
    assert match("contact", scene().elements).winner.id == 3  # type: ignore[union-attr]


def test_fields_only_for_typing_and_disabled_reported() -> None:
    assert match("search", scene().elements, fields=True).winner.id == 6  # type: ignore[union-attr]
    assert match("search", scene().elements).winner is None
    assert match("pay", scene().elements).reason == "disabled"


def test_item_index_counts_from_either_end() -> None:
    assert item_index(1, 4) == 0 and item_index(-1, 4) == 3 and item_index(5, 4) is None


def test_an_exact_name_below_the_fold_beats_a_visible_contains() -> None:
    from hc.wire.map import MapView

    b = MapBuilder()
    b.element("AXLink", "View history", 100, 200, 90, 20, group=None)
    exact = b.element("AXLink", "History", 100, 900, 60, 0, group=None)  # clipped to the bottom edge
    view = MapView(x=0, y=100, w=1200, h=800)
    got = match("History", b.body().elements, view=view)
    assert got.winner is not None and got.winner.id == exact and got.reason == "one exact match"


def test_of_two_exact_names_the_visible_one_wins() -> None:
    from hc.wire.map import MapView

    b = MapBuilder()
    off = b.element("AXLink", "History", 100, 2400, 60, 20, group=None)
    on = b.element("AXLink", "History", 100, 300, 60, 20, group=None)
    view = MapView(x=0, y=100, w=1200, h=800)
    got = match("History", b.body().elements, view=view)
    assert got.winner is not None and got.winner.id == on and off != on
    assert match("History", b.body().elements).winner is None  # no view: ask


def test_a_partial_name_below_the_fold_does_not_count() -> None:
    from hc.wire.map import MapView

    b = MapBuilder()
    visible = b.element("AXLink", "View history", 1100, 281, 90, 20, group=None)
    b.element("AXLink", "History of Dubai", 354, 960, 120, 0, group=None)  # clipped: off-screen
    b.element("AXLink", "History and Traditions", 316, 960, 140, 0, group=None)
    got = match("History", b.body().elements, view=MapView(x=0, y=100, w=1200, h=860))
    assert got.winner is not None and got.winner.id == visible


def test_a_window_control_beats_a_menu_command_of_the_same_name() -> None:
    b = MapBuilder()
    b.element("AXButton", "New", 0, 0, 30, 30, group=None)
    b.element("AXMenuItem", "New", 0, 0, 0, 0, group=None, menu=True, keys="cmd+n", near="File")
    got = match("new", b.elements, view=None)
    assert got.winner is not None and not got.winner.menu
    alone = match("new", b.elements[1:], view=b.view)
    assert alone.winner is not None and alone.winner.menu  # a closed menu's command counts as shown

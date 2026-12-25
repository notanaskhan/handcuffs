"""Release 1 check fixes (plan § 10.3): two-row stories, the main list over a sidebar, extremes across lists,
and no positional target on an article."""

from hc.engine import items
from hc.engine.lists import find
from unit.engine.maps import MapBuilder, article, cards, results, shop, story_table


def test_two_row_stories_are_one_item_each_and_open_the_title() -> None:
    b = MapBuilder()
    titles = story_table(b)
    top = find(b.body())[0]
    assert "two rows per item" in top.reasons
    assert [i.action for i in top.items] == titles
    assert "points" in top.items[1].text and top.items[1].text.startswith("2.")
    got = items.for_position(find(b.body()), 2)
    assert isinstance(got, items.Chosen) and got.found.real()[1].action == titles[1]


def test_a_byline_row_whose_title_is_scrolled_out_is_left_out() -> None:
    b = MapBuilder()
    titles = story_table(b, orphan=True)
    top = find(b.body())[0]
    assert [i.action for i in top.items] == titles


def test_the_product_row_beats_the_category_sidebar() -> None:
    b = MapBuilder()
    pictures = shop(b)
    found = find(b.body())
    assert [i.action for i in found[0].items] == pictures
    side = next(f for f in found if len(f.items) == 25)
    assert (
        "items are single short links" in side.reasons and "a narrow list at the page's edge" in side.reasons
    )
    got = items.for_position(found, 1)
    assert isinstance(got, items.Chosen) and got.found.real()[0].action == pictures[0]


def test_the_cheapest_uses_the_list_that_shows_prices() -> None:
    b = MapBuilder()
    pictures = shop(b)
    got = items.for_extreme(find(b.body()), "cheapest")
    assert isinstance(got, items.Chosen) and got.item is not None and got.item.action == pictures[3]


def test_the_cheapest_falls_back_past_a_top_list_without_prices() -> None:
    b = MapBuilder()
    results(b, n=8)  # a big results list without prices
    selects = cards(b, y0=1100)
    found = find(b.body())
    assert "Snippet" in found[0].items[0].text  # the results list is on top
    got = items.for_extreme(found, "cheapest")
    assert isinstance(got, items.Chosen) and got.item is not None and got.item.action == selects[1]


def test_two_close_lists_with_prices_ask_the_fast_model() -> None:
    b = MapBuilder()
    cards(b, y0=220)
    cards(b, prices=("$99", "$98", "$97", "$96"), y0=900)
    got = items.for_extreme(find(b.body()), "cheapest")
    assert isinstance(got, items.Ask) and len(got.options) == 2


def test_an_article_has_no_list_for_the_first_result() -> None:
    b = MapBuilder()
    article(b)
    found = find(b.body())
    assert found  # repeated shapes exist, but none is a results list
    assert items.for_position(found, 1) is None
    assert not items.positional(found)
    reasons = {r for f in found for r in f.reasons if r.startswith("not for positions")}
    assert any("navigation" in r for r in reasons) and any("main action" in r or "running text" in r
                                                           for r in reasons)  # fmt: skip

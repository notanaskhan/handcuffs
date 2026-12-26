"""Lists (plan § 10.3) over fixture maps: the right list wins, items in reading order, main actions."""

from hc.engine.lists import find, norm
from unit.engine.maps import MapBuilder, cards, grid, nav, results, table


def test_cards_with_select_buttons_win_over_the_nav_menu() -> None:
    b = MapBuilder()
    nav(b)
    selects = cards(b)
    found = find(b.body())
    top = found[0]
    assert [i.action for i in top.items] == selects
    assert all("repeats" in i.why for i in top.items)
    assert top.items[0].text.startswith("Morning flight") and "$420" in top.items[0].text
    nav_list = next(f for f in found if any("navigation" in r for r in f.reasons))
    assert nav_list.score < top.score / 10
    assert top.confidence > 0.6


def test_a_nav_menu_alone_is_found_but_penalised() -> None:
    b = MapBuilder()
    nav(b)
    found = find(b.body())
    assert found and any("navigation" in r for r in found[0].reasons)


def test_search_results_pick_the_covering_link_in_order() -> None:
    b = MapBuilder()
    nav(b)
    links = results(b)
    top = find(b.body())[0]
    assert [i.action for i in top.items] == links
    assert top.items[0].why == "a link covering the item"
    assert top.items[2].key == norm(top.items[2].text)


def test_a_product_grid_reads_by_row_then_left_to_right_and_skips_the_heart() -> None:
    b = MapBuilder()
    grid(b)
    top = find(b.body())[0]
    assert [i.text.split(" · ")[0] for i in top.items] == [f"Product {n}" for n in range(1, 7)]
    assert top.items[0].why == "a link covering the item"  # the picture link covers most of the tile
    rtl = find(b.body(), rtl=True)[0]
    assert [i.text.split(" · ")[0] for i in rtl.items][:3] == ["Product 3", "Product 2", "Product 1"]


def test_table_rows_use_the_repeated_open_button() -> None:
    b = MapBuilder()
    opens = table(b)
    top = find(b.body())[0]
    assert [i.action for i in top.items] == opens
    assert "marked as a list or table" in top.reasons


def test_two_items_count_only_when_marked() -> None:
    b = MapBuilder()
    table(b, n=2)
    assert len(find(b.body())[0].items) == 2
    plain = MapBuilder()
    box = plain.group(0, 200, 800, 200)
    for i in range(2):
        card = plain.group(0, 200 + 100 * i, 800, 90, parent=box)
        plain.text(f"Thing {i}", 10, 210 + 100 * i, 100, 20, group=card)
        plain.element("AXButton", "Go", 700, 210 + 100 * i, 80, 30, group=card)
    assert not [f for f in find(plain.body()) if len(f.items) == 2]


def test_adverts_are_marked_and_not_counted() -> None:
    b = MapBuilder()
    cards(b, titles=("Sponsored · Ad flight", "Noon flight", "Evening flight", "Night flight"))
    top = find(b.body(), advert=("sponsored", "ad"))[0]
    assert top.items[0].advert and not top.items[1].advert
    assert top.real()[0].text.startswith("Noon flight")
    assert "possibly an advert among the items" in top.reasons


def test_no_groups_means_no_lists() -> None:
    b = MapBuilder()
    b.element("AXButton", "Continue", 0, 0, 100, 30, group=None)
    assert find(b.body()) == ()


def test_a_flattened_card_list_takes_its_row_texts() -> None:
    """Chrome drops the plain card boxes: headings and times sit beside the price boxes under one parent (the
    shape read live from tests/fixtures/engine/results.html)."""
    b = MapBuilder()
    main = b.group(214, 205, 792, 775, subrole="AXLandmarkMain")
    results = b.group(230, 268, 760, 294, parent=main)
    selects = []
    for i, (title, price) in enumerate((("Morning flight", "$420"), ("Noon flight", "$310"),
                                        ("Evening flight", "$385"))):  # fmt: skip
        y = 292 + 76 * i
        right = b.group(858, y, 119, 18, parent=results)
        head = b.group(243, y - 11, 107, 19, parent=results, role="AXHeading")
        b.text(title, 243, y - 11, 107, 19, group=head)
        b.text(f"0{6 + i}:15 · 2h 10m", 243, y + 12, 101, 17, group=results)
        b.text(price, 858, y, 34, 18, group=right)
        selects.append(b.element("AXButton", "Select", 907, y - 6, 70, 30, group=right))
    top = find(b.body())[0]
    assert [i.action for i in top.items] == selects
    assert top.items[0].text.startswith("Morning flight") and "$420" in top.items[0].text
    assert "repeats" in top.items[0].why


def test_native_outline_rows_are_the_items_and_their_own_main_action() -> None:
    """v1.29: a native outline's rows are elements and the ancestors of their cells' texts."""
    b = MapBuilder()
    outline = b.group(0, 100, 600, 400, role="AXOutline")
    rows = []
    for i in range(5):
        y = 100 + 44 * i
        row = b.group(0, y, 600, 44, parent=outline, role="AXRow")
        rows.append(b.element("AXRow", f"Note {i + 1}", 0, y, 600, 44, group=row))
        cell = b.group(0, y, 600, 44, parent=row, role="AXCell")
        b.text(f"Note {i + 1}", 10, y + 4, 200, 18, group=cell)
    top = find(b.body())[0]
    assert [i.action for i in top.items] == rows and top.confidence >= 0.8

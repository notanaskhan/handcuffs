"""Fixture maps for the engine tests (plan § 10.3): a tiny builder of v1.26 `map_result` bodies with groups,
elements and texts, and the five shapes the Lists tests need (results list, product grid, nav menu, table
rows, cards with Select buttons)."""

from dataclasses import dataclass, field
from typing import Any

from hc.wire.map import MapElement, MapGroup, MapResultBody, MapText


@dataclass
class MapBuilder:
    groups: list[MapGroup] = field(default_factory=list)
    elements: list[MapElement] = field(default_factory=list)
    texts: list[MapText] = field(default_factory=list)
    view: Any = None  # v1.27: the visible part (None: unknown, all visible)

    def group(self, x: int, y: int, w: int, h: int, *, parent: int | None = None, role: str = "AXGroup",
              subrole: str | None = None) -> int:  # fmt: skip
        gid = len(self.groups) + 1
        self.groups.append(MapGroup(id=gid, parent=parent, role=role, subrole=subrole, x=x, y=y, w=w, h=h))
        return gid

    def element(self, role: str, label: str | None, x: int, y: int, w: int, h: int, *, group: int | None,
                press: bool = True, enabled: bool = True, sensitive: bool = False,
                **kw: Any) -> int:  # fmt: skip
        eid = len(self.elements) + 1
        self.elements.append(MapElement(id=eid, role=role, subrole=kw.get("subrole"), label=label,
                                        near=kw.get("near"), inferred=False,
                                        x=x, y=y, w=w, h=h,
                                        enabled=enabled, focused=False, selected=kw.get("selected"),
                                        press=press, sensitive=sensitive, window=0, group=group,
                                        keys=kw.get("keys"), menu=kw.get("menu", False),
                                        in_frame=kw.get("in_frame", False)))  # fmt: skip
        return eid

    def text(self, label: str, x: int, y: int, w: int, h: int, *, group: int | None) -> None:
        self.texts.append(MapText(group=group, label=label, x=x, y=y, w=w, h=h))

    def body(self, *, title: str = "Results", version: int = 3) -> MapResultBody:
        return MapResultBody(reply_to="msg_map0000001", status="ok", reason=None, map_version=version,
                             fingerprint="mfp_0123456789abcdef",
                             app={"bundle_id": "com.example.browser", "pid": 4242},  # type: ignore[arg-type]
                             site="example.test", title=title, stale=False, truncated=False, ms=5,
                             elements=self.elements, groups=self.groups, texts=self.texts,
                             view=self.view)  # fmt: skip


def nav(b: MapBuilder, labels: tuple[str, ...] = ("Home", "Flights", "Hotels", "Deals", "Help")) -> int:
    """A header navigation bar of links (must never win)."""
    header = b.group(0, 100, 1200, 60, subrole="AXLandmarkBanner")
    bar = b.group(200, 110, 800, 40, parent=header, subrole="AXLandmarkNavigation")
    for i, label in enumerate(labels):
        li = b.group(200 + 160 * i, 110, 150, 40, parent=bar)
        b.element("AXLink", label, 205 + 160 * i, 115, 140, 30, group=li)
    return bar


def cards(b: MapBuilder, prices: tuple[str, ...] = ("$420", "$310", "$385", "$510"),
          titles: tuple[str, ...] = ("Morning flight", "Noon flight", "Evening flight", "Night flight"),
          *, y0: int = 220, parent: int | None = None, first: int = 0) -> list[int]:  # fmt: skip
    """Result cards, each with a title, a price and a Select button; returns the Select element ids."""
    main = b.group(100, y0 - 10, 900, 140 * len(prices) + 20, parent=parent, subrole="AXLandmarkMain")
    out = []
    for i, (title, price) in enumerate(zip(titles, prices, strict=True)):
        y = y0 + 140 * i
        card = b.group(110, y, 880, 120, parent=main)
        b.text(title, 130, y + 10, 300, 24, group=card)
        b.text(price, 700, y + 10, 80, 24, group=card)
        n = first + i
        b.text(f"{6 + n}:15 am · 2h {10 + 5 * n}m", 130, y + 50, 200, 20, group=card)
        b.element("AXLink", "Details", 130, y + 85, 60, 20, group=card)
        out.append(b.element("AXButton", "Select", 860, y + 40, 110, 40, group=card))
    return out


def results(b: MapBuilder, n: int = 5) -> list[int]:
    """Search results: each item a heading link covering most of the item, a snippet text."""
    lst = b.group(100, 200, 700, 110 * n, role="AXList")
    out = []
    for i in range(n):
        y = 200 + 110 * i
        item = b.group(100, y, 700, 100, parent=lst)
        link = b.group(100, y, 700, 70, parent=item, role="AXLink")
        out.append(b.element("AXLink", f"Result {i + 1} title", 100, y, 700, 70, group=item))
        b.text(f"Result {i + 1} title", 100, y + 5, 400, 24, group=link)
        b.text(f"Snippet number {i + 1}", 100, y + 75, 600, 20, group=item)
    return out


def grid(b: MapBuilder, cols: int = 3, rows: int = 2) -> list[int]:
    """A product grid: tiles with a picture link, a name, a price, a small heart toggle and Add to cart."""
    area = b.group(100, 200, 960, 360 * rows)
    out = []
    for r in range(rows):
        for c in range(cols):
            x, y = 100 + 320 * c, 200 + 360 * r
            tile = b.group(x, y, 300, 340, parent=area)
            b.element("AXLink", f"Product {r * cols + c + 1}", x, y, 300, 200, group=tile)
            b.text(f"Product {r * cols + c + 1}", x + 10, y + 210, 200, 20, group=tile)
            b.text(f"€{20 + 7 * (r * cols + c)},99", x + 10, y + 240, 80, 20, group=tile)
            b.element("AXCheckBox", "Save", x + 270, y + 10, 20, 20, group=tile)
            out.append(b.element("AXButton", "Add to cart", x + 10, y + 280, 200, 40, group=tile))
    return out


def table(b: MapBuilder, n: int = 4) -> list[int]:
    """Table rows: a name cell, a date and an Open button per row."""
    t = b.group(100, 200, 900, 50 * n, role="AXTable")
    out = []
    for i in range(n):
        row = b.group(100, 200 + 50 * i, 900, 48, parent=t, role="AXRow")
        b.text(f"Invoice {i + 1}", 110, 210 + 50 * i, 200, 20, group=row)
        b.text(f"2026-12-{10 + i}", 400, 210 + 50 * i, 100, 20, group=row)
        out.append(b.element("AXButton", "Open", 900, 205 + 50 * i, 80, 36, group=row))
    return out


def story_table(b: MapBuilder, n: int = 5, *, y0: int = 209, orphan: bool = False) -> list[int]:
    """A two-row story table (as read live from a news aggregator): per story a title row (rank, vote arrow,
    title link, site link) and a shorter byline row (points, user, age, comments) as sibling AXRows; returns
    the title link ids. `orphan`: the table starts with a byline row whose title row is scrolled out."""
    table_ = b.group(177, y0, 754, 36 * n + 20, role="AXTable")
    out = []
    y = y0
    if orphan:
        row = b.group(177, y, 754, 12, parent=table_, role="AXRow")
        cell = b.group(213, y, 718, 12, parent=row, role="AXCell")
        b.text("12 points", 213, y, 60, 12, group=cell)
        b.element("AXLink", "someone", 280, y, 60, 12, group=cell)
        y += 17
    for i in range(n):
        row = b.group(177, y, 754, 19, parent=table_, role="AXRow")
        rank = b.group(177, y, 22, 19, parent=row, role="AXCell")
        b.text(f"{i + 1}.", 180, y + 2, 16, 15, group=rank)
        title = b.group(213, y, 718, 19, parent=row, role="AXCell")
        b.element("AXLink", None, 199, y + 3, 14, 16, group=rank)
        out.append(b.element("AXLink", f"Story number {i + 1} about something", 213, y + 1, 300 + 20 * i, 17,
                             group=title))  # fmt: skip
        b.element("AXLink", f"site{i}.example", 530 + 20 * i, y + 4, 60, 13, group=title)
        meta = b.group(177, y + 19, 754, 12, parent=table_, role="AXRow")
        cell = b.group(213, y + 19, 718, 12, parent=meta, role="AXCell")
        b.text(f"{100 + i} points", 213, y + 19, 60, 12, group=cell)
        b.element("AXLink", f"user{i}", 280, y + 19, 80 + 5 * i, 12, group=cell)
        b.element("AXLink", f"{i + 1} hours ago", 370, y + 19, 51, 12, group=cell)
        b.element("AXLink", f"{10 * i + 3} comments", 431, y + 19, 70, 12, group=cell)
        y += 36
    return out


def shop(b: MapBuilder, prices: tuple[str, ...] = ("£51.77", "£53.74", "£50.10", "£47.82")) -> list[int]:
    """A shop page: a narrow sidebar list of category links at the left edge (many items) beside a product
    row (picture link, name link, price, Add to basket); returns the product picture link ids."""
    side = b.group(145, 442, 215, 538, role="AXList")
    for i, name in enumerate(("Travel", "Mystery", "Historical Fiction", "Sequential Art", "Classics",
                              "Philosophy", "Romance", "Womens Fiction", "Fiction", "Childrens",
                              "Religion", "Nonfiction", "Music", "Default", "Science Fiction",
                              "Sports and Games", "Add a comment", "Fantasy", "New Adult", "Young Adult",
                              "Science", "Poetry", "Paranormal", "Art", "Psychology")):  # fmt: skip
        li = b.group(170, 442 + 20 * i, 190, 21, parent=side)
        b.element("AXLink", name, 170, 444 + 20 * i, 8 * len(name), 17, group=li)
    grid_ = b.group(410, 584, 840, 396, role="AXList")
    out = []
    for i, price in enumerate(prices):
        x = 410 + 210 * i
        tile = b.group(x, 584, 210, 396, parent=grid_)
        out.append(b.element("AXLink", f"Novel title {i + 1}", x + 15, 600, 180, 156, group=tile))
        b.element("AXLink", f"Novel title {i + 1}", x + 15, 800, 120, 17, group=tile)
        b.text(price, x + 15, 840, 60, 20, group=tile)
        b.text("In stock", x + 15, 870, 60, 17, group=tile)
        b.element("AXButton", "Add to basket", x + 15, 900, 120, 30, group=tile)
    return out


def article(b: MapBuilder) -> list[int]:
    """An article: a hatnote line and paragraphs with inline links (no list), a small picture gallery in an
    infobox and a contents list inside navigation; returns the hatnote link ids."""
    b.element("AXLink", "Main page", 80, 167, 100, 20, group=None)
    b.element("AXButton", "Search", 1180, 167, 100, 20, group=None)
    toc = b.group(128, 339, 176, 533, subrole="AXLandmarkNavigation")
    lst = b.group(128, 339, 176, 533, parent=toc, role="AXList")
    for i, name in enumerate(("(Top)", "Etymology", "History", "Geography", "Climate", "Economy")):
        li = b.group(128, 339 + 29 * i, 176, 29, parent=lst)
        b.element("AXLink", name, 130, 339 + 29 * i, 164, 29, group=li)
    body = b.group(344, 379, 672, 601)
    hat = b.group(344, 379, 672, 27, parent=body)
    b.text("Not to be confused with", 344, 382, 160, 19, group=hat)
    out = [b.element("AXLink", "Duba, Saudi Arabia", 510, 382, 139, 19, group=hat)]
    hat2 = b.group(344, 405, 672, 53, parent=body)
    b.text("This article is about the city. For the emirate, see", 344, 408, 330, 19, group=hat2)
    out.append(b.element("AXLink", "Emirate of Dubai", 680, 408, 120, 19, group=hat2))
    for p in range(2):
        y = 465 + 270 * p
        para = b.group(344, y, 672, 250, parent=body)
        for j in range(4):
            b.text("is the most populous city in the country and a", 344, y + 30 * j, 300, 19, group=para)
            b.element("AXLink", f"Inline link {p}-{j}", 650, y + 30 * j, 90 + 10 * j, 19, group=para)
    cell = b.group(709, 734, 291, 230)
    for i in range(4):
        x, y = 709 + 145 * (i % 2), 734 + 130 * (i // 2)
        pic = b.group(x, y, 142, 97, parent=cell)
        b.element("AXLink", f"Picture {i}", x, y, 140, 97, group=pic)
    return out

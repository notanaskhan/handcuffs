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

    def group(self, x: int, y: int, w: int, h: int, *, parent: int | None = None, role: str = "AXGroup",
              subrole: str | None = None) -> int:  # fmt: skip
        gid = len(self.groups) + 1
        self.groups.append(MapGroup(id=gid, parent=parent, role=role, subrole=subrole, x=x, y=y, w=w, h=h))
        return gid

    def element(self, role: str, label: str | None, x: int, y: int, w: int, h: int, *, group: int | None,
                press: bool = True, enabled: bool = True, sensitive: bool = False,
                **kw: Any) -> int:  # fmt: skip
        eid = len(self.elements) + 1
        self.elements.append(MapElement(id=eid, role=role, label=label, near=kw.get("near"), inferred=False,
                                        x=x, y=y, w=w, h=h,
                                        enabled=enabled, focused=False, selected=kw.get("selected"),
                                        press=press, sensitive=sensitive, window=0, group=group))  # fmt: skip
        return eid

    def text(self, label: str, x: int, y: int, w: int, h: int, *, group: int | None) -> None:
        self.texts.append(MapText(group=group, label=label, x=x, y=y, w=w, h=h))

    def body(self, *, title: str = "Results", version: int = 3) -> MapResultBody:
        return MapResultBody(reply_to="msg_map0000001", status="ok", reason=None, map_version=version,
                             fingerprint="mfp_0123456789abcdef",
                             app={"bundle_id": "com.example.browser", "pid": 4242},  # type: ignore[arg-type]
                             site="example.test", title=title, stale=False, truncated=False, ms=5,
                             elements=self.elements, groups=self.groups, texts=self.texts)  # fmt: skip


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

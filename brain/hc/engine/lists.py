"""Lists (docs/engine/plan.md § 3 "Lists", § 10.3): the repeated items of one live map and each item's main
action. Pure over a `MapResultBody` read with `lists: true` (elements, their ancestor `groups`, the visible
`texts`); no model, no site rules. Item text is untrusted page text: callers fence it before any prompt and
never log it.

1. every parent's children (child groups and elements directly under it) are described by frame and the
   kinds of elements inside;
2. alike neighbours join: widths within 10 %, left edges within 8 pt or the same row, >= 60 % shared kinds;
3. a group of 3 or more is a list; 2 only when the page marks it as a list or table;
4. score = area covered x item count, with extra for text; much less inside navigation, header, footer,
   toolbars and menus;
5. items in reading order: by row, then left to right (right to left for RTL pages);
6. each item's main action: a link (or clickable box) covering the item, else the largest labelled action
   that repeats across items; small icons, toggles and menus count less;
7. the lists best first, each with a confidence and the reasons.
"""

import itertools
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from hc.engine import list_shapes
from hc.wire.map import MapElement, MapGroup, MapResultBody, MapText

LISTY: Final = frozenset({"AXList", "AXTable", "AXOutline", "AXGrid", "AXBrowser"})
ROWS: Final = frozenset({"AXRow"})
CHROME_SUBROLES: Final = frozenset({"AXLandmarkNavigation", "AXLandmarkBanner", "AXLandmarkContentInfo"})
CHROME_ROLES: Final = frozenset({"AXToolbar", "AXMenuBar", "AXMenu", "AXTabGroup", "AXMenuBarItem"})
TOGGLES: Final = frozenset({"AXCheckBox", "AXSwitch", "AXToggle", "AXRadioButton", "AXDisclosureTriangle"})
MENUS: Final = frozenset({"AXPopUpButton", "AXMenuButton", "AXComboBox"})
FIELDS: Final = frozenset({"AXTextField", "AXTextArea", "AXSearchField", "AXSecureTextField", "AXComboBox"})
WIDTH_TOL: Final = 0.10
EDGE_PT: Final = 8
SHARED_KINDS: Final = 0.6
CHROME_PENALTY: Final = 0.1
CLOSE_SCORES: Final = 0.85  # the top two within 15 %: ask which one
SMALL_PT: Final = 24
TEXT_MAX: Final = 200


@dataclass(frozen=True, slots=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    def contains(self, o: Box, slack: float = 2) -> bool:
        return (o.x >= self.x - slack and o.y >= self.y - slack and o.x + o.w <= self.x + self.w + slack
                and o.y + o.h <= self.y + self.h + slack)  # fmt: skip


def box(n: MapElement | MapGroup | MapText) -> Box:
    return Box(n.x, n.y, n.w, n.h)


@dataclass(frozen=True, slots=True)
class Item:
    index: int  # 1-based, reading order
    box: Box
    text: str  # the item's texts joined (page text)
    key: str  # identity across scrolling: the normalised text
    action: int | None  # the main action's element id
    why: str
    advert: bool = False


@dataclass(frozen=True, slots=True)
class Found:
    parent: int | None  # the parent group id (None: the web area)
    items: tuple[Item, ...]
    score: float
    confidence: float
    reasons: tuple[str, ...]
    positional: bool = True  # a real list "the first one" may point into (else only names reach it)

    def real(self) -> tuple[Item, ...]:
        """The items that are not marked as possible adverts (positions count these)."""
        return tuple(i for i in self.items if not i.advert)


def norm(text: str) -> str:
    """Case-folded, accents and punctuation dropped, spaces collapsed (for matching and identity)."""
    t = unicodedata.normalize("NFKD", text.casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w$€£¥₹%:.]+", " ", t).split())


@dataclass(slots=True)
class _Child:
    ref: tuple[str, int]  # ("g", group id) or ("e", element id)
    box: Box
    role: str
    kinds: frozenset[str]
    elements: list[MapElement]
    texts: list[MapText]
    head: _Child | None = None  # a two-row item: its first row (the main action comes from it)


class _Tree:
    def __init__(self, body: MapResultBody) -> None:
        self.groups = {g.id: g for g in body.groups}
        self.elements = list(body.elements)
        self.texts = list(body.texts)
        self.under: dict[int, list[MapElement]] = {}
        self.texts_under: dict[int, list[MapText]] = {}
        for e in self.elements:
            for gid in self.chain(e.group):
                self.under.setdefault(gid, []).append(e)
        for t in self.texts:
            for gid in self.chain(t.group):
                self.texts_under.setdefault(gid, []).append(t)

    def chain(self, gid: int | None) -> Iterable[int]:
        seen: set[int] = set()
        while gid is not None and gid in self.groups and gid not in seen:
            seen.add(gid)
            yield gid
            gid = self.groups[gid].parent

    def in_chrome(self, gid: int | None) -> bool:
        return any(self.groups[g].subrole in CHROME_SUBROLES or self.groups[g].role in CHROME_ROLES
                   for g in self.chain(gid))  # fmt: skip

    def children(self) -> dict[int | None, list[_Child]]:
        out: dict[int | None, list[_Child]] = {}
        for g in self.groups.values():
            els, txs = self.under.get(g.id, []), self.texts_under.get(g.id, [])
            if (els or txs) and box(g).area > 0:
                kinds = frozenset({e.role for e in els} | ({"text"} if txs else set()))
                out.setdefault(g.parent, []).append(_Child(("g", g.id), box(g), g.role, kinds, els, txs))
        for e in self.elements:
            if box(e).area > 0:
                kinds = frozenset({e.role} | ({"text"} if e.label else set()))
                out.setdefault(e.group, []).append(_Child(("e", e.id), box(e), e.role, kinds, [e], []))
        return out


def _alike(a: _Child, b: _Child) -> bool:
    if abs(a.box.w - b.box.w) > WIDTH_TOL * max(a.box.w, b.box.w):
        return False
    if abs(a.box.x - b.box.x) > EDGE_PT and abs(a.box.y - b.box.y) > EDGE_PT:
        return False
    union = a.kinds | b.kinds
    return not union or len(a.kinds & b.kinds) / len(union) >= SHARED_KINDS


def _clusters(kids: Sequence[_Child]) -> list[list[_Child]]:
    root = list(range(len(kids)))

    def find(i: int) -> int:
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i

    for i in range(len(kids)):
        for j in range(i + 1, len(kids)):
            if kids[i].ref[0] == kids[j].ref[0] and kids[i].role == kids[j].role and _alike(kids[i], kids[j]):
                root[find(i)] = find(j)
    groups: dict[int, list[_Child]] = {}
    for i, k in enumerate(kids):
        groups.setdefault(find(i), []).append(k)
    return list(groups.values())


def _order(items: list[_Child], rtl: bool) -> list[_Child]:
    rows: list[list[_Child]] = []
    for k in sorted(items, key=lambda k: (k.box.y, k.box.x)):
        if rows and abs(k.box.y - rows[-1][0].box.y) <= max(EDGE_PT, 0.5 * min(k.box.h, rows[-1][0].box.h)):
            rows[-1].append(k)
        else:
            rows.append([k])
    return [k for row in rows for k in sorted(row, key=lambda k: k.box.x, reverse=rtl)]


def _union(a: Box, b: Box) -> Box:
    x0, y0 = min(a.x, b.x), min(a.y, b.y)
    return Box(x0, y0, max(a.x + a.w, b.x + b.w) - x0, max(a.y + a.h, b.y + b.h) - y0)


def _band(ordered: list[_Child], tree: _Tree, parent: int | None) -> list[_Child]:
    """Flattened layouts (a browser drops plain wrapper boxes): in a one-column list, the texts and elements
    under the same parent but outside every item join the item whose row band holds their centre."""
    if parent is None or len(ordered) < 2:
        return ordered
    tops = [k.box.y for k in ordered]
    gaps = sorted(b - a for a, b in itertools.pairwise(tops))
    if not gaps or gaps[0] <= EDGE_PT:
        return ordered  # a grid or a row: no bands
    half = gaps[len(gaps) // 2] / 2
    taken = {e.id for k in ordered for e in k.elements}
    taken_texts = {id(t) for k in ordered for t in k.texts}
    extra_e = [e for e in tree.under.get(parent, []) if e.id not in taken]
    extra_t = [t for t in tree.texts_under.get(parent, []) if id(t) not in taken_texts]
    out = []
    for k in ordered:
        mid = k.box.y + k.box.h / 2
        es = [e for e in extra_e if abs(e.y + e.h / 2 - mid) < half]
        ts = [t for t in extra_t if abs(t.y + t.h / 2 - mid) < half]
        grown = k.box
        for b in [box(e) for e in es] + [box(t) for t in ts]:
            grown = _union(grown, b)
        out.append(_Child(k.ref, grown, k.role, k.kinds, [*k.elements, *es], [*k.texts, *ts]))
    return out


def _text(k: _Child) -> str:
    parts = [t.label for t in sorted(k.texts, key=lambda t: (t.y, t.x))]
    if not parts:
        parts = [e.label for e in k.elements if e.label]
    seen: list[str] = []
    for p in parts:
        if p not in seen:
            seen.append(p)
    return " · ".join(seen)[:TEXT_MAX]


def _actionable(e: MapElement) -> bool:
    return e.press and e.enabled and e.label is not None and e.role not in FIELDS and not e.sensitive


def _repeat_key(e: MapElement, item: Box) -> tuple[str, int, int]:
    return (e.role, round((e.x - item.x) / EDGE_PT), round((e.y - item.y) / EDGE_PT))


def _main(k: _Child, siblings: Sequence[_Child]) -> tuple[int | None, str]:
    if k.head is not None:  # a two-row item: only its first row's actions (never the byline's links)
        return _main(k.head, [s.head or s for s in siblings])
    if k.ref[0] == "e":
        e = k.elements[0]
        return (e.id, "the item is the action") if _actionable(e) else (None, "no labelled action")
    acts = [e for e in k.elements if _actionable(e)]
    if not acts:
        return None, "no labelled action"
    covering = [e for e in acts if (e.role == "AXLink" and box(e).area >= 0.5 * k.box.area)
                or box(e).area >= 0.8 * k.box.area]  # fmt: skip
    if covering:
        best = max(covering, key=lambda e: box(e).area)
        how = "a link" if best.role == "AXLink" else "a clickable box"
        return best.id, f"{how} covering the item"
    others = [s for s in siblings if s is not k]
    shapes = [{_repeat_key(e, s.box) for e in s.elements if _actionable(e)} for s in others]
    labels = [{(e.role, norm(e.label or "")) for e in s.elements if _actionable(e)} for s in others]

    def weight(e: MapElement) -> tuple[float, float]:
        n = max(1, len(others))
        repeat = sum(1 for sh, lb in zip(shapes, labels, strict=True)
                     if _repeat_key(e, k.box) in sh or (e.role, norm(e.label or "")) in lb) / n  # fmt: skip
        w = box(e).area * (0.5 + repeat)
        if e.w < SMALL_PT and e.h < SMALL_PT:
            w *= 0.3
        if e.role in TOGGLES:
            w *= 0.2
        if e.role in MENUS:
            w *= 0.3
        return w, repeat

    best = max(acts, key=lambda e: weight(e)[0])
    rep = weight(best)[1]
    return best.id, "the largest labelled action that repeats across items" if rep >= 0.5 else (
        "the largest labelled action")  # fmt: skip


def _merge(head: _Child, second: _Child) -> _Child:
    return _Child(head.ref, _union(head.box, second.box), head.role, head.kinds | second.kinds,
                  [*head.elements, *second.elements], [*head.texts, *second.texts], head=head)  # fmt: skip


def _advert(text: str, words: frozenset[str]) -> bool:
    return bool(words) and any(w in words for w in norm(text).split()[:6])


def find(body: MapResultBody, *, rtl: bool = False, advert: Iterable[str] = ()) -> tuple[Found, ...]:
    """The map's lists, best first (empty when the map carries no groups)."""
    if body.status != "ok" or not body.groups:
        return ()
    tree = _Tree(body)
    ads = frozenset(advert)
    page = list_shapes.page_box([*(box(e) for e in body.elements), *(box(t) for t in body.texts)])
    page_area = max(0.0, page[2] - page[0]) * max(0.0, page[3] - page[1])
    scored: list[tuple[float, int | None, list[_Child], list[str], tuple[bool, str | None]]] = []
    for parent, kids in tree.children().items():
        marked = parent is not None and tree.groups[parent].role in LISTY
        for raw in _clusters(kids):
            rows = all(k.role in ROWS for k in raw)
            if len(raw) < 2 or (len(raw) == 2 and not (marked or rows)):
                continue
            cluster = _band(_order(raw, rtl), tree, parent)
            paired = list_shapes.pairs(cluster, _merge, _actionable)
            two_rows = len(paired) < len(cluster) and len(paired) >= 2
            if two_rows:
                cluster = paired
            covered = sum(k.box.area for k in cluster)
            texts = sum(min(3, len(k.texts) or (1 if _text(k) else 0)) for k in cluster) / len(cluster)
            score = covered * len(cluster) * (1 + 0.25 * texts)
            why = [f"{len(cluster)} alike items"]
            if two_rows:
                why.append("two rows per item")
            if marked or rows:
                why.append("marked as a list or table")
            chrome = tree.in_chrome(parent)
            if chrome:
                score *= CHROME_PENALTY
                why.append("inside navigation, a header, footer, toolbar or menu")
            factor, shape = list_shapes.adjust(cluster, [_text(k) for k in cluster], page, _actionable)
            score *= factor
            why.extend(shape)
            inline = cluster[0].ref[0] == "e" and list_shapes.prose(
                [t.label for t in tree.texts if t.group == parent])  # fmt: skip
            x0, y0, x1, y1 = list_shapes.page_box([k.box for k in cluster])
            mains = [_main(k, cluster)[1] for k in cluster]
            pos = list_shapes.positional(mains, marked=marked or rows, chrome=chrome, inline=inline,
                                         area=(x1 - x0) * (y1 - y0), page_area=page_area)  # fmt: skip
            scored.append((score, parent, cluster, why, pos))
    scored.sort(key=lambda s: -s[0])
    out: list[Found] = []
    for n, (score, parent, cluster, why, (usable, not_pos)) in enumerate(scored):
        ordered = _order(cluster, rtl)
        items = []
        for i, k in enumerate(ordered, start=1):
            action, reason = _main(k, ordered)
            text = _text(k)
            items.append(Item(index=i, box=k.box, text=text, key=norm(text)[:80], action=action, why=reason,
                              advert=_advert(text, ads)))  # fmt: skip
        nxt = scored[n + 1][0] if n + 1 < len(scored) else 0.0
        prev = scored[n - 1][0] if n > 0 else 0.0
        rival = max(nxt, prev)
        ratio = rival / score if score > 0 else 1.0
        confidence = 0.5 if ratio > CLOSE_SCORES else 0.6 + 0.4 * (1 - min(1.0, ratio))
        reasons = list(why)
        if ratio > CLOSE_SCORES:
            reasons.append("another list scores within 15 %")
        with_action = sum(1 for it in items if it.action is not None)
        if with_action * 2 < len(items):
            confidence *= 0.6
            reasons.append("most items have no labelled action")
        if any(it.advert for it in items):
            reasons.append("possibly an advert among the items")
        if not_pos:
            reasons.append(f"not for positions: {not_pos}")
        out.append(Found(parent=parent, items=tuple(items), score=score, confidence=round(confidence, 3),
                         reasons=tuple(reasons), positional=usable))  # fmt: skip
    return tuple(out)


__all__ = ["Box", "Found", "Item", "find", "norm"]

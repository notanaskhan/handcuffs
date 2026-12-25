"""Cookie and consent banners (docs/engine/plan.md Release 1 item 5, docs/engine/notes.md): find one in a live
map read with `lists: true`, and the choice to make when it is in the way.

A banner is a region whose own texts carry a cookie or consent word and that holds a reject, close or accept
button whose whole label is one of the choices
(the words are in hints.toml; with hints off nothing is found and the planner deals with it). The choice is
reject / necessary-only when offered, else close; accept only when nothing else is offered and the banner
blocks the target (a modal dialog, or it overlaps the target). Pure: the caller presses through the gate.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from hc.engine.lists import Box, box, norm
from hc.wire.map import MapElement, MapGroup, MapResultBody

DIALOG_SUBROLES: Final = frozenset({"AXApplicationDialog", "AXApplicationAlertDialog", "AXDialog"})
LEVELS: Final = 6


@dataclass(frozen=True, slots=True)
class Banner:
    box: Box
    reject: int | None
    close: int | None
    accept: int | None
    modal: bool

    def choice(self, target: Box | None) -> tuple[int, str] | None:
        """The element to press and which choice it is, or None (leave the banner alone)."""
        if self.reject is not None:
            return self.reject, "reject"
        if self.close is not None:
            return self.close, "close"
        if self.accept is not None and (self.modal or (target is not None and overlaps(self.box, target))):
            return self.accept, "accept"
        return None

    def blocks(self, target: Box | None) -> bool:
        return self.modal or (target is not None and overlaps(self.box, target))


def overlaps(a: Box, b: Box) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def _is(label: str, words: Sequence[str]) -> bool:
    """Exact, after normalising (security review H1: "Accept and send" is never "accept")."""
    return norm(label) in {norm(w) for w in words}


def find(body: MapResultBody, *, reject: Sequence[str], close: Sequence[str], accept: Sequence[str],
         banner: Sequence[str]) -> Banner | None:  # fmt: skip
    if body.status != "ok" or not banner or not body.groups:
        return None
    groups = {g.id: g for g in body.groups}
    buttons = [e for e in body.elements if e.press and e.enabled and e.label and not e.sensitive]
    choices = [e for e in buttons if _is(e.label or "", [*reject, *accept])]
    for anchor in choices:
        region = _region(anchor, groups, body, banner)
        if region is None:
            continue
        area = box(region)
        inside = [e for e in buttons if area.contains(box(e))]

        def first(words: Sequence[str], inside: list[MapElement] = inside) -> int | None:
            return next((e.id for e in inside if _is(e.label or "", words)), None)

        modal = any(groups[g].subrole in DIALOG_SUBROLES or groups[g].role == "AXSheet"
                    for g in _chain(anchor.group, groups))  # fmt: skip
        return Banner(box=area, reject=first(reject), close=first(close), accept=first(accept), modal=modal)
    return None


def _chain(gid: int | None, groups: dict[int, MapGroup]) -> list[int]:
    out: list[int] = []
    while gid is not None and gid in groups and gid not in out:
        out.append(gid)
        gid = groups[gid].parent
    return out


def _region(anchor: MapElement, groups: dict[int, MapGroup], body: MapResultBody,
            words: Sequence[str]) -> MapGroup | None:  # fmt: skip
    """The nearest ancestor (<= 6 levels) whose texts carry a consent word."""
    for gid in _chain(anchor.group, groups)[:LEVELS]:
        g = groups[gid]
        area = box(g)
        texts = [t.label for t in body.texts if area.contains(box(t))]
        if any(w in norm(t) for t in texts for w in words):
            return g
    return None

"""Simple compounds (2026-12-26 launch test): a request made only of simple reflexes runs as those reflexes in
order, with no planner call ("add the cheapest to the basket" = the cheapest item, then "Add to basket";
"go to example.com, find the cheapest book, open it and add it to the basket"). Pure; no site rules.

- Parts are split on "and", "then", "and then", "after that" and commas; 2 to MAX_PARTS parts.
- Only the first part may open a site ("go to <host>"; hc.engine.opening: a host only, never an app).
- "find / get / look for the cheapest <words> [on the (first) page | in the list]" is the extreme (or the
  position) itself; "open it" / "click it" right after an item is that item's own press (dropped).
- "add <it | the item> to [the | my] <place>" is a press named "add to <place>"; after an item named in the
  same part, the item's own control of that name when it has one (the part after it is then skipped), else
  the item is opened and the press made there.
- Every other part must parse alone as one simple reflex of CHAIN_KINDS (hc.engine.resolve.heard); anything
  else (a search, typing, a correction, a question) makes the whole request the planner's.
"""

import re
from dataclasses import replace
from typing import Final

from hc.engine import opening, resolve
from hc.engine.resolve import Reflex

MAX_PARTS: Final = 4
CHAIN_KINDS: Final = frozenset({"press", "press_item", "extreme", "that", "set", "choose", "open"})
SPLIT: Final = re.compile(r"\s*(?:,\s*)?\b(?:and then|after that|and|then)\b\s*|\s*[,;]\s*")
PLACE: Final = re.compile(r"\s+(?:on|in|from|of) (?:the |this )?(?:first |current )?(?:page|list|results?|"
                          r"screen)$")  # fmt: skip
FIND: Final = re.compile(r"^(?:find|get|look for|go for|locate)\s+")
SAME: Final = re.compile(
    r"(?:open|click|press|tap|select|choose|pick|go to)(?: on)? (?:it|that|this)(?: one)?"
)
ADD: Final = re.compile(r"(?:add|put|move|save) (.+?) (?:to|in|into|on) (?:the |my |your )?(.{1,40})")
ITSELF: Final = frozenset({"it", "that", "this", "that one", "this one", "them"})


def chain(said: str) -> tuple[Reflex, ...] | None:
    """The reflexes of a simple compound in order, or None (the planner's)."""
    if not isinstance(said, str) or not said.strip() or len(said) > 300:
        return None
    if resolve.corrected(said)[0]:
        return None
    head: list[Reflex] = []
    rest = said
    lead = opening.lead(said)
    if lead is not None and lead.site is not None and lead.closed:
        head, rest = [Reflex("open", name=lead.site)], lead.rest
    text = " ".join(rest.strip().split()).rstrip(".!?")
    parts = [p for p in SPLIT.split(text) if p and p.strip()]
    if not parts or len(head) + len(parts) > MAX_PARTS:
        return None
    out = list(head)
    for part in parts:
        got = _part(part.strip(), out)
        if got is None:
            return None
        out.extend(got)
    if len(out) < 2 or any(r.kind not in CHAIN_KINDS for r in out):
        return None
    return tuple(out)


def _part(part: str, before: list[Reflex]) -> list[Reflex] | None:
    low = " ".join(part.casefold().split())
    item_before = bool(before) and before[-1].kind in ("press_item", "extreme")
    if SAME.fullmatch(low):
        return [] if item_before else [Reflex("that")]
    if m := ADD.fullmatch(low):
        what, place = m.group(1), _orig(part, m.group(2))
        press = Reflex("press", name=f"add to {place}")
        if what in ITSELF:
            return [press]
        item = _item(what)  # its own "Add to basket" when it has one, else opened and pressed there
        return [replace(item, name=press.name), press] if item is not None else None
    found = FIND.sub("", low, count=1)
    if found != low:
        item = _item(found)
        return [item] if item is not None else None
    got = resolve.heard(PLACE.sub("", part))
    return [got] if got is not None else None


def _item(words: str) -> Reflex | None:
    """ "the cheapest book on the first page" -> the extreme; "the second result" -> the position."""
    got = resolve.heard(PLACE.sub("", words))
    return got if got is not None and got.kind in ("press_item", "extreme") else None


def _orig(raw: str, low: str) -> str:
    at = raw.casefold().rfind(low)
    return raw[at : at + len(low)] if at >= 0 else low


__all__ = ["CHAIN_KINDS", "chain"]

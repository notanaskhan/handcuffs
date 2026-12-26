"""Resolver (docs/engine/plan.md § 3 "Resolver", § 10.4): words -> one reflex, and a name -> one map element
or a short list of candidates. Never acts. Pure; no site rules.

Reflexes: press(name) | press_item(index) | extreme(cheapest|...) | focus(name) | type(text, field) |
choose(value, control) | set(on|off, control) | scroll(direction, amount) | back | forward |
tab(next|previous|close|name) | that | menu(parts) (v1.29: "click File > New", "choose New from the File
menu": a menu bar command). v1.28 forms: "tick / untick X", "turn X on", "set X to Y" and "choose
Y in X"; "select / choose Y" alone is a press marked `pick` (a dropdown's value when nothing is named Y).
Only a whole simple command parses (one verb, one target; "and" / "then" / commas never do): anything else is
the planner's. Names match exact > starts with > contains > close spelling (>= 0.85); one clear winner needs a
gap of 0.15 to the runner-up, otherwise the best 12 go to the fast model (hc.engine.pick). The map may hold
named controls outside the visible part (v1.27 `beyond`): an exact name there still beats a visible
"contains" (the caller scrolls to it first), other names there don't count; among equally good names the one
visible wins when it is alone.

Release 2 item 3 (corrections): a leading "no", "not that one", "actually", "sorry", "I meant", "instead" or
"rather" (and a trailing "instead" / "rather") is a correction of the last target: it is taken off, the rest
must still be one whole simple command ("no, the second one", "instead, the cheapest", "actually click
Cancel"), and the reflex carries `correction`; the caller decides what the last press left to undo.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Final

from hc.engine.lists import FIELDS, norm
from hc.wire.map import MapElement, MapView

GAP: Final = 0.15
CLOSE: Final = 0.85
TOP: Final = 12
NAME_WORDS: Final = 8

ORDINALS: Final = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
                   "fifth": 5, "5th": 5, "sixth": 6, "6th": 6, "seventh": 7, "7th": 7, "eighth": 8, "8th": 8,
                   "ninth": 9, "9th": 9, "tenth": 10, "10th": 10, "last": -1, "second to last": -2,
                   "second last": -2, "top": 1}  # fmt: skip
EXTREMES: Final = {"cheapest": "cheapest", "lowest price": "cheapest", "lowest priced": "cheapest",
                   "least expensive": "cheapest", "cheapest one": "cheapest", "most expensive": "priciest",
                   "priciest": "priciest", "highest price": "priciest", "earliest": "earliest",
                   "latest": "latest", "shortest": "shortest", "fastest": "shortest", "quickest": "shortest",
                   "longest": "longest", "best rated": "best_rated", "highest rated": "best_rated",
                   "top rated": "best_rated", "worst rated": "worst_rated"}  # fmt: skip
NOUNS: Final = (r"one|option|result|item|link|card|entry|choice|row|listing|match|hit|video|product|"
                r"flight|hotel|room|offer|deal|article|story|post|song|track|email|message|thing|"
                r"button")  # fmt: skip
VERBS: Final = r"click|press|tap|hit|push|select|choose|pick|open|activate|take|book|go with|play"
PRESS_VERBS: Final = r"click|press|tap|hit|push|select|choose|pick"  # never "open" or "play": apps, media
POLITE: Final = re.compile(r"^(?:please |can you |could you |would you |now |just |ok |okay |and )+|"
                           r"(?: please| for me| now| thanks| thank you)+$")  # fmt: skip
COMPOUND: Final = re.compile(r"\b(?:and|then|after that|also)\b|[,;]")
FOCUS: Final = r"(?:focus|go to|click in|click into|jump to) (?:the )?(.+?) (?:field|box|input)"
CHOOSE: Final = r"(?:choose|select|pick|set) (.+?) (?:from|in|as) (?:the )?(.+?)(?: menu| list| dropdown)?"
ROLE_WORDS: Final = r"(?: button| link| tab| option| checkbox| icon| menu| item)?"
# v1.28 forms: tick / untick a checkbox, radio or switch; "set <control> to <value>"
SET_ON: Final = r"tick|check|turn on|switch on|toggle on|select the checkbox"
SET_OFF: Final = r"untick|uncheck|turn off|switch off|toggle off|clear the checkbox"
STATE_WORDS: Final = r"(?: box| checkbox| check box| switch| toggle| option| radio| radio button)?"
SET_TO: Final = r"set (?:the )?(.+?) (?:to|as) (.+)"
PICK_VERBS: Final = r"select|choose|pick"
CORRECTION: Final = re.compile(r"^(?:no+|nope|nah|not (?:that|this)(?: one)?|wrong(?: one)?|actually|"
                               r"sorry|oops|i meant|i mean|instead|rather|make it|change (?:that|it) to)"
                               r"\b[\s,.!:;-]*",
                               re.IGNORECASE)  # fmt: skip
CORRECTION_TAIL: Final = re.compile(r"[\s,]+(?:instead|rather)$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Reflex:
    # press | press_item | extreme | focus | type | choose | set | scroll | back | forward | tab | that |
    # fill;
    # R3: hover (name) | hover_menu (name: the trigger, text: the item) | drag (name: the source, text:
    # the drop)
    kind: str
    name: str | None = None  # press / focus: the target's name; type: the field; choose: the control
    index: int | None = None  # press_item: 1-based, negative from the end
    extreme: str | None = None
    text: str | None = None  # type: the text; choose: the value; set: on | off; tab: next | previous | ...
    direction: str | None = None
    amount: str | None = None
    pick: bool = False  # press: said "select / choose / pick X" (a dropdown's value when nothing is named X)
    correction: bool = False  # Release 2: "no, ..." / "instead, ...": it replaces the last target
    parts: tuple[str, ...] = ()  # fill: "<field> <value>" parts in the order said (hc.cu.form_fill)


def corrected(said: str) -> tuple[bool, str]:
    """(whether `said` corrects the last target, the words left once the correction words are off)."""
    t = " ".join(said.strip().split()).rstrip(".!?")
    fixed = False
    for _ in range(3):
        cut = CORRECTION.sub("", t, count=1)
        cut = CORRECTION_TAIL.sub("", cut).strip()
        if cut == t:
            break
        fixed, t = True, cut
    return fixed, t


def _clean(said: str) -> str:
    t = " ".join(said.strip().split())
    t = t.rstrip(".!?").strip()
    low = t.casefold()
    for _ in range(3):
        low = POLITE.sub("", low).strip()
    return low


def heard(said: str) -> Reflex | None:
    """The reflex for one simple command, or None (the planner's)."""
    if not said or len(said) > 200:
        return None
    fixed, rest = corrected(said)
    if fixed:
        got = _heard(rest) if rest else None
        return replace(got, correction=True) if got is not None else None
    return _heard(said)


def _heard(said: str) -> Reflex | None:
    raw = " ".join(said.strip().split()).rstrip(".!?")
    t = _clean(said)
    if t and (filled := _fill(raw, t)) is not None:
        return filled
    if t and (path := _menu(raw, t)) is not None:
        return path
    if t and (moved := _motion(raw, t)) is not None:  # R3: hover menus, drags, sliders
        return moved
    if not t or COMPOUND.search(t):
        return None
    if m := re.fullmatch(r"(?:type|enter|write) (.+?)(?: (?:in|into) (?:the )?(.+?)(?: field| box)?)?", t):
        typed = _original(raw, m.group(1))
        return Reflex("type", name=m.group(2), text=typed)
    if re.fullmatch(r"(?:go )?back|go to the previous page|previous page", t):
        return Reflex("back")
    if re.fullmatch(r"(?:go )?forward|next page", t):
        return Reflex("forward")
    if m := re.fullmatch(r"(?:go to |switch to )?(?:the )?(next|previous|prev|last) tab", t):
        return Reflex("tab", text={"prev": "previous", "last": "previous"}.get(m.group(1), m.group(1)))
    if re.fullmatch(r"close (?:this |the )?tab", t):
        return Reflex("tab", text="close")
    if m := re.fullmatch(r"scroll(?: (up|down|left|right))?(?: (a bit|a little|a lot|more|to the top|to the "
                         r"bottom|to top|to bottom))?", t):  # fmt: skip
        return Reflex("scroll", direction=m.group(1) or ("up" if "top" in (m.group(2) or "") else "down"),
                      amount=m.group(2))  # fmt: skip
    if m := re.fullmatch(r"page (up|down)", t):
        return Reflex("scroll", direction=m.group(1), amount="page")
    ords = "|".join(sorted((re.escape(k) for k in ORDINALS), key=len, reverse=True))
    lead = rf"(?:(?:{VERBS}) )?(?:on )?(?:the )?"
    tail = rf"(?: (?:{NOUNS}))?(?: (?:in|on|from) the (?:list|page|results))?"
    if m := re.fullmatch(rf"{lead}({ords}){tail}", t):
        return Reflex("press_item", index=ORDINALS[m.group(1)])
    if m := re.fullmatch(rf"{lead}(?:{NOUNS}|number|#) ?(\d{{1,2}})", t):
        return Reflex("press_item", index=int(m.group(1)))
    exts = "|".join(sorted((re.escape(k) for k in EXTREMES), key=len, reverse=True))
    if m := re.fullmatch(rf"{lead}({exts})(?: [\w-]+){{0,2}}", t):
        return Reflex("extreme", extreme=EXTREMES[m.group(1)])
    if re.fullmatch(rf"(?:{VERBS}) (?:on )?(?:that|it|this)(?: one)?", t):
        return Reflex("that")
    if m := re.fullmatch(FOCUS, t):
        return Reflex("focus", name=m.group(1))
    if m := re.fullmatch(CHOOSE, t):
        return Reflex("choose", name=m.group(2), text=_original(raw, m.group(1)))
    if m := re.fullmatch(SET_TO, t):
        return Reflex("choose", name=m.group(1), text=_original(raw, m.group(2)))
    for words, state in ((SET_OFF, "off"), (SET_ON, "on")):
        if m := re.fullmatch(rf"(?:{words}) (?:the )?(.+?){STATE_WORDS}", t):
            return Reflex("set", name=_original(raw, m.group(1)), text=state)
        if m := re.fullmatch(rf"(?:turn|switch|toggle) (?:the )?(.+?){STATE_WORDS} {state}", t):
            return Reflex("set", name=_original(raw, m.group(1)), text=state)
    if m := re.fullmatch(rf"(?:{PRESS_VERBS}) (?:on )?(?:the )?(.+?){ROLE_WORDS}", t):
        name = m.group(1)
        if len(name.split()) <= NAME_WORDS and name not in ("it", "that", "this"):
            picked = re.match(rf"(?:{PICK_VERBS}) ", t) is not None
            return Reflex("press", name=_original(raw, name), pick=picked)
    return None


MENU_SPLIT: Final = re.compile(r"\s*(?:>|\u2192|->|\u203a)\s*")  # >, an arrow, a single angle quote
MENU_IN: Final = re.compile(rf"(?:{PRESS_VERBS}) (?:on )?(?:the )?(.+?) (?:from|in|under|on) (?:the )?"
                            r"(.+?) menu")  # fmt: skip
MENU_LEAD: Final = re.compile(rf"^(?:(?:{PRESS_VERBS}) (?:on )?)?(?:the )?")


def _menu(raw: str, t: str) -> Reflex | None:
    """v1.29 menu commands: "click File > New", "File > Open Recent > Clear Menu" (2-4 parts of at most 6
    words each) and "choose New from the File menu": the parts from the menu down, in the user's casing."""
    if m := re.fullmatch(MENU_IN, t):
        return Reflex("menu", parts=(_original(raw, m.group(2)), _original(raw, m.group(1))))
    if not MENU_SPLIT.search(t) or re.match(r"(?:type|enter|write|search|find|go to|open|say) ", t):
        return None
    parts = [p.strip() for p in MENU_SPLIT.split(MENU_LEAD.sub("", t, count=1))]
    if not 2 <= len(parts) <= 4 or any(not p or len(p.split()) > 6 for p in parts):
        return None
    return Reflex("menu", parts=tuple(_original(raw, p) for p in parts))


# Release 3 (plan § 5 R3.3): "open the Products menu and click Pricing" (a hover menu: the trigger, then the
# item), "hover over Products", "drag Alpha onto Delta" (never "move": "move the meeting to Friday" is the
# planner's), "set the volume to 30%" / "volume to 30%" (a slider, or any control set to that value)
MENU: Final = re.compile(r"(?:open|hover over|hover on|go to|point at) (?:the )?(.+?) menu,? "
                         r"(?:and |then |and then )?(?:click|press|select|choose|pick|tap)(?: on)? "
                         r"(?:the )?(.+?)(?: item| link| option| button)?")  # fmt: skip
HOVER: Final = re.compile(r"(?:hover|mouse) (?:over|on) (?:the )?(.+?)(?: menu| button| link| icon)?")
DRAG: Final = re.compile(r"(?:drag|drag and drop) (?:the )?(.+?) (?:onto|on to|into|to|over|on|on top of|"
                         r"below|under|above|before|after|next to) (?:the )?(.+?)")  # fmt: skip
SLIDER_VALUE: Final = r"(\d{1,7}(?:\.\d{1,3})?(?: ?%| percent)?|min|minimum|max|maximum)"
SLIDE: Final = re.compile(rf"(?:(?:set|turn|put|slide|move|change|drag) )?(?:the )?(.+?)"
                          rf"(?: slider| bar| level)? (?:to|at) {SLIDER_VALUE}")  # fmt: skip


def _motion(raw: str, t: str) -> Reflex | None:
    """A hover menu ("hover_menu"), a hover, a drag or a slider value; None for anything else."""
    if m := MENU.fullmatch(t):
        return Reflex("hover_menu", name=_original(raw, m.group(1)), text=_original(raw, m.group(2)))
    if COMPOUND.search(t):
        return None
    if m := HOVER.fullmatch(t):
        return Reflex("hover", name=_original(raw, m.group(1)))
    if t.startswith("drag ") and (m := DRAG.fullmatch(t)):
        if m.group(2).split()[0] in ("top", "bottom", "the"):  # "move it to the top": a scroll, never a drag
            return None
        return Reflex("drag", name=_original(raw, m.group(1)), text=_original(raw, m.group(2)))
    if (m := SLIDE.fullmatch(t)) and len(m.group(1).split()) <= 4 and not m.group(1).startswith(("go", "it")):
        return Reflex("choose", name=_original(raw, m.group(1)), text=m.group(2).replace(" percent", "%"))
    return None


FILL: Final = re.compile(
    r"(?:fill|fill in|fill out|complete)(?: (?:in|out))?(?: the| this| my)?(?:(?: [a-z-]+){0,3} form)?"
    r"(?: with)?:? "
)  # "fill in this flight form: ..." (a form named by up to three words)
SENTENCE: Final = re.compile(r"(?<=[^\s.])[.!?]\s+")
NOT_PART: Final = re.compile(r"(?:don'?t|do not|never|but don'?t|no need)\b", re.IGNORECASE)
FILL_SPLIT: Final = re.compile(r"\s*[,;]\s*(?:and\s+)?|\s+and\s+")
FILL_PARTS: Final = 12


def _fill(raw: str, t: str) -> Reflex | None:
    """ "fill first name Anas, last name Khan, gender male": the parts in order (each "<field> <value>")."""
    m = FILL.match(t)
    if m is None:
        return None
    rest = _original(raw, t[m.end() :])
    # later sentences that say what not to do ("Don't search yet") are no parts (nothing is submitted anyway)
    rest = ", ".join(x for x in SENTENCE.split(rest) if x.strip() and not NOT_PART.match(x.strip()))
    parts = tuple(p.strip() for p in FILL_SPLIT.split(rest) if p.strip())
    if not parts or len(parts) > FILL_PARTS or any(len(p.split()) < 2 for p in parts):
        return None
    return Reflex("fill", parts=parts)


def _original(raw: str, low: str) -> str:
    """The user's own casing for a captured part (matching is case-free anyway; typed text keeps it)."""
    at = raw.casefold().rfind(low)
    return raw[at : at + len(low)] if at >= 0 else low


@dataclass(frozen=True, slots=True)
class Scored:
    element: MapElement
    score: float
    how: str  # exact | starts | contains | close


@dataclass(frozen=True, slots=True)
class Match:
    winner: MapElement | None
    candidates: tuple[Scored, ...]  # best first, at most 12
    reason: str


def score(name: str, label: str) -> tuple[float, str] | None:
    q, n = norm(name), norm(label)
    if not q or not n:
        return None
    if n == q:
        return 1.0, "exact"
    if n.startswith(q + " ") or n.startswith(q):
        return (0.85 if n.startswith(q + " ") else 0.8), "starts"
    if re.search(rf"(?:^|\s){re.escape(q)}(?:\s|$)", n) or (len(q) >= 4 and q in n):
        return 0.7, "contains"
    ratio = SequenceMatcher(None, q, n).ratio()
    if ratio >= CLOSE:
        return 0.5 + (ratio - CLOSE), "close"
    return None


def pressable(e: MapElement) -> bool:
    return e.press and e.role not in FIELDS and not e.sensitive


def typeable(e: MapElement) -> bool:
    return e.role in FIELDS and not e.sensitive


def shown(e: MapElement, view: MapView | None) -> bool:
    """Whether the element's centre is inside the visible part (unknown view: assumed visible). Chromium
    reports an off-screen element's frame clipped to the visible edge, zero high or wide: never shown."""
    if view is None or e.menu:  # v1.29: a menu command is pressed through accessibility, closed or not
        return True
    if e.w <= 0 or e.h <= 0:
        return False
    cx, cy = e.x + e.w / 2, e.y + e.h / 2
    return view.x <= cx <= view.x + view.w and view.y <= cy <= view.y + view.h


def match(name: str, elements: Sequence[MapElement], *, fields: bool = False, view: MapView | None = None,
          accept: Callable[[MapElement], bool] | None = None) -> Match:  # fmt: skip
    """The element `name` names among the map's enabled elements (fields for focus / type; `accept`: only
    those, e.g. the checkboxes for a `set`)."""
    ok = accept or (typeable if fields else pressable)
    pool = [e for e in elements if ok(e) and e.enabled and e.label]
    scored = [Scored(e, s, how) for e in pool if (got := score(name, e.label or "")) for s, how in [got]]
    # outside the visible part only an exact name counts (a deep search also hits references and footers)
    scored = [s for s in scored if s.how == "exact" or shown(s.element, view)]
    scored.sort(key=lambda s: (-s.score, not shown(s.element, view)))
    top = tuple(scored[:TOP])
    if not top:
        disabled = [e for e in elements if ok(e) and not e.enabled and e.label and score(name, e.label)]
        return Match(None, (), "disabled" if disabled else "no element has that name")
    if len(top) == 1 or top[0].score - top[1].score >= GAP:
        return Match(top[0].element, top, f"one {top[0].how} match")
    best = [s for s in top if top[0].score - s.score < GAP]
    window = [s for s in best if not s.element.menu]
    if len(window) == 1 and len(best) > 1:  # v1.29: a control in the window beats a menu command as good
        return Match(window[0].element, top, f"one {window[0].how} match in the window")
    visible = [s for s in best if shown(s.element, view)]
    if view is not None and len(visible) == 1 and len(best) > 1 and best[0].how == "exact":
        return Match(visible[0].element, top, "one visible exact match")
    return Match(None, top, "several elements match")


def item_index(index: int, count: int) -> int | None:
    """A 1-based or from-the-end index as a 0-based position, or None when out of range."""
    i = index - 1 if index > 0 else count + index
    return i if 0 <= i < count else None

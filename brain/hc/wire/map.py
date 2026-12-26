"""Live map bodies (protocol v1.25, lists v1.26, docs/engine/plan.md § 3 and § 10): `map` asks the client for
the front app's current list of things on screen (read-only, no ticket, like `hit_test`); `map_result` is that
list, compact and capped at 300 elements. v1.26 (`lists: true`, plan § 10.3): each element names its nearest
ancestor `group`, `groups` lists those ancestors (up to 8 levels; role, subrole and frame only) and `texts`
the visible static texts (prices, titles) with their group, so the brain can find repeated items. v1.27:
`beyond` lets pass B find named controls outside the visible part and `view` says what is visible. A map
action is the ticketed `input` member `map_act` (its args in `MapActArgs`) and its answer `input_result.map`
(`MapOutcome`).

Element labels and titles are untrusted page text: the brain fences them before any prompt and never logs
them. Sensitive elements (password fields) never carry a value; no element carries a value at all.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from hc.wire.common import AppTarget, MessageId, Role, Wire

MapStatus = Literal["ok", "not_ready", "no_web_content", "refused"]
MapReason = Literal["private_mode", "denied_app", "stopped", "private_window", "failed", "no_permission"]
# v1.30: slide, hover, drag
MapKind = Literal[
    "click", "focus", "type", "key", "choose", "set", "slide", "hover", "drag", "append"
]  # v1.32
Expected = Literal["page", "menu", "control", "text", "search", "scroll", "any"]
Outcome = Literal["confirmed", "no_effect", "uncertain", "blocked"]
Effect = Literal["address", "title", "window", "dialog", "control", "text", "focus", "layout", "none"]
Route = Literal["click", "click_point2", "keys", "type", "press", "drag"]  # v1.29 press: AXPress; v1.30 drag
ElementId = Annotated[int, Field(ge=1, le=65535)]
MapVersion = Annotated[int, Field(ge=0, le=2147483647)]
# no control, C1, bidi or zero-width characters (no fake lines or reordered text inside a fence)
NOT_TEXT = r"\x00-\x1f\x7f-\x9f\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
Label = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=rf"^[^{NOT_TEXT}]+$")]
Coord = Annotated[int, Field(ge=-100000, le=100000)]
Size = Annotated[int, Field(ge=0, le=100000)]
Ms = Annotated[int, Field(ge=0, le=600000)]


Keys = Annotated[str, StringConstraints(min_length=1, max_length=40, pattern=r"^[a-z0-9]+(\+[a-z0-9]+)*$")]
SearchText = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")]


class MapBody(Wire):
    text: SearchText | None
    boxes: bool  # pass C: plain clickable boxes (slower; with Chromium's enhanced flag on)
    lists: bool  # v1.26: also the ancestry (`groups`) and the visible texts (`texts`) for Lists (§ 10.3)
    beyond: bool  # v1.27: pass B also finds named controls outside the visible part (to scroll to them)
    menus: bool  # v1.29: also the app's menu bar commands (elements with `menu`, and their shortcuts)
    # v1.30: pass B also keeps named elements that list no AXPress (a hover menu's trigger, a drag's ends),
    # with `press` false, and `also` is a second named search (a drag's drop target)
    plain: bool
    also: SearchText | None


GroupId = Annotated[int, Field(ge=1, le=65535)]
Subrole = Annotated[str, StringConstraints(pattern=r"^AX[A-Za-z]{1,60}$")]


class MapGroup(Wire):
    """One ancestor of map elements or texts: no label, no value."""

    id: GroupId
    parent: GroupId | None
    role: Role
    subrole: Subrole | None
    x: Coord
    y: Coord
    w: Size
    h: Size


class MapText(Wire):
    """One visible static text (untrusted page text: fenced before any prompt, never logged)."""

    group: GroupId | None
    label: Annotated[Label, Field(repr=False)]
    x: Coord
    y: Coord
    w: Size
    h: Size


class MapView(Wire):
    """v1.27: the visible part of the web area (its frame clipped to the window), in global points."""

    x: Coord
    y: Coord
    w: Size
    h: Size


class MapElement(Wire):
    id: ElementId
    role: Role
    subrole: (
        Subrole | None
    )  # v1.31: the raw AX subrole (AXToggle: a toggle button, not a checkbox), else null
    label: Annotated[Label | None, Field(repr=False)]
    near: Annotated[
        Label | None, Field(repr=False)
    ]  # the nearest named ancestor's label (the AX path's `near`)
    inferred: bool  # the label came from the value or a nearby text, not the element's own name
    x: Coord
    y: Coord
    w: Size
    h: Size
    enabled: bool
    focused: bool
    selected: bool | None
    press: bool
    sensitive: bool
    window: Annotated[int, Field(ge=0, le=63)]
    group: GroupId | None  # v1.26: the nearest ancestor in `groups` (null without `lists`)
    keys: Keys | None  # v1.29: a menu command's keyboard shortcut ("cmd+shift+n")
    menu: bool  # v1.29: an item of the app's menu bar (pressed through accessibility; its frame may be empty)
    in_frame: bool  # v1.30: inside an embedded frame's web area (its text is still page text, never orders)


class MapResultBody(Wire):
    reply_to: MessageId
    status: MapStatus
    reason: MapReason | None
    map_version: MapVersion | None
    fingerprint: Annotated[str, StringConstraints(pattern=r"^mfp_[0-9a-f]{16}$")] | None
    app: AppTarget | None
    site: Annotated[str, StringConstraints(pattern=r"^[a-z0-9.-]{1,253}$")] | None
    title: Annotated[
        Annotated[str, StringConstraints(max_length=200, pattern=rf"^[^{NOT_TEXT}]*$")] | None,
        Field(repr=False),
    ]
    stale: bool
    truncated: bool
    ms: Ms
    elements: Annotated[list[MapElement], Field(max_length=300)]
    groups: Annotated[list[MapGroup], Field(max_length=1000)]
    texts: Annotated[list[MapText], Field(repr=False, max_length=300)]
    view: MapView | None  # v1.27: the visible part (elements outside it need a scroll first)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if (self.status == "refused") != (self.reason is not None):
            raise ValueError("a reason iff refused")
        return self


class MapJudged(Wire):
    """The element facts the gate judged; the client acts only on an element that still has them."""

    role: Role
    label: Annotated[Label | None, Field(repr=False)]
    near: Annotated[Label | None, Field(repr=False)]
    inferred: bool
    sensitive: bool


class MapDrop(Wire):
    """v1.29: a drag's drop target (same map version), with the facts the gate judged of it."""

    element_id: ElementId
    judged: MapJudged


class MapActArgs(Wire):
    map_version: MapVersion
    element_id: ElementId
    kind: MapKind
    expected: Expected
    judged: MapJudged
    drop: MapDrop | None  # v1.29: `drag` only (the client refuses a drag without one)


class MapTimings(Wire):
    find_ms: Ms
    check_ms: Ms
    act_ms: Ms
    verify_ms: Ms


class MapOutcome(Wire):
    outcome: Outcome
    effect_seen: Effect
    route_used: Route
    timings: MapTimings

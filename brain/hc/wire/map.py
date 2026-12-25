"""Live map bodies (protocol v1.25, docs/engine/plan.md § 3 and § 10): `map` asks the client for the front
app's current list of things on screen (read-only, no ticket, like `hit_test`); `map_result` is that list,
compact and capped at 300 elements. A map action is the ticketed `input` member `map_act` (its args in
`MapActArgs`) and its answer `input_result.map` (`MapOutcome`).

Element labels and titles are untrusted page text: the brain fences them before any prompt and never logs
them. Sensitive elements (password fields) never carry a value; no element carries a value at all.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from hc.wire.common import AppTarget, MessageId, Role, Wire

MapStatus = Literal["ok", "not_ready", "no_web_content", "refused"]
MapReason = Literal["private_mode", "denied_app", "stopped", "private_window", "failed", "no_permission"]
MapKind = Literal["click", "focus", "type", "key"]
Expected = Literal["page", "menu", "control", "text", "search", "scroll", "any"]
Outcome = Literal["confirmed", "no_effect", "uncertain", "blocked"]
Effect = Literal["address", "title", "window", "dialog", "control", "text", "focus", "layout", "none"]
Route = Literal["click", "click_point2", "keys", "type"]
ElementId = Annotated[int, Field(ge=1, le=65535)]
MapVersion = Annotated[int, Field(ge=0, le=2147483647)]
# no control, C1, bidi or zero-width characters (no fake lines or reordered text inside a fence)
NOT_TEXT = r"\x00-\x1f\x7f-\x9f\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
Label = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=rf"^[^{NOT_TEXT}]+$")]
Coord = Annotated[int, Field(ge=-100000, le=100000)]
Size = Annotated[int, Field(ge=0, le=100000)]
Ms = Annotated[int, Field(ge=0, le=600000)]


SearchText = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")]


class MapBody(Wire):
    text: SearchText | None
    boxes: bool  # pass C: plain clickable boxes (slower; with Chromium's enhanced flag on)


class MapElement(Wire):
    id: ElementId
    role: Role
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


class MapActArgs(Wire):
    map_version: MapVersion
    element_id: ElementId
    kind: MapKind
    expected: Expected
    judged: MapJudged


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

"""Observation bodies: what the client sees in the target app (plan.md sections 3 and 4.1)."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StringConstraints, model_validator

from hc.wire.common import (
    AppRef,
    AppTarget,
    BundleId,
    Count,
    ElementRef,
    Fingerprint,
    Label,
    Name,
    Rect,
    Role,
    Unique,
    Wire,
)

Flag = Literal["enabled", "focused", "editable", "selected", "expanded", "offscreen"]
# F137: the element's nearest modal container, from the client walk (ADR 0025). "none" only under a verified
# standard window with no sheet, popover or web dialog above it.
Container = Literal["none", "sheet", "dialog", "popover"]
# F179 (protocol v1.2): the target app's own UI language as the client resolved it, or null when unknown.
# Loose on purpose (bounded, no control characters); hc.core.language decides what the gate may use.
AppLanguage = Annotated[str, StringConstraints(max_length=64, pattern=r"^[^\x00-\x1f\x7f]*$")]


class ObserveBody(Wire):
    app: AppTarget
    budget_ms: Annotated[int, Field(ge=1, le=5000)]
    private_app: BundleId | None
    find: Annotated[str, StringConstraints(max_length=200)] | None
    # F051 (protocol v1.4): a step observe (true) leaves the client's act records of the turn's observation
    # (frontmost app, window bounds, verified launch) as they are; the turn's own observe sends false.
    step: bool


class Window(Wire):
    title: Name | None
    frame: Rect


class Element(Wire):
    ref: ElementRef
    role: Role
    label: Label | None
    value: Label | None
    near: Label | None
    frame: Rect
    flags: Annotated[list[Flag], Unique]
    fingerprint: Fingerprint
    secure: bool
    container: Container
    # F186 (protocol v1.9): the raw AX subrole when it is a valid role string, else null; whether the element
    # is under an AXWebArea (null: the walk couldn't verify an ancestor's role). Neither is a fingerprint
    # input or rendered; only hc.safety.search_return decides on them.
    subrole: Role | None
    in_web: StrictBool | None
    # F186 Rev 3: the row's root window has a default button (true: Return fires it before the focused field
    # sees the key), none (false), or the walk couldn't tell (null).
    window_default_button: StrictBool | None
    # return-smart (protocol v1.14, ADR 0072): Return-structure facts, none rendered or a fingerprint input;
    # only hc.safety.search_return decides on them. `in_search`: under an ARIA search landmark
    # (AXLandmarkSearch); `in_toolbar`: under an AXToolbar; `autocomplete`: a text row whose AX says it
    # autocompletes (AXAutocompleteValue list/both/inline, or AXHasPopup with an AXPopupValue of listbox).
    # Null: the walk couldn't tell (fail closed: no structural search).
    in_search: StrictBool | None
    in_toolbar: StrictBool | None
    autocomplete: StrictBool | None

    @model_validator(mode="after")
    def _secure_has_no_value(self) -> Self:
        if self.secure and self.value is not None:
            raise ValueError("secure elements never carry a value")
        return self


class ObservationBody(Wire):
    gen: Count
    app: AppRef
    window: Window | None
    reach: Literal["ok", "off_space", "minimized", "fullscreen", "off_stage", "not_running"]
    capability: Literal["ax_rich", "ax_partial", "opaque"]
    elements: Annotated[list[Element], Field(max_length=400)]
    truncated: bool
    walk_us: Count
    app_language: AppLanguage | None

    @model_validator(mode="after")
    def _reach_rules(self) -> Self:
        if self.reach != "ok" and self.elements:
            raise ValueError("elements must be empty unless reach is ok")
        if self.reach == "not_running" and self.app.pid is not None:
            raise ValueError("pid must be null when the app is not running")
        return self

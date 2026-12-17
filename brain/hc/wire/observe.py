"""Observation bodies: what the client sees in the target app (plan.md sections 3 and 4.1)."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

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


class ObserveBody(Wire):
    app: AppTarget
    budget_ms: Annotated[int, Field(ge=1, le=5000)]
    private_app: BundleId | None
    find: Annotated[str, StringConstraints(max_length=200)] | None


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

    @model_validator(mode="after")
    def _reach_rules(self) -> Self:
        if self.reach != "ok" and self.elements:
            raise ValueError("elements must be empty unless reach is ok")
        if self.reach == "not_running" and self.app.pid is not None:
            raise ValueError("pid must be null when the app is not running")
        return self

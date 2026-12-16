"""User-facing bodies: overlay, confirmations, focus and user activity (plan.md sections 3, 5.4, 6)."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from hc.wire.common import ActionId, BundleId, Colour, ConfirmId, Label, Name, Point, ShortText, Wire


class OverlayBody(Wire):
    """Full overlay state for one agent: null cursor hides it, null notice clears it."""

    cursor: Point | None
    notice: ShortText | None
    colour: Colour
    avatar: Annotated[str, StringConstraints(max_length=64)] | None


class ConfirmShowBody(Wire):
    confirm_id: ConfirmId
    action_id: ActionId
    tier: Literal["must", "heads_up"]
    agent_name: Name
    app_name: Name
    target_label: ShortText | None
    text: Label | None
    countdown_ms: Annotated[int, Field(ge=1, le=120000)] | None
    timeout_ms: Annotated[int, Field(ge=1, le=120000)]

    @model_validator(mode="after")
    def _countdown_only_for_heads_up(self) -> Self:
        if (self.tier == "heads_up") != (self.countdown_ms is not None):
            raise ValueError("heads_up confirmations have a countdown, must confirmations never do")
        return self


class ConfirmReplyBody(Wire):
    """`expired` is interpreted by the brain from the tier it holds, never by the client."""

    confirm_id: ConfirmId
    answer: Literal["yes", "no", "now", "cancel", "expired"]


class FocusChangedBody(Wire):
    from_bundle_id: BundleId | None
    to_bundle_id: BundleId


class UserActivityBody(Wire):
    bundle_id: BundleId
    kind: Literal["key", "mouse"]

"""Session-level bodies: handshake, heartbeat, arming, stop, transcript (plan.md section 3)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from hc.wire.common import (
    Count,
    ErrorText,
    LongText,
    MessageId,
    SecretHex64,
    Unique,
    UtteranceId,
    Version,
    Wire,
)

TypeName = Literal[
    "hello", "hello_ok", "hello_err", "observe", "observation", "act", "act_result", "bring_forward",
    "bring_forward_done", "bring_back", "bring_back_done", "arm", "disarm", "arm_result", "stop", "stopped",
    "focus_changed", "user_activity", "overlay", "confirm_show", "confirm_reply", "transcript", "heartbeat",
]  # fmt: skip
Permission = Literal["granted", "denied", "not_determined"]
Capability = Literal["ax", "image", "input", "stop_tap", "overlay", "on_device_stt", "test_harness"]
Minor = Annotated[int, Field(ge=0, le=2147483647)]


class Permissions(Wire):
    accessibility: Permission
    screen_recording: Permission
    input_monitoring: Permission
    microphone: Permission


class HelloBody(Wire):
    """Client -> brain. Carries the session token: never log it."""

    token: SecretHex64
    client_version: Version
    minor: Minor
    types: Annotated[list[TypeName], Field(min_length=1), Unique]
    permissions: Permissions
    capabilities: Annotated[list[Capability], Unique]


class HelloOkBody(Wire):
    """Brain -> client. Carries the gate ticket key: never log it."""

    brain_version: Version
    minor: Minor
    types: Annotated[list[TypeName], Field(min_length=1), Unique]
    ticket_key: SecretHex64


class HelloErrBody(Wire):
    code: Literal["version_mismatch", "bad_token", "malformed", "internal", "test_client"]
    message: ErrorText


class HeartbeatBody(Wire):
    seq: Count
    tap: Literal["ok", "unhealthy", "absent"] | None


class ArmBody(Wire):
    pass


DisarmReason = Literal["user", "stop", "quit", "error"]
# Why the client refused to arm (F136): a closed enum, never free text; the brain prints its own wording.
ArmRefusal = Literal["stop_tap_unhealthy", "secure_input", "stopped", "not_trusted", "unavailable"]


class DisarmBody(Wire):
    reason: DisarmReason


class ArmResultBody(Wire):
    """Client -> brain answer to `arm` (F136): `reply_to` is the arm's envelope id; a reason iff refused."""

    reply_to: MessageId
    status: Literal["armed", "refused"]
    reason: ArmRefusal | None

    @model_validator(mode="after")
    def _reason_only_when_refused(self) -> Self:
        if (self.status == "refused") != (self.reason is not None):
            raise ValueError("reason is required when refused and only then")
        return self


class StopBody(Wire):
    source: Literal["gesture", "button", "signal", "peer_lost", "permission_lost"]


class StoppedBody(Wire):
    cancelled: Count


class TranscriptBody(Wire):
    utterance_id: UtteranceId
    is_final: bool
    text: LongText
    confidence_pct: Annotated[int, Field(ge=0, le=100)] | None
    audio_end_us: Count

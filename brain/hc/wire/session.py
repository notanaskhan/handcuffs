"""Session-level bodies: handshake, heartbeat, arming, stop, transcript (plan.md section 3)."""

from typing import Annotated, Literal

from pydantic import Field

from hc.wire.common import Count, ErrorText, LongText, SecretHex64, Unique, UtteranceId, Version, Wire

TypeName = Literal[
    "hello", "hello_ok", "hello_err", "observe", "observation", "act", "act_result", "bring_forward",
    "bring_forward_done", "arm", "disarm", "stop", "stopped", "focus_changed", "user_activity", "overlay",
    "confirm_show", "confirm_reply", "transcript", "heartbeat",
]  # fmt: skip
Permission = Literal["granted", "denied", "not_determined"]
Capability = Literal["ax", "image", "input", "stop_tap", "overlay", "on_device_stt"]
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
    code: Literal["version_mismatch", "bad_token", "malformed", "internal"]
    message: ErrorText


class HeartbeatBody(Wire):
    seq: Count
    tap: Literal["ok", "unhealthy", "absent"] | None


class ArmBody(Wire):
    pass


class DisarmBody(Wire):
    reason: Literal["user", "stop", "quit", "error"]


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

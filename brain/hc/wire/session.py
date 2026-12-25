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
    "focus_changed", "user_activity", "overlay", "confirm_show", "confirm_reply", "listen", "listen_status",
    "transcript", "audio_begin", "audio_frame", "audio_end", "heartbeat", "task_cancel", "task_cancelled",
    "apps", "apps_result",
    "screen", "screen_result", "hit_test", "hit_result", "input", "input_result",  # vision-core v1.15
    "map", "map_result",  # live map v1.25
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


ListenOp = Literal["start", "end", "cancel"]
# F102 (v1.7, ADR 0043): `max_duration` and `finishing` are not terminal; a final transcript still follows.
ListenState = Literal[
    "listening", "finishing", "max_duration", "finished", "cancelled", "stopped", "timed_out",
    "speech_failed", "audio_failed", "refused",
]  # fmt: skip
EchoMode = Literal["cancelled", "raw"]  # ADR 0083: voice processing on, or the raw microphone
ListenRefusal = Literal[
    "stopped", "private_mode_invalid", "busy", "microphone_denied", "microphone_not_determined",
    "stt_assets_not_installed", "stt_assets_downloading", "stt_locale_unsupported", "stt_device_unsupported",
    "speech_failed", "audio_failed",
]  # fmt: skip


class ListenBody(Wire):
    """Brain -> client (F102): start, end or cancel the push-to-talk utterance with this (app-minted) id."""

    utterance_id: UtteranceId
    op: ListenOp
    stream: bool  # ADR 0088 (v1.23): stream this utterance's audio for cloud speech


class ListenStatusBody(Wire):
    """Client -> brain (F102): where the utterance is; a closed reason iff refused, never text."""

    utterance_id: UtteranceId
    state: ListenState
    reason: ListenRefusal | None
    echo: EchoMode | None  # ADR 0083 (v1.20): the mic's echo cancellation, or null when not said

    @model_validator(mode="after")
    def _reason_only_when_refused(self) -> Self:
        if (self.state == "refused") != (self.reason is not None):
            raise ValueError("reason is required when refused and only then")
        return self


class TranscriptBody(Wire):
    utterance_id: UtteranceId
    is_final: bool
    text: LongText
    confidence_pct: Annotated[int, Field(ge=0, le=100)] | None
    audio_end_us: Count

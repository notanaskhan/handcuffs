"""Wire codec: one strict model per message type, parse with duplicate-key rejection, canonical dump."""

import json
from typing import Annotated, Any, ClassVar, Literal, Self

from pydantic import ConfigDict, Field, TypeAdapter, model_validator

from hc.core.canonical import canonical_bytes
from hc.wire.act import (
    ActBody,
    ActResultBody,
    BringBackBody,
    BringBackDoneBody,
    BringForwardBody,
    BringForwardDoneBody,
    TaskCancelBody,
    TaskCancelledBody,
)
from hc.wire.apps import AppsBody, AppsResultBody
from hc.wire.audio import AudioBeginBody, AudioEndBody, AudioFrameBody
from hc.wire.common import SESSION_AGENT, AgentId, Count, MessageId, ProtocolMajor, Wire
from hc.wire.cu import (
    HitResultBody,
    HitTestBody,
    InputBody,
    InputResultBody,
    ScreenBody,
    ScreenResultBody,
)
from hc.wire.map import MapBody, MapResultBody
from hc.wire.observe import ObservationBody, ObserveBody
from hc.wire.session import (
    ArmBody,
    ArmResultBody,
    DisarmBody,
    HeartbeatBody,
    HelloBody,
    HelloErrBody,
    HelloOkBody,
    ListenBody,
    ListenStatusBody,
    StopBody,
    StoppedBody,
    TranscriptBody,
)
from hc.wire.ui import ConfirmReplyBody, ConfirmShowBody, FocusChangedBody, OverlayBody, UserActivityBody

Scope = Literal["agent", "session", "any"]


class Envelope(Wire):
    """Fields every message carries (protocol/schema/envelope.schema.json)."""

    scope: ClassVar[Scope] = "any"

    v: ProtocolMajor
    id: MessageId
    agent: AgentId
    ts_ns: Count

    @model_validator(mode="after")
    def _agent_scope(self) -> Self:
        if self.scope == "agent" and self.agent == SESSION_AGENT:
            raise ValueError(f"{SESSION_AGENT} may not send agent-scoped messages")
        if self.scope == "session" and self.agent != SESSION_AGENT:
            raise ValueError(f"session-level messages must use {SESSION_AGENT}")
        return self


class Hello(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["hello"]
    body: HelloBody


class HelloOk(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["hello_ok"]
    body: HelloOkBody


class HelloErr(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["hello_err"]
    body: HelloErrBody


class Observe(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["observe"]
    body: ObserveBody


class Observation(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["observation"]
    body: ObservationBody


class Act(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["act"]
    body: ActBody


class ActResult(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["act_result"]
    body: ActResultBody


class BringForward(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["bring_forward"]
    body: BringForwardBody


class BringForwardDone(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["bring_forward_done"]
    body: BringForwardDoneBody


class BringBack(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["bring_back"]
    body: BringBackBody


class BringBackDone(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["bring_back_done"]
    body: BringBackDoneBody


class TaskCancel(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["task_cancel"]
    body: TaskCancelBody


class TaskCancelled(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["task_cancelled"]
    body: TaskCancelledBody


class Apps(Envelope):
    """F191 v1.12: the brain asks the client for its app catalog (agent-scoped)."""

    scope: ClassVar[Scope] = "agent"
    type: Literal["apps"]
    body: AppsBody


class AppsResult(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["apps_result"]
    body: AppsResultBody


class Screen(Envelope):
    """vision-core v1.15: one capture of the task's display (read-only, no ticket)."""

    scope: ClassVar[Scope] = "agent"
    type: Literal["screen"]
    body: ScreenBody


class ScreenResult(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["screen_result"]
    body: ScreenResultBody


class HitTest(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["hit_test"]
    body: HitTestBody


class HitResult(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["hit_result"]
    body: HitResultBody


class Input(Envelope):
    """vision-core v1.15: one gated computer-use action; built only from a GateTicket (dispatcher)."""

    scope: ClassVar[Scope] = "agent"
    type: Literal["input"]
    body: InputBody


class InputResult(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["input_result"]
    body: InputResultBody


class Map(Envelope):
    """v1.24: the live map of the front app (read-only, no ticket)."""

    scope: ClassVar[Scope] = "agent"
    type: Literal["map"]
    body: MapBody


class MapResult(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["map_result"]
    body: MapResultBody


class Arm(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["arm"]
    body: ArmBody


class Disarm(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["disarm"]
    body: DisarmBody


class ArmResult(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["arm_result"]
    body: ArmResultBody


class Stop(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["stop"]
    body: StopBody


class Stopped(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["stopped"]
    body: StoppedBody


class FocusChanged(Envelope):
    type: Literal["focus_changed"]
    body: FocusChangedBody


class UserActivity(Envelope):
    type: Literal["user_activity"]
    body: UserActivityBody


class Overlay(Envelope):
    type: Literal["overlay"]
    body: OverlayBody


class ConfirmShow(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["confirm_show"]
    body: ConfirmShowBody


class ConfirmReply(Envelope):
    scope: ClassVar[Scope] = "agent"
    type: Literal["confirm_reply"]
    body: ConfirmReplyBody


class Listen(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["listen"]
    body: ListenBody


class ListenStatus(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["listen_status"]
    body: ListenStatusBody


class Transcript(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["transcript"]
    body: TranscriptBody


class AudioBegin(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["audio_begin"]
    body: AudioBeginBody


class AudioFrame(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["audio_frame"]
    body: AudioFrameBody


class AudioEnd(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["audio_end"]
    body: AudioEndBody


class Heartbeat(Envelope):
    scope: ClassVar[Scope] = "session"
    type: Literal["heartbeat"]
    body: HeartbeatBody


Message = Annotated[
    Hello | HelloOk | HelloErr | Observe | Observation | Act | ActResult | BringForward | BringForwardDone
    | BringBack | BringBackDone
    | Arm | Disarm | ArmResult | Stop | Stopped | FocusChanged | UserActivity | Overlay | ConfirmShow
    | ConfirmReply | Listen | ListenStatus | Transcript | AudioBegin | AudioFrame | AudioEnd | Heartbeat
    | TaskCancel | TaskCancelled
    | Apps | AppsResult | Screen | ScreenResult | HitTest | HitResult | Input | InputResult | Map | MapResult,
    Field(discriminator="type"),
]  # fmt: skip
# Error text never echoes input: bodies carry the session token, the ticket key and tickets (F037 item 8).
_ADAPTER: TypeAdapter[Message] = TypeAdapter(Message, config=ConfigDict(hide_input_in_errors=True))


class WireDecodeError(ValueError):
    """The bytes are not one well-formed JSON message (bad JSON, too deep, huge integer, duplicate key)."""


class DuplicateKeyError(WireDecodeError):
    pass


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise DuplicateKeyError(f"duplicate JSON key {key!r}")
        seen[key] = value
    return seen


def parse(text: str | bytes) -> Message:
    """Parse one wire message.

    Every failure is a ValueError: WireDecodeError (incl. DuplicateKeyError) when the input is not one
    well-formed JSON object, pydantic.ValidationError when it doesn't match a v1 message. Callers reading
    from a peer (F020) can catch ValueError and stay up; hello is parsed before its token is checked.
    """
    try:
        obj = json.loads(text, object_pairs_hook=_reject_duplicates)
    except WireDecodeError:
        raise
    except (
        ValueError,
        RecursionError,
        UnicodeDecodeError,
    ) as err:  # JSONDecodeError, >4300-digit ints, nesting
        raise WireDecodeError(f"not a well-formed JSON message: {type(err).__name__}") from err
    return _ADAPTER.validate_python(obj, strict=True)


def dump(message: Message) -> str:
    """Canonical JSON (docs/sprints/F001.md): sorted keys, no spaces, UTF-8, trailing newline."""
    obj = _ADAPTER.dump_python(message, mode="json")
    return canonical_bytes(obj).decode("utf-8") + "\n"

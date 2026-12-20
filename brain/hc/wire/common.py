"""Shared wire types: strict base model, id patterns and small value objects (protocol/schema/defs).

Patterns use pydantic's Rust regex, where `$` is the true end of the string. The JSON Schemas spell the
same rule as `(?!\\n)$` because Python's `re` (used by jsonschema) lets `$` match before a final newline.
"""

from collections.abc import Hashable
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

SESSION_AGENT = "agt_session"
INT64_MAX = 9223372036854775807
INT32_MAX = 2147483647


class Wire(BaseModel):
    """Base for every wire object: strict types, no unknown fields, immutable, and error text that never
    echoes input (bodies carry the session token, the ticket key and tickets)."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)


def _id(prefix: str) -> StringConstraints:
    return StringConstraints(pattern=rf"^{prefix}_[A-Za-z0-9_-]{{1,64}}$")


def _unique[T: Hashable](items: list[T]) -> list[T]:
    if len(set(items)) != len(items):
        raise ValueError("items must be unique")
    return items


Unique = AfterValidator(_unique)


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(max_length=max_length)


MessageId = Annotated[str, StringConstraints(pattern=r"^msg_[A-Za-z0-9_-]{8,64}$")]
AgentId = Annotated[str, _id("agt")]
ActionId = Annotated[str, _id("act")]
DecisionId = Annotated[str, _id("dec")]
ConfirmId = Annotated[str, _id("cnf")]
UtteranceId = Annotated[str, _id("utt")]
Fingerprint = Annotated[str, StringConstraints(pattern=r"^fp_[0-9a-f]{16}$")]
ElementRef = Annotated[str, StringConstraints(pattern=r"^e[0-9]{1,6}$")]
Hex64 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
SecretHex64 = Annotated[Hex64, Field(repr=False)]  # tokens, ticket keys, tickets: never in repr (F037)
BundleId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9.-]{1,255}$")]
Colour = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")]
Version = Annotated[str, StringConstraints(pattern=r"^[0-9A-Za-z.+-]{1,64}$")]
Role = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{1,64}$")]
Combo = Annotated[str, StringConstraints(pattern=r"^[a-z0-9+]{1,40}$")]

ProtocolMajor = Annotated[
    int, Field(ge=1, le=1)
]  # not Literal[1]: Literal accepts True and 1.0 even in strict
Count = Annotated[int, Field(ge=0, le=INT64_MAX)]
Pid = Annotated[int, Field(ge=1, le=INT32_MAX)]
AxError = Annotated[int, Field(ge=-INT32_MAX - 1, le=INT32_MAX)]
Coord = Annotated[int, Field(ge=-1000000, le=1000000)]
Size = Annotated[int, Field(ge=0, le=1000000)]

ShortText = Annotated[str, _text(200)]
Name = Annotated[str, _text(255)]
Label = Annotated[str, _text(2000)]
LongText = Annotated[str, _text(4000)]
ErrorText = Annotated[str, _text(500)]

RefusalReason = Literal[
    "stale",
    "not_armed",
    "stopped",
    "bad_ticket",
    "secure_field",
    "unreachable",
    "focus_changed",
    "wrong_app",
    "expired",
    "replayed",
    "busy",
    "private_mode",
    "replaced",  # F185 v1.9: the task this act belonged to was replaced (task fence)
]
FailureReason = Literal["no_effect", "ax_error", "unsupported", "timeout", "mismatch", "stale"]  # F058 v1.6


TaskSeq = Annotated[int, Field(ge=1, le=2147483647)]  # F185 v1.9: a tree's task epoch


class AppTarget(Wire):
    bundle_id: BundleId
    pid: Pid | None


class AppRef(AppTarget):
    name: Name


class Point(Wire):
    x: Coord
    y: Coord


class Rect(Point):
    w: Size
    h: Size

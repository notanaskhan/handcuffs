"""Provider interface: stream a model's text for one planner turn (plan.md 2.1)."""

import hashlib
import math
from collections.abc import AsyncGenerator, Iterable
from dataclasses import dataclass
from typing import Protocol, TypeIs

from hc.core.ids import AgentId, TurnId
from hc.core.redact import scrub
from hc.core.refs import AppRef, require
from hc.telemetry.timing import PROVIDERS, check_model
from hc.telemetry.usage import Usage


def _clean(arg: object) -> str:
    """One scrubbed string per argument; a non-string argument is scrubbed as its repr."""
    if isinstance(arg, str):
        return scrub(arg)
    try:
        return scrub(repr(arg))
    except Exception:
        return "[unprintable]"


class ProviderError(Exception):
    """A provider failed. The message is always scrubbed (no keys, URLs with credentials, or control text):
    the args are scrubbed when the error is made or reassigned, and `str`/`repr` scrub again on the way
    out (F087). Scrubbing is idempotent, so the fixed messages of the adapters come out byte for byte."""

    def __init__(self, *args: object) -> None:
        super().__init__(*(_clean(arg) for arg in args))

    def __setattr__(self, name: str, value: object) -> None:
        if name == "args":
            value = tuple(_clean(arg) for arg in (value if isinstance(value, Iterable) else (value,)))
        super().__setattr__(name, value)

    def __str__(self) -> str:
        return scrub(super().__str__())

    def __repr__(self) -> str:
        return f"{type(self).__name__}({str(self)!r})"


class ProviderTimeout(ProviderError):
    """No first chunk, or no next chunk, within the allowed time."""


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGES = 4


def check_images(images: object) -> None:
    """A tuple of at most MAX_IMAGES PNG byte strings, each at most 4 MiB. Messages never echo the bytes."""
    if type(images) is not tuple:
        raise TypeError("images must be a tuple of PNG bytes")
    if len(images) > MAX_IMAGES:
        raise ValueError(f"at most {MAX_IMAGES} images per request")
    for image in images:
        if type(image) is not bytes:
            raise TypeError("each image must be bytes")
        if not image.startswith(PNG_MAGIC):
            raise ValueError("each image must be a PNG")
        if len(image) > MAX_IMAGE_BYTES:
            raise ValueError("each image must be at most 4 MiB")


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    agent: AgentId
    turn: TurnId
    app: AppRef
    model: str
    system: str
    prompt: str
    max_output_tokens: int
    images: tuple[bytes, ...] = ()

    def __post_init__(self) -> None:
        require(self.agent, AgentId, "agent")
        require(self.turn, TurnId, "turn")
        require(self.app, AppRef, "app")
        check_model(self.model)
        require(self.system, str, "system")
        require(self.prompt, str, "prompt")
        require(self.max_output_tokens, int, "max_output_tokens")
        if self.max_output_tokens < 1:
            raise ValueError("max_output_tokens must be >= 1")
        check_images(self.images)

    def __repr__(self) -> str:
        """Sizes and counts only: the system text, prompt and images can hold screen text or secrets."""
        return (f"ProviderRequest(agent={self.agent!r}, turn={self.turn!r}, app={self.app.bundle_id!r}, "
                f"model={self.model!r}, max_output_tokens={self.max_output_tokens}, "
                f"system={len(self.system)} chars, prompt={len(self.prompt)} chars, "
                f"images={len(self.images)})")  # fmt: skip


@dataclass(frozen=True, slots=True)
class Chunk:
    seq: int
    text: str
    truncated: bool = False  # set on one final empty chunk when the model hit its output token limit
    usage: Usage | None = None  # provider-reported tokens, on one final empty chunk (F116)


def valid_chunk(chunk: object) -> TypeIs[Chunk]:
    return (
        isinstance(chunk, Chunk)
        and type(chunk.seq) is int
        and chunk.seq >= 0
        and isinstance(chunk.text, str)
        and type(chunk.truncated) is bool
        and (chunk.usage is None or type(chunk.usage) is Usage)
    )


class Provider(Protocol):
    name: str

    def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]: ...


def check_provider(provider: object) -> None:
    name = getattr(provider, "name", None)
    if name not in PROVIDERS:
        raise ValueError(f"provider name must be one of {sorted(PROVIDERS)}")
    if not callable(getattr(provider, "stream", None)):
        raise TypeError("provider must have stream()")


def url_hash(base_url: str) -> str:
    """The route's host binding (F089): sha256 of the base URL, 16 hex digits. Never the URL itself."""
    return hashlib.sha256(base_url.encode("utf-8")).hexdigest()[:16]


def check_timeout(value: float, field: str) -> None:
    require(value, (int, float), field)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{field} must be a finite number > 0")

"""Provider interface: stream a model's text for one planner turn (plan.md 2.1)."""

import math
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Protocol, TypeIs

from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef, require
from hc.telemetry.timing import PROVIDERS, check_model


class ProviderError(Exception):
    """A provider failed. The message is always scrubbed (no keys, URLs with credentials, or control text)."""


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


@dataclass(frozen=True, slots=True)
class Chunk:
    seq: int
    text: str
    truncated: bool = False  # set on one final empty chunk when the model hit its output token limit


def valid_chunk(chunk: object) -> TypeIs[Chunk]:
    return (
        isinstance(chunk, Chunk)
        and type(chunk.seq) is int
        and chunk.seq >= 0
        and isinstance(chunk.text, str)
        and type(chunk.truncated) is bool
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


def check_timeout(value: float, field: str) -> None:
    require(value, (int, float), field)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{field} must be a finite number > 0")

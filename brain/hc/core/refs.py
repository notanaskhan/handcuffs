"""References to agents and apps carried by every action (CLAUDE.md: agent ids and app claims everywhere)."""

import re
from dataclasses import dataclass

from hc.core.ids import AgentId

INT32_MAX = 2147483647
NAME_MAX = 255


def require(value: object, kind: type | tuple[type, ...], field: str) -> None:
    """Exact runtime type check (bool is not accepted as int)."""
    kinds = kind if isinstance(kind, tuple) else (kind,)
    if isinstance(value, bool) and bool not in kinds:
        raise TypeError(f"{field} must be {kind}, got bool")
    if not isinstance(value, kind):
        raise TypeError(f"{field} must be {kind}, got {type(value).__name__}")


def require_name(value: object, field: str) -> None:
    require(value, str, field)
    if isinstance(value, str) and len(value) > NAME_MAX:
        raise ValueError(f"{field} longer than {NAME_MAX} characters")


@dataclass(frozen=True, slots=True, kw_only=True)
class AgentRef:
    id: AgentId
    name: str

    def __post_init__(self) -> None:
        require(self.id, AgentId, "AgentRef.id")
        require_name(self.name, "AgentRef.name")


@dataclass(frozen=True, slots=True, kw_only=True)
class AppRef:
    bundle_id: str
    pid: int | None
    name: str

    def __post_init__(self) -> None:
        require(self.bundle_id, str, "AppRef.bundle_id")
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,255}", self.bundle_id):
            raise ValueError(f"AppRef.bundle_id is not a bundle id: {self.bundle_id!r}")
        if self.pid is not None:
            require(self.pid, int, "AppRef.pid")
            if not 1 <= self.pid <= INT32_MAX:
                raise ValueError(f"AppRef.pid must be 1..{INT32_MAX} or None (not running)")
        require_name(self.name, "AppRef.name")

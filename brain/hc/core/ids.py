"""Prefixed identifiers. Shapes match the wire patterns (protocol/schema/defs), so a core id is wire-valid."""

import re
import secrets
from typing import ClassVar, Self


class PrefixedId(str):
    prefix: ClassVar[str]

    def __new__(cls, value: str) -> Self:
        if not isinstance(value, str) or not re.fullmatch(rf"{cls.prefix}_[A-Za-z0-9_-]{{1,64}}", value):
            raise ValueError(
                f"{cls.__name__} must look like {cls.prefix}_<1-64 of A-Za-z0-9_->, got {value!r}"
            )
        return super().__new__(cls, value)

    @classmethod
    def new(cls) -> Self:
        return cls(f"{cls.prefix}_{secrets.token_hex(12)}")


class AgentId(PrefixedId):
    prefix = "agt"


class TurnId(PrefixedId):
    prefix = "trn"


class ActionId(PrefixedId):
    prefix = "act"

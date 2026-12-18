"""Profile schema versions (F108). Version 1 is the Phase 1 core subset (plan.md 4.6); version 2 is the
full profile; version 3 (F053) adds the "ask before bringing apps forward" toggle and is the only one
written. `MIGRATIONS[n]` turns a version-n dict into version n + 1; each is
pure and adds only documented defaults, so every step's output validates as the next version. Loading never
rewrites a file; `store.save` writes `SCHEMA_VERSION`.
"""

from collections.abc import Callable
from typing import Any

from hc.agents import errors as e
from hc.agents import limits as lim

SCHEMA_VERSION = 3
V1_FIELDS = frozenset({"schema", "id", "name", "allowed_apps", "labels", "specialty_prompt"})
V2_FIELDS = V1_FIELDS | {"avatar", "colour", "voice", "personality", "models", "notes"}
V3_FIELDS = V2_FIELDS | {"ask_before_bring_forward"}


def v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """The Phase 1 core subset with the v2 fields added at their defaults. Unknown fields are refused."""
    if not set(data) <= V1_FIELDS:
        raise e.fail("", e.UNKNOWN)
    return {
        **data,
        "schema": 2,
        "avatar": lim.DEFAULT_AVATAR,
        "colour": lim.DEFAULT_COLOUR,
        "voice": None,
        "personality": "",
        "models": {"planner": None, "decisions": None, "stt": None},
        "notes": "",
    }


def v2_to_v3(data: dict[str, Any]) -> dict[str, Any]:
    """F053: the toggle at Q11's default, off (bring-forward is on and always disclosed)."""
    if not set(data) <= V2_FIELDS:
        raise e.fail("", e.UNKNOWN)
    return {**data, "schema": 3, "ask_before_bring_forward": False}


MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {1: v1_to_v2, 2: v2_to_v3}


def upgrade(data: dict[str, Any]) -> dict[str, Any]:
    """`data` at `SCHEMA_VERSION`. The caller has checked `schema` is an int from 1 to SCHEMA_VERSION."""
    version = data["schema"]
    while version < SCHEMA_VERSION:
        data = MIGRATIONS[version](data)
        version = data["schema"]
    return data

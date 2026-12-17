"""Shared helpers for the F108 agent profile tests: a full valid v2 profile and error checks."""

import copy
from typing import Any

import pytest

from hc.agents import ProfileError, parse_profile

AID = "agt_ada"


def full() -> dict[str, Any]:
    """A valid v2 profile with every field set (a fresh copy each call)."""
    return copy.deepcopy(
        {
            "schema": 2,
            "id": AID,
            "name": "Ada",
            "avatar": "fox-2",
            "colour": "#A1B2C3",
            "voice": "com.apple.voice.compact.en-US.Samantha",
            "personality": "Cheerful and brief.\nLikes puns.",
            "specialty_prompt": "Prefer keyboard shortcuts in Notes.",
            "allowed_apps": ["com.apple.Notes", "com.apple.TextEdit"],
            "labels": {"reads": True, "types": True, "sends": False, "spends": False},
            "models": {
                "planner": {"provider": "anthropic", "model": "claude-fast", "key_env": "HC_ANTHROPIC_KEY"},
                "decisions": {"provider": "ollama", "model": "qwen3:4b"},
                "stt": {"provider": "on_device"},
            },
            "notes": "Remember: groceries go in the shopping note.",
        }
    )


def refused(data: object, message: str, *, file_id: str = AID, secret: str | None = None) -> None:
    """Parse must fail with exactly `message`, no chained exception, and never echo `secret`."""
    with pytest.raises(ProfileError) as info:
        parse_profile(data, file_id=file_id)
    err = info.value
    assert str(err) == message
    assert err.__cause__ is None and err.__context__ is None
    if secret is not None:
        assert secret not in str(err) and secret not in repr(err)

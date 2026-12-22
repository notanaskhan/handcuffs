"""Thinking and effort per Claude model, for the Anthropic adapter (speed, ADR 0069).

The planner route defaults to thinking off and effort `low` (`planner_defaults`): an adaptive-thinking
planner spent ~1.9 s to first token per turn live (2026-12-22). routing.toml can turn thinking back on
(`thinking = "on"`) or pick another effort. Other jobs (decisions) keep the model's own defaults.

What "off" and "on" send depends on the model, from the docs checked 2026-12-22:
- Claude Sonnet 5.5: `{"type": "disabled"}` is a 400; `{"type": "between_tools"}` is the lowest setting (no
  extended thinking), accepted only at effort `high` or below. Omitting `thinking` runs adaptive.
- Claude Opus 5.5 and Claude Fable 5 / 5.1: thinking can't be disabled (a 400); effort is the only lever.
- Claude Opus 5 and Claude Sonnet 5: omitting runs adaptive; `{"type": "disabled"}` is accepted (Opus 5 only
  at effort `high` or below).
- Opus 4.7 / 4.8: omitting means no thinking; `{"type": "adaptive"}` turns it on; `disabled` is accepted.
- Opus 4.6 / Sonnet 4.6: omitting means no thinking; `{"type": "adaptive"}` turns it on.
- Haiku 4.5 and older: no adaptive thinking, and `effort` is an error (Opus 4.5 takes low/medium/high).
An unknown model gets nothing extra: the request stays as it was before this module.
Docs: https://platform.claude.com/docs/en/build-with-claude/adaptive-thinking ,
https://platform.claude.com/docs/en/build-with-claude/effort ,
https://platform.claude.com/docs/en/about-claude/models/migration-guide
"""

import re
from typing import Any

__all__ = ["THINKING", "check_combination", "planner_defaults", "thinking_field"]

THINKING = frozenset({"off", "on"})
_MODEL = re.compile(r"claude-(opus|sonnet|haiku|fable|mythos)-([0-9]+)(?:-([0-9]{1,2}))?(?:-[0-9]{8})?")
_HIGH_ONLY = frozenset({"xhigh", "max"})


def _version(model: str) -> tuple[str, int, int] | None:
    match = _MODEL.fullmatch(model)
    if match is None:
        return None
    family, major, minor = match.groups()
    return family, int(major), int(minor or 0)


def _supports_effort(model: str) -> bool:
    version = _version(model)
    if version is None:
        return False
    family, major, minor = version
    if family in ("fable", "mythos"):
        return True
    if family == "opus":
        return (major, minor) >= (4, 5)
    return family == "sonnet" and (major, minor) >= (4, 6)


def _off(model: str) -> dict[str, Any] | None:
    version = _version(model)
    if version == ("sonnet", 5, 5):
        return {"type": "between_tools"}
    if version in (("sonnet", 5, 0), ("opus", 5, 0), ("opus", 4, 8), ("opus", 4, 7)):
        return {"type": "disabled"}
    return None  # can't be disabled (Opus 5.5, Fable), off already (4.6, Haiku), or unknown


def _on(model: str) -> dict[str, Any] | None:
    version = _version(model)
    if version in (("opus", 4, 6), ("opus", 4, 7), ("opus", 4, 8), ("sonnet", 4, 6)):
        return {"type": "adaptive"}
    return None  # adaptive already when omitted (5.x, Fable, Mythos), or no adaptive thinking (Haiku, older)


def thinking_field(model: str, thinking: str | None) -> dict[str, Any] | None:
    """The request's `thinking` object, or None to send none (the model's own default)."""
    if thinking == "off":
        return _off(model)
    if thinking == "on":
        return _on(model)
    return None


def check_combination(model: str, thinking: str | None, effort: str | None) -> str | None:
    """A fixed problem message for a combination the API rejects, or None. Values of the wrong type are
    left to AnthropicConfig's own checks."""
    if not isinstance(thinking, str | None) or not isinstance(effort, str | None):
        return None
    sent = thinking_field(model, thinking)
    if sent is not None and sent["type"] in ("between_tools", "disabled") and effort in _HIGH_ONLY:
        return "thinking = \"off\" needs effort high or below on this model"
    if effort is not None and _version(model) is not None and not _supports_effort(model):
        return "this model takes no effort setting"
    return None


def planner_defaults(model: str, settings: dict[str, Any]) -> dict[str, Any]:
    """The planner route's settings with the fast defaults filled in where routing.toml left them unset:
    thinking off, and effort low on a model that takes effort."""
    filled = dict(settings)
    filled.setdefault("thinking", "off")
    if "effort" not in filled and _supports_effort(model):
        filled["effort"] = "low"
    return filled

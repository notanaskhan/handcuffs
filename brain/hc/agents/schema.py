"""Strict agent profile validation and canonical serialisation (F108, docs/sprints/F108.md "Schema").

`parse_profile(data, file_id=)` accepts schema 1 (Phase 1 core subset, migrated in memory) and schema 2;
unknown keys are refused at every level, types are exact (a bool is never an int), every string meets the
character rules in `agents.text`, and the parsed profile then goes through the secret check
(`agents.secrets`). Errors are `ProfileError` with fixed messages
(`agents.errors`); no `except` block is used here, so nothing chains to a library error.
`to_json(profile)` writes schema 2 with every field explicit (canonical JSON, `agents.jsonio`).
"""

from typing import Any

from hc.agents import errors as e
from hc.agents import limits as lim
from hc.agents.jsonio import dumps
from hc.agents.migrate import SCHEMA_VERSION, V3_FIELDS, upgrade
from hc.agents.models import models_to_dict, parse_models
from hc.agents.profile import Models, Profile, ProfileLabels
from hc.agents.secrets import first_secret
from hc.agents.text import check_name, check_text
from hc.core.ids import AgentId

LABELS = ("reads", "types", "sends", "spends")


def _raise(err: e.ProfileError | None) -> None:
    if err is not None:
        raise err


def parse_profile(data: object, *, file_id: str) -> Profile:
    """A checked Profile from parsed JSON. `file_id` is the file's stem; `id` must equal it."""
    if type(data) is not dict:
        raise e.fail("", e.TYPE)
    _schema(data)
    data = upgrade(data)
    if not set(data) <= V3_FIELDS:
        raise e.fail("", e.UNKNOWN)
    profile = Profile(
        id=_id(data, file_id),
        name=_name(data),
        avatar=_pattern(data, "avatar", lim.AVATAR, lim.DEFAULT_AVATAR),
        colour=_pattern(data, "colour", lim.COLOUR, lim.DEFAULT_COLOUR).lower(),
        voice=_voice(data),
        personality=_text(data, "personality", lim.PERSONALITY_MAX),
        specialty_prompt=_text(data, "specialty_prompt", lim.SPECIALTY_MAX),
        allowed_apps=_apps(data.get("allowed_apps", [])),
        labels=_labels(data.get("labels", {})),
        models=parse_models(data["models"]) if "models" in data else Models(),
        notes=_text(data, "notes", lim.NOTES_MAX),
        ask_before_bring_forward=_bool(data, "ask_before_bring_forward"),
    )
    secret = first_secret(profile)
    if secret is not None:
        raise e.fail(secret, e.SECRET)
    return profile


def to_dict(profile: Profile) -> dict[str, Any]:
    return {
        "schema": SCHEMA_VERSION,
        "id": str(profile.id),
        "name": profile.name,
        "avatar": profile.avatar,
        "colour": profile.colour,
        "voice": profile.voice,
        "personality": profile.personality,
        "specialty_prompt": profile.specialty_prompt,
        "allowed_apps": list(profile.allowed_apps),
        "labels": {flag: getattr(profile.labels, flag) for flag in LABELS},
        "models": models_to_dict(profile.models),
        "notes": profile.notes,
        "ask_before_bring_forward": profile.ask_before_bring_forward,
    }


def to_json(profile: Profile) -> bytes:
    return dumps(to_dict(profile))


def _schema(data: dict[str, Any]) -> None:
    if "schema" not in data:
        raise e.fail("schema", e.MISSING)
    version = data["schema"]
    if type(version) is not int:
        raise e.fail("schema", e.TYPE)
    if version > SCHEMA_VERSION:
        raise e.fail("schema", e.NEWER)
    if version < 1:
        raise e.fail("schema", e.FORMAT)


def _bool(data: dict[str, Any], key: str) -> bool:
    if key not in data:
        raise e.fail(key, e.MISSING)
    if type(data[key]) is not bool:
        raise e.fail(key, e.TYPE)
    return bool(data[key])


def _required_str(data: dict[str, Any], key: str) -> str:
    if key not in data:
        raise e.fail(key, e.MISSING)
    value = data[key]
    if type(value) is not str:
        raise e.fail(key, e.TYPE)
    return value


def _id(data: dict[str, Any], file_id: str) -> AgentId:
    value = _required_str(data, "id")
    if not lim.ID.fullmatch(value):
        raise e.fail("id", e.FORMAT)
    if value != file_id:
        raise e.fail("id", e.ID_MISMATCH)
    return AgentId(value)


def _name(data: dict[str, Any]) -> str:
    if "name" not in data:
        raise e.fail("name", e.MISSING)
    _raise(check_name(data["name"], "name", max_len=lim.NAME_MAX))
    return str(data["name"])


def _pattern(data: dict[str, Any], key: str, pattern: Any, default: str) -> str:
    value = data.get(key, default)
    if type(value) is not str:
        raise e.fail(key, e.TYPE)
    if not pattern.fullmatch(value):
        raise e.fail(key, e.FORMAT)
    return value


def _voice(data: dict[str, Any]) -> str | None:
    if data.get("voice") is None:
        return None
    return _pattern(data, "voice", lim.VOICE, "")


def _text(data: dict[str, Any], key: str, max_len: int) -> str:
    value = data.get(key, "")
    _raise(check_text(value, key, max_len=max_len, multiline=True))
    return str(value)


def _apps(value: object) -> tuple[str, ...]:
    if type(value) is not list:
        raise e.fail("allowed_apps", e.TYPE)
    if len(value) > lim.APPS_MAX:
        raise e.fail("allowed_apps", e.TOO_MANY)
    seen: set[str] = set()
    for i, app in enumerate(value):
        path = f"allowed_apps[{i}]"
        if type(app) is not str:
            raise e.fail(path, e.TYPE)
        if not lim.BUNDLE.fullmatch(app):
            raise e.fail(path, e.FORMAT)
        folded = app.casefold()
        if folded == lim.SELF_PREFIX or folded.startswith(lim.SELF_PREFIX + "."):
            raise e.fail(path, e.SELF_APP)
        if folded in seen:
            raise e.fail(path, e.DUPLICATE)
        seen.add(folded)
    return tuple(value)


def _labels(value: object) -> ProfileLabels:
    if type(value) is not dict:
        raise e.fail("labels", e.TYPE)
    if not set(value) <= set(LABELS):
        raise e.fail("labels", e.UNKNOWN)
    for flag, flag_value in value.items():
        if type(flag_value) is not bool:
            raise e.fail(f"labels.{flag}", e.TYPE)
    return ProfileLabels(**value)

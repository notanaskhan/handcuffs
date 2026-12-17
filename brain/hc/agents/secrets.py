"""No secrets in a profile (F108, spec S-11): every string value of a parsed profile goes through
`core.redact.has_secret`, with the key-shaped `HC_<PROVIDER>_*` env values read once per profile.

This includes names, model ids and key NAMES. Model ids skip only the generic 32+ `[A-Za-z0-9_-]` run
rule (ADR 0012); they still meet the model rule's own 32+ alphanumeric check, the vendor shapes and the env
values. Fields are checked in a fixed order and the first hit's path is reported, never the value.
The id's tail (after `agt_`) is checked too (F108 security review, MEDIUM). Env values are also looked for
in the concatenation of all fields in that order, so a value split across two adjacent fields is caught;
a split across non-adjacent fields, or a key shape split across fields, is not (known limit, ADR 0012).
"""

from collections.abc import Iterator

from hc.agents.models import JOBS
from hc.agents.profile import ModelRef, Profile
from hc.core import redact


def _values(profile: Profile) -> Iterator[tuple[str, str, bool]]:
    """(path, value, long_runs) for every string in the profile, in a fixed order."""
    yield "id", str(profile.id)[len("agt_") :], True
    yield "name", profile.name, True
    yield "avatar", profile.avatar, True
    yield "colour", profile.colour, True
    if profile.voice is not None:
        yield "voice", profile.voice, True
    yield "personality", profile.personality, True
    yield "specialty_prompt", profile.specialty_prompt, True
    for i, app in enumerate(profile.allowed_apps):
        yield f"allowed_apps[{i}]", app, True
    for job in JOBS:
        ref: ModelRef | None = getattr(profile.models, job)
        if ref is None:
            continue
        yield f"models.{job}.provider", ref.provider, True
        if ref.model is not None:
            yield f"models.{job}.model", ref.model, False
        if ref.key_env is not None:
            yield f"models.{job}.key_env", ref.key_env, True
        if ref.key_keychain is not None:
            yield f"models.{job}.key_keychain", ref.key_keychain, True
    yield "notes", profile.notes, True


def first_secret(profile: Profile) -> str | None:
    """The path of the first field that looks like a secret; "" when an env value is split across
    adjacent fields (the whole profile); None when there is none."""
    keys = redact.key_env_values()
    values = list(_values(profile))
    for path, value, long_runs in values:
        if redact.has_secret(value, long_runs=long_runs, keys=keys):
            return path
    joined = "".join(value for _path, value, _runs in values)
    return "" if any(key in joined for key in keys) else None

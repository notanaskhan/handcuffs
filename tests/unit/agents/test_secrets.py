"""F108 test step "profile file contains no secrets": every string field refuses key-like text, the error
never holds the value, and nothing secret-bearing reaches disk (F108 contract + Rev 2 item 2)."""

import dataclasses
from pathlib import Path
from typing import Any

import pytest

import hc.agents.secrets as secrets_module
from hc.agents import ProfileError, ProfileStore, parse_profile
from hc.core import redact
from unit.agents.support import AID, full, refused

FAKE = "Zq8vN3kLp2Xw7Rt5Ym4Hb6Jd9Fs1Gc0"  # 32 characters, no vendor prefix
SECRETS = [
    "sk-ant-api03-" + FAKE,
    "AIza" + FAKE,
    "ghp_" + FAKE,
    "xoxb-1234-" + FAKE,
    "Bearer " + FAKE[:20],
    "api_key=" + FAKE[:12],
    "password: hunter2hunter2",
    "https://user:pw12345@example.invalid/x",
    FAKE + "abcdefgh",
    "\uff53\uff4b-ant-" + FAKE[:16],  # full-width, folded by NFKC
    "sk\u200b-ant-" + FAKE[:16],  # zero-width split (Cf)
]

# (path into the profile dict, multi-line?) for every string-valued field.
FIELDS: list[tuple[tuple[str | int, ...], bool]] = [
    (("name",), False),
    (("personality",), True),
    (("specialty_prompt",), True),
    (("notes",), True),
    (("voice",), False),
    (("avatar",), False),
    (("allowed_apps", 0), False),
    (("models", "planner", "model"), False),
]


def _set(data: dict[str, Any], path: tuple[str | int, ...], value: str) -> None:
    target: Any = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value


def _dotted(path: tuple[str | int, ...]) -> str:
    out = ""
    for key in path:
        out += f"[{key}]" if isinstance(key, int) else (f".{key}" if out else key)
    return out


@pytest.mark.parametrize("secret", SECRETS)
def test_free_text_fields_refuse_every_key_shape(secret: str) -> None:
    for path, multiline in FIELDS:
        if not multiline:
            continue
        data = full()
        _set(data, path, f"Be brief. {secret} thanks")
        # A zero-width split is refused first as a bad character; has_secret still sees through it.
        problem = "bad characters" if "\u200b" in secret else "looks like a secret"
        refused(data, f"agent profile {_dotted(path)}: {problem}", secret=secret)
        assert redact.has_secret(secret)


@pytest.mark.parametrize(("path", "_multi"), FIELDS)
def test_every_string_field_refuses_a_key(path: tuple[str | int, ...], _multi: bool) -> None:
    """Pattern-limited fields refuse on format or secret; either way the value is never echoed."""
    secret = "sk-ant-" + FAKE[:20]
    data = full()
    _set(data, path, secret)
    with pytest.raises(ProfileError) as info:
        parse_profile(data, file_id=AID)
    assert str(info.value).startswith(f"agent profile {_dotted(path)}: ")
    assert secret not in str(info.value) and secret not in repr(info.value)


def test_secret_scan_covers_every_string_field() -> None:
    """Every str field of Profile (and of each ModelRef) is in the scan, so a new field can't skip it."""
    profile = parse_profile(full(), file_id=AID)
    paths = {path for path, _value, _runs in secrets_module._values(profile)}
    for f in dataclasses.fields(profile):
        if f.name not in ("id", "labels", "models", "allowed_apps", "ask_before_bring_forward"):
            assert f.name in paths, f.name
    assert {"allowed_apps[0]", "allowed_apps[1]"} <= paths
    for job in ("planner", "decisions", "stt"):
        ref = getattr(profile.models, job)
        for f in dataclasses.fields(ref):
            if getattr(ref, f.name) is not None:
                assert f"models.{job}.{f.name}" in paths


def test_name_refuses_a_key_even_when_short_enough() -> None:
    data = full()
    data["name"] = "sk-ant-abc"
    refused(data, "agent profile name: looks like a secret", secret="sk-ant-abc")


def test_key_shaped_env_value_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    value = "plainvalue-9876543"
    monkeypatch.setenv("HC_ANTHROPIC_TESTKEY", value)
    data = full()
    data["notes"] = f"remember {value} later"
    refused(data, "agent profile notes: looks like a secret", secret=value)


def test_non_secret_hc_variables_never_fail_a_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_PRIVATE_APP", "com.apple.TextEdit")
    monkeypatch.setenv("HC_SOCKET", "/tmp/hc-sock-abcdef/brain.sock")
    monkeypatch.setenv("HC_CLIENT_PATH", "/Applications/Handcuffs Helper")
    data = full()
    data["allowed_apps"] = ["com.apple.TextEdit"]
    assert parse_profile(data, file_id=AID).allowed_apps == ("com.apple.TextEdit",)
    assert not redact.has_secret("com.apple.TextEdit")
    assert redact.scrub("com.apple.TextEdit") == redact.MASK  # scrub still masks every HC_* value


@pytest.mark.parametrize("name", ["HC_ANTHROPIC_KEY", "HC_OPENROUTER_WORK"])
def test_key_names_are_not_secrets(name: str) -> None:
    data = full()
    provider = name.split("_")[1].lower()
    data["models"]["planner"] = {"provider": provider, "model": "m", "key_env": name}
    assert parse_profile(data, file_id=AID).models.planner is not None


def test_key_free_text_false_positive_is_refused() -> None:
    """Documented over-matching (ADR 0012): ordinary prose shaped like `key: value` is refused."""
    data = full()
    data["personality"] = "Your key: be kind"
    refused(data, "agent profile personality: looks like a secret")


def test_save_validates_before_anything_reaches_disk(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "agents")
    good = parse_profile(full(), file_id=AID)
    bad = dataclasses.replace(good, notes="sk-ant-" + FAKE)
    with pytest.raises(ProfileError):
        store.save(bad)
    folder = tmp_path / "agents"
    assert not folder.exists() or list(folder.iterdir()) == []

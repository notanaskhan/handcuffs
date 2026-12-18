"""F108: the agent profile schema (docs/sprints/F108.md): valid loads, unknown fields, label defaults,
every limit at and past its edge, exact types, characters and the fixed error messages."""

from typing import Any

import pytest

from hc.agents import (
    CLI_PROFILE,
    ModelRef,
    Profile,
    ProfileLabels,
    loads,
    parse_profile,
    to_json,
)
from hc.agents.limits import NAME_MAX, NOTES_MAX, PERSONALITY_MAX, SPECIALTY_MAX
from hc.prompts import planner
from unit.agents.support import AID, full, refused


def test_valid_full_profile_loads_with_every_field() -> None:
    p = parse_profile(full(), file_id=AID)
    assert isinstance(p, Profile)
    assert (p.id, p.name, p.avatar, p.colour) == (AID, "Ada", "fox-2", "#a1b2c3")
    assert p.voice == "com.apple.voice.compact.en-US.Samantha"
    assert p.allowed_apps == ("com.apple.Notes", "com.apple.TextEdit")
    assert p.labels == ProfileLabels(reads=True, types=True, sends=False, spends=False)
    assert p.models.planner == ModelRef(provider="anthropic", model="claude-fast", key_env="HC_ANTHROPIC_KEY")
    assert p.models.decisions == ModelRef(provider="ollama", model="qwen3:4b")
    assert p.models.stt == ModelRef(provider="on_device")


def test_round_trip_is_equal_and_byte_stable() -> None:
    p = parse_profile(full(), file_id=AID)
    raw = to_json(p)
    again = parse_profile(loads(raw), file_id=AID)
    assert again == p
    assert to_json(again) == raw
    assert raw.endswith(b"\n") and loads(raw)["schema"] == 3  # F053


def test_minimal_profile_gets_documented_defaults() -> None:
    p = parse_profile({"schema": 2, "id": AID, "name": "Ada"}, file_id=AID)
    assert (p.avatar, p.colour, p.voice, p.personality, p.specialty_prompt, p.notes) == (
        "default", "#4f7cff", None, "", "", "")  # fmt: skip
    assert p.allowed_apps == ()
    assert p.models.planner is None and p.models.decisions is None and p.models.stt is None


@pytest.mark.parametrize("labels", [None, {}])
def test_labels_default_reads_types_on_sends_spends_off(labels: dict[str, Any] | None) -> None:
    data = full()
    if labels is None:
        del data["labels"]
    else:
        data["labels"] = labels
    assert parse_profile(data, file_id=AID).labels == ProfileLabels(
        reads=True, types=True, sends=False, spends=False
    )


def test_partial_labels_fill_each_missing_flag_with_its_default() -> None:
    data = full()
    data["labels"] = {"sends": True}
    assert parse_profile(data, file_id=AID).labels == ProfileLabels(
        reads=True, types=True, sends=True, spends=False
    )
    data["labels"] = {"reads": False}
    assert parse_profile(data, file_id=AID).labels == ProfileLabels(
        reads=False, types=True, sends=False, spends=False
    )


def test_profile_labels_class_defaults_match_the_proposal() -> None:
    assert ProfileLabels() == ProfileLabels(reads=True, types=True, sends=False, spends=False)


@pytest.mark.parametrize(
    ("where", "message"),
    [
        ((), "agent profile: unknown field"),
        (("labels",), "agent profile labels: unknown field"),
        (("models",), "agent profile models: unknown field"),
        (("models", "planner"), "agent profile models.planner: unknown field"),
        (("models", "stt"), "agent profile models.stt: unknown field"),
    ],
)
def test_unknown_field_rejected_without_echoing_its_name(where: tuple[str, ...], message: str) -> None:
    data = full()
    target = data
    for key in where:
        target = target[key]
    target["api_key_zzqv"] = True
    refused(data, message, secret="api_key_zzqv")


def test_base_url_is_an_unknown_field() -> None:
    data = full()
    data["models"]["planner"]["base_url"] = "https://example.invalid"
    refused(data, "agent profile models.planner: unknown field", secret="example.invalid")


@pytest.mark.parametrize("field", ["schema", "id", "name"])
def test_required_fields(field: str) -> None:
    data = full()
    del data[field]
    refused(data, f"agent profile {field}: missing")


def test_newer_schema_is_refused_never_guessed() -> None:
    data = full()
    data["schema"] = 4  # F053: 3 is current
    refused(data, "agent profile schema: made by a newer version of handcuffs")


@pytest.mark.parametrize("value", [True, 0, -1, "2", 2.0, None])
def test_schema_must_be_exactly_1_or_2(value: object) -> None:
    data = full()
    data["schema"] = value
    refused(
        data, "agent profile schema: bad format" if type(value) is int else "agent profile schema: wrong type"
    )


def test_not_an_object() -> None:
    refused([full()], "agent profile: wrong type")


def test_id_must_match_the_file_name() -> None:
    refused(full(), "agent profile id: does not match the file name", file_id="agt_other")


@pytest.mark.parametrize("value", ["ada", "agt_", "agt_" + "a" * 65, "agt_a b", "agt_../x"])
def test_bad_ids(value: str) -> None:
    data = full()
    data["id"] = value
    refused(data, "agent profile id: bad format", file_id=value, secret=value)


@pytest.mark.parametrize(
    ("field", "limit", "char"),
    [
        ("name", NAME_MAX, "a"),
        ("personality", PERSONALITY_MAX, "a"),
        ("specialty_prompt", SPECIALTY_MAX, "a"),
        ("notes", NOTES_MAX, "a"),
    ],
)
def test_text_limits_at_and_past_the_edge(field: str, limit: int, char: str) -> None:
    data = full()
    data[field] = ("ab " * limit)[:limit]
    parse_profile(data, file_id=AID)
    data[field] = ("ab " * limit)[:limit] + char
    refused(data, f"agent profile {field}: too long")


def test_limits_are_the_documented_numbers() -> None:
    assert (NAME_MAX, PERSONALITY_MAX, SPECIALTY_MAX, NOTES_MAX) == (32, 1000, 1000, 4000)
    assert planner.SPECIALTY_MAX == SPECIALTY_MAX


def test_empty_name_refused() -> None:
    data = full()
    data["name"] = ""
    refused(data, "agent profile name: empty")


@pytest.mark.parametrize("name", [" Ada", "Ada ", "A\nda", "A\tda", "A\u202eda", "A\u200bda", "Cafe\u0301"])
def test_name_characters(name: str) -> None:
    data = full()
    data["name"] = name
    refused(data, "agent profile name: bad characters")


def test_multiline_fields_accept_newline_tab_and_zwj_emoji() -> None:
    data = full()
    data["personality"] = "Warm.\n\tLikes \U0001f469\u200d\U0001f4bb jokes."
    assert parse_profile(data, file_id=AID).personality == data["personality"]


@pytest.mark.parametrize("bad", ["\u202e", "\u200b", "\x00", "\x1b", "\u2028", "\ue000"])
def test_multiline_fields_refuse_bidi_zero_width_and_controls(bad: str) -> None:
    for field in ("personality", "specialty_prompt", "notes"):
        data = full()
        data[field] = f"fine{bad}text"
        refused(data, f"agent profile {field}: bad characters")


@pytest.mark.parametrize(
    ("field", "good", "bad"),
    [
        ("avatar", "a" + "b-" * 11 + "c", "a" + "b-" * 12),
        ("avatar", "fox", "Fox"),
        ("avatar", "fox", "1fox"),
        ("colour", "#00ff00", "#00ff0"),
        ("colour", "#ABCDEF", "red"),
        ("voice", "x." * 64, "x." * 64 + "y"),
        ("voice", "en.voice-1_a", "en voice"),
    ],
)
def test_pattern_fields(field: str, good: str, bad: str) -> None:
    data = full()
    data[field] = good
    parse_profile(data, file_id=AID)
    data[field] = bad
    refused(data, f"agent profile {field}: bad format")


def test_voice_may_be_null() -> None:
    data = full()
    data["voice"] = None
    assert parse_profile(data, file_id=AID).voice is None


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("name", 1),
        ("personality", None),
        ("allowed_apps", "com.apple.Notes"),
        ("labels", ["reads"]),
        ("models", None),
        ("avatar", None),
    ],
)
def test_exact_types(path: str, value: object) -> None:
    data = full()
    data[path] = value
    refused(data, f"agent profile {path}: wrong type")


@pytest.mark.parametrize("value", [1, 0, "true", None])
def test_labels_are_exact_bools(value: object) -> None:
    data = full()
    data["labels"]["sends"] = value
    refused(data, "agent profile labels.sends: wrong type")


def test_allowed_apps_count_limit() -> None:
    data = full()
    data["allowed_apps"] = [f"com.example.app{i}" for i in range(32)]
    assert len(parse_profile(data, file_id=AID).allowed_apps) == 32
    data["allowed_apps"].append("com.example.more")
    refused(data, "agent profile allowed_apps: too many entries")


@pytest.mark.parametrize("bad", ["com apple", "", "a" * 256, "com.apple/x"])
def test_allowed_apps_bundle_format(bad: str) -> None:
    data = full()
    data["allowed_apps"] = ["com.apple.Notes", bad]
    refused(data, "agent profile allowed_apps[1]: bad format")


def test_allowed_apps_entry_type() -> None:
    data = full()
    data["allowed_apps"] = [3]
    refused(data, "agent profile allowed_apps[0]: wrong type")


def test_allowed_apps_duplicate_case_variant() -> None:
    data = full()
    data["allowed_apps"] = ["com.apple.Notes", "COM.apple.notes"]
    refused(data, "agent profile allowed_apps[1]: duplicate entry")


@pytest.mark.parametrize("app", ["dev.handcuffs", "dev.handcuffs.client", "DEV.Handcuffs.menubar"])
def test_allowed_apps_never_our_own(app: str) -> None:
    data = full()
    data["allowed_apps"] = [app]
    refused(data, "agent profile allowed_apps[0]: must not be a handcuffs app")


def test_handcuffs_lookalike_prefix_is_not_ours() -> None:
    data = full()
    data["allowed_apps"] = ["dev.handcuffsx.app"]
    assert parse_profile(data, file_id=AID).allowed_apps == ("dev.handcuffsx.app",)


def test_builtin_profile_is_valid() -> None:
    assert parse_profile(loads(to_json(CLI_PROFILE)), file_id="agt_cli") == CLI_PROFILE

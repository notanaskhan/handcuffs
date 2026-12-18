"""F002: per-type message schemas, golden fixtures and strict pydantic wire models (docs/sprints/F002.md)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, ValidationError
from pydantic import ValidationError as ModelError
from referencing import Registry, Resource

from contract.listen_expectations import LISTEN_EXPECTED
from contract.range_expectations import RANGE_EXPECTED
from hc.wire import codec

ROOT = Path(__file__).parents[2]
SCHEMA = ROOT / "protocol/schema"
VALID = ROOT / "protocol/fixtures/valid"
INVALID = ROOT / "protocol/fixtures/invalid"
ENVELOPE_INVALID = ROOT / "protocol/fixtures/envelope/invalid"
BASE = "https://handcuffs.local/protocol/v1/"

# Each invalid fixture: a (jsonschema keyword, JSON path) that must be among the schema errors, and the
# pydantic error location (without the leading message-type tag) that must be among the model errors.
# () = envelope-level rule (agent scope); ("body",) = cross-field rule on the body.
EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
    "act--missing-ticket": (("required", "body"), ("body", "ticket")),
    "act--arm-id-missing": (("required", "body"), ("body", "arm_id")),  # F049 v1.3
    "act--arm-id-bad-pattern": (("pattern", "body/arm_id"), ("body", "arm_id")),
    "act--expires-negative": (("minimum", "body/expires_ns"), ("body", "expires_ns")),
    "act--expires-over-int64": (("maximum", "body/expires_ns"), ("body", "expires_ns")),
    "act--focus-fp-bad": (("pattern", "body/focus_fp"), ("body", "focus_fp")),
    "act--focus-fp-missing": (("required", "body"), ("body", "focus_fp")),
    "bring_forward--arm-id-missing": (("required", "body"), ("body", "arm_id")),
    "bring_forward--expires-missing": (("required", "body"), ("body", "expires_ns")),
    "bring_forward--hold-missing": (("required", "body"), ("body", "hold")),  # F053 v1.5
    "bring_forward--hold-string": (("type", "body/hold"), ("body", "hold")),
    "bring_back--extra-field": (("additionalProperties", "body"), ("body", "extra")),
    "bring_back--agt-session": (("not", "agent"), ()),
    "bring_back_done--left-alone-no-reason": (("type", "body/reason"), ("body",)),
    "bring_back_done--restored-with-reason": (("type", "body/reason"), ("body",)),
    "bring_back_done--restored-no-return": (("type", "body/return_us"), ("body",)),
    "bring_back_done--home-bundle": (("additionalProperties", "body"), ("body", "home_bundle_id")),
    "act--agt-session": (("not", "agent"), ()),
    "act--ticket-trailing-newline": (("pattern", "body/ticket"), ("body", "ticket")),
    "act--unknown-op": (("oneOf", "body/args"), ("body", "args")),
    "act--press-null-target": (("type", "body/target"), ("body",)),
    "act--press-null-pid": (("type", "body/app/pid"), ("body",)),
    "act--set-with-newline": (("pattern", "body/args/text"), ("body", "args", "set", "text")),
    "act_result--refused-no-reason": (("type", "body/reason"), ("body",)),
    "act_result--refused-with-timing": (("type", "body/act_us"), ("body",)),
    "act_result--verified-with-reason": (("type", "body/reason"), ("body",)),
    "act_result--failed-refusal-reason": (("enum", "body/reason"), ("body",)),
    "act_result--refused-mismatch": (("enum", "body/reason"), ("body",)),  # F058 v1.6
    "act_result--readback-too-long": (("maxLength", "body/readback"), ("body", "readback")),
    "bring_forward--agt-session": (("not", "agent"), ()),
    "bring_forward_done--ok-with-reason": (("type", "body/reason"), ("body",)),
    "hello--not-session": (("const", "agent"), ()),
    "hello--duplicate-types": (("uniqueItems", "body/types"), ("body", "types")),
    "hello_ok--short-key": (("pattern", "body/ticket_key"), ("body", "ticket_key")),
    "hello_err--unknown-code": (("enum", "body/code"), ("body", "code")),
    "heartbeat--bool-seq": (("type", "body/seq"), ("body", "seq")),
    "heartbeat--seq-over-int64": (("maximum", "body/seq"), ("body", "seq")),
    "arm--non-empty-body": (("additionalProperties", "body"), ("body", "extra")),
    "disarm--missing-reason": (("required", "body"), ("body", "reason")),
    "arm_result--unknown-reason": (("enum", "body/reason"), ("body", "reason")),
    "arm_result--free-text-reason": (("enum", "body/reason"), ("body", "reason")),
    "arm_result--extra-field": (("additionalProperties", "body"), ("body", "extra")),
    "arm_result--armed-with-reason": (("type", "body/reason"), ("body",)),
    "arm_result--refused-no-reason": (("type", "body/reason"), ("body",)),
    "arm_result--agent-scoped": (("const", "agent"), ()),
    "arm_result--reply-to-trailing-newline": (("pattern", "body/reply_to"), ("body", "reply_to")),
    "stop--not-session": (("const", "agent"), ()),
    "stopped--negative": (("minimum", "body/cancelled"), ("body", "cancelled")),
    "transcript--float-confidence": (("type", "body/confidence_pct"), ("body", "confidence_pct")),
    "transcript--agent-scoped": (("const", "agent"), ()),
    **LISTEN_EXPECTED,  # F102 (v1.7): contract/listen_expectations.py
    **RANGE_EXPECTED,  # F062 (v1.8): contract/range_expectations.py
    "observe--extra-body-field": (("additionalProperties", "body"), ("body", "extra")),
    "observe--budget-zero": (("minimum", "body/budget_ms"), ("body", "budget_ms")),
    "observe--find-too-long": (("maxLength", "body/find"), ("body", "find")),
    "observe--step-missing": (("required", "body"), ("body", "step")),  # F050/F051 v1.4
    "observe--step-string": (("type", "body/step"), ("body", "step")),
    "observation--secure-with-value": (("type", "body/elements/2/value"), ("body", "elements", 2)),
    "observation--elements-when-off-space": (("maxItems", "body/elements"), ("body",)),
    "observation--not-running-with-pid": (("type", "body/app/pid"), ("body",)),
    "observation--duplicate-flags": (
        ("uniqueItems", "body/elements/0/flags"),
        ("body", "elements", 0, "flags"),
    ),
    "observation--container-missing": (("required", "body/elements/0"), ("body", "elements", 0, "container")),
    "observation--container-null": (
        ("type", "body/elements/0/container"),
        ("body", "elements", 0, "container"),
    ),
    "observation--container-unknown": (
        ("enum", "body/elements/0/container"),
        ("body", "elements", 0, "container"),
    ),
    # F179 (v1.2): the key is required (null when unknown); the string is bounded and has no control chars.
    "observation--app-language-missing": (("required", "body"), ("body", "app_language")),
    "observation--app-language-too-long": (("maxLength", "body/app_language"), ("body", "app_language")),
    "observation--app-language-control": (("pattern", "body/app_language"), ("body", "app_language")),
    "observation--app-language-newline": (("pattern", "body/app_language"), ("body", "app_language")),
    "observation--app-language-number": (("anyOf", "body/app_language"), ("body", "app_language")),
    # F186 (v1.9): both keys required; subrole is a role string or null, in_web a boolean or null.
    "observation--subrole-space": (("anyOf", "body/elements/0/subrole"), ("body", "elements", 0, "subrole")),
    "observation--subrole-too-long": (("anyOf", "body/elements/0/subrole"), ("body", "elements", 0, "subrole")),
    "observation--subrole-number": (("anyOf", "body/elements/0/subrole"), ("body", "elements", 0, "subrole")),
    "observation--subrole-missing": (("required", "body/elements/0"), ("body", "elements", 0, "subrole")),
    "observation--in-web-string": (("anyOf", "body/elements/0/in_web"), ("body", "elements", 0, "in_web")),
    "observation--in-web-number": (("anyOf", "body/elements/0/in_web"), ("body", "elements", 0, "in_web")),
    "observation--in-web-missing": (("required", "body/elements/0"), ("body", "elements", 0, "in_web")),
    "confirm_show--heads-up-no-countdown": (("type", "body/countdown_ms"), ("body",)),
    "confirm_show--must-with-countdown": (("type", "body/countdown_ms"), ("body",)),
    "confirm_reply--timeout-answer": (("enum", "body/answer"), ("body", "answer")),
    "focus_changed--null-to": (("type", "body/to_bundle_id"), ("body", "to_bundle_id")),
    "user_activity--unknown-kind": (("enum", "body/kind"), ("body", "kind")),
    "overlay--bad-colour": (("pattern", "body/colour"), ("body", "colour")),
    "overlay--nested-extra": (("additionalProperties", "body/cursor"), ("body", "cursor", "z")),
    "bring_forward_done--refused-no-reason": (("type", "body/reason"), ("body",)),
    "act_result--unverifiable-with-reason": (("type", "body/reason"), ("body",)),
    "act--insert-null-target": (("type", "body/target"), ("body",)),
    "act--replace-range-null-target": (("type", "body/target"), ("body",)),
    "act--set-null-target": (("type", "body/target"), ("body",)),
    "act--pick-null-target": (("type", "body/target"), ("body",)),
}

# Agent rules (docs/sprints/F002.md): which agent ids each type accepts.
SCOPE = {
    **dict.fromkeys(
        ["observe", "observation", "act", "act_result", "bring_forward", "bring_forward_done", "confirm_show",
         "confirm_reply", "bring_back", "bring_back_done"], "agent"),
    **dict.fromkeys(
        ["hello", "hello_ok", "hello_err", "heartbeat", "arm", "disarm", "arm_result", "stop", "stopped",
         "transcript", "listen", "listen_status"],
        "session"),
    **dict.fromkeys(["overlay", "focus_changed", "user_activity"], "any"),
}  # fmt: skip

# Coverage: values every valid fixture set must exercise, read from the schema itself.
COVERAGE = {
    ("act", "args", "op"): ("args", None),
    ("act_result", "status"): ("act_result", "status"),
    ("observation", "reach"): ("observation", "reach"),
    ("observation", "capability"): ("observation", "capability"),
    ("confirm_show", "tier"): ("confirm_show", "tier"),
    ("confirm_reply", "answer"): ("confirm_reply", "answer"),
    ("stop", "source"): ("stop", "source"),
    ("arm_result", "status"): ("arm_result", "status"),
    ("bring_back_done", "status"): ("bring_back_done", "status"),
    ("listen", "op"): ("listen", "op"),
}


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def registry() -> Registry:
    resources = [
        (BASE + p.relative_to(SCHEMA).as_posix(), Resource.from_contents(load(p)))
        for p in SCHEMA.rglob("*.json")
    ]
    return Registry().with_resources(resources)


def validator(type_name: str) -> Draft202012Validator:
    return Draft202012Validator(load(SCHEMA / f"messages/{type_name}.schema.json"), registry=registry())


def defs() -> dict[str, Any]:
    result: dict[str, Any] = load(SCHEMA / "defs.schema.json")["$defs"]
    return result


def type_of(path: Path) -> str:
    """Schema is chosen by the filename prefix, not the fixture's own `type` field."""
    return path.stem.split("--")[0]


def flat(errors: Any) -> list[ValidationError]:
    out: list[ValidationError] = []
    for e in errors:
        out.append(e)
        out.extend(flat(e.context))
    return out


def schema_errors(path: Path) -> set[tuple[str, str]]:
    found = flat(validator(type_of(path)).iter_errors(load(path)))
    return {(str(e.validator), "/".join(str(p) for p in e.absolute_path)) for e in found}


def model_error_locs(text: str) -> list[tuple[str | int, ...]]:
    with pytest.raises(ModelError) as info:
        codec.parse(text)
    return [tuple(e["loc"][1:]) for e in info.value.errors()]


def types() -> list[str]:
    enum: list[str] = load(SCHEMA / "envelope.schema.json")["properties"]["type"]["enum"]
    return enum


def valid() -> list[Path]:
    return sorted(VALID.glob("*.json"))


def invalid() -> list[Path]:
    return sorted(INVALID.glob("*.json"))


@pytest.mark.parametrize("type_name", types())
def test_every_type_has_schema_and_fixtures(type_name: str) -> None:
    assert (SCHEMA / f"messages/{type_name}.schema.json").is_file()
    assert any(type_of(p) == type_name for p in valid()), f"no valid fixture for {type_name}"
    assert any(type_of(p) == type_name for p in invalid()), f"no invalid fixture for {type_name}"


def test_all_schemas_are_valid_2020_12() -> None:
    for path in SCHEMA.rglob("*.json"):
        Draft202012Validator.check_schema(load(path))


def test_count_guards() -> None:
    assert len(valid()) >= 30
    assert len(invalid()) >= 25


@pytest.mark.parametrize("path", valid(), ids=lambda p: p.stem)
def test_valid_fixture_passes_schema_and_round_trips(path: Path) -> None:
    assert schema_errors(path) == set()
    assert load(path)["type"] == type_of(path)
    text = path.read_text(encoding="utf-8")
    assert codec.dump(codec.parse(text)) == text


@pytest.mark.parametrize("path", valid() + invalid(), ids=lambda p: p.stem)
def test_any_message_schema_agrees(path: Path) -> None:
    any_message = Draft202012Validator(load(SCHEMA / "message.schema.json"), registry=registry())
    assert any_message.is_valid(load(path)) == (path.parent == VALID)


@pytest.mark.parametrize("path", invalid(), ids=lambda p: p.stem)
def test_invalid_fixture_rejected_by_both_for_its_reason(path: Path) -> None:
    assert path.stem in EXPECTED, f"add {path.stem} to EXPECTED with its reason"
    keyword_path, loc = EXPECTED[path.stem]
    assert keyword_path in schema_errors(path)
    assert loc in model_error_locs(path.read_text(encoding="utf-8"))


def test_every_expectation_has_a_fixture() -> None:
    assert set(EXPECTED) == {p.stem for p in invalid()}


@pytest.mark.parametrize("path", sorted(ENVELOPE_INVALID.glob("*.json")), ids=lambda p: p.stem)
def test_envelope_invalid_fixtures_rejected_by_models_at_the_envelope(path: Path) -> None:
    obj = load(path)
    with pytest.raises(ModelError) as info:
        codec.parse(path.read_text(encoding="utf-8"))
    # The body is a valid heartbeat body, so the model must fail on the envelope field the fixture breaks.
    prefixes = {"envelope-v-": "v", "envelope-id-": "id", "envelope-agent-": "agent", "envelope-ts-": "ts_ns"}
    field = next((f for prefix, f in prefixes.items() if path.stem.startswith(prefix)), None)
    if field and isinstance(obj, dict) and obj.get("type") == "heartbeat":
        assert any(e["loc"][1:2] == (field,) for e in info.value.errors()), info.value.errors()


def test_scope_table_covers_every_type() -> None:
    assert set(SCOPE) == set(types())


@pytest.mark.parametrize("type_name", sorted(SCOPE))
@pytest.mark.parametrize("agent", ["agt_session", "agt_x"])
def test_agent_scope_rule_matches_in_schema_and_model(type_name: str, agent: str) -> None:
    path = next(p for p in valid() if type_of(p) == type_name)
    msg = load(path)
    msg["agent"] = agent
    scope = SCOPE[type_name]
    expected = scope == "any" or (scope == "session") == (agent == "agt_session")
    assert validator(type_name).is_valid(msg) == expected
    try:
        codec.parse(json.dumps(msg))
        accepted = True
    except ModelError:
        accepted = False
    assert accepted == expected


@pytest.mark.parametrize(
    "text",
    ["[" * 200_000, '{"a":' + "9" * 5000 + "}", b"\xff", "{", "", '{"a":1,"a":2}'],
    ids=["deep_nesting", "huge_int", "bad_utf8", "truncated", "empty", "duplicate_key"],
)
def test_parse_failures_are_wire_decode_errors(text: str | bytes) -> None:
    with pytest.raises(codec.WireDecodeError):
        codec.parse(text)


def test_models_are_strict_without_the_parse_entry_point() -> None:
    from hc.wire.session import HeartbeatBody

    with pytest.raises(ModelError):
        HeartbeatBody.model_validate({"seq": True, "tap": None})
    with pytest.raises(ModelError):
        HeartbeatBody.model_validate({"seq": "5", "tap": None})


@pytest.mark.parametrize("key", sorted(COVERAGE), ids=lambda k: ".".join(k))
def test_valid_fixtures_cover_every_enum_value(key: tuple[str, ...]) -> None:
    type_name, *field = key
    def_name, prop = COVERAGE[key]
    if def_name == "args":
        expected = {variant["properties"]["op"]["const"] for variant in defs()["args"]["oneOf"]}
    else:
        expected = set(defs()[def_name]["properties"][prop]["enum"])
    seen = set()
    for path in valid():
        if type_of(path) == type_name:
            value: Any = load(path)["body"]
            for name in field:
                value = value[name]
            seen.add(value)
    assert seen == expected


def test_arm_result_fixtures_cover_every_refusal_reason() -> None:
    """F136: one valid fixture per outcome and per reason; the reason is a closed enum, never free text."""
    expected = set(defs()["arm_refusal"]["enum"])
    assert expected == {"stop_tap_unhealthy", "secure_input", "stopped", "not_trusted", "unavailable"}
    seen = {load(p)["body"]["reason"] for p in valid() if type_of(p) == "arm_result"}
    assert seen == expected | {None}


def test_act_without_ticket_is_invalid() -> None:
    assert ("required", "body") in schema_errors(INVALID / "act--missing-ticket.json")
    assert ("body", "ticket") in model_error_locs((INVALID / "act--missing-ticket.json").read_text())


def test_parse_rejects_duplicate_keys() -> None:
    text = (
        (VALID / "heartbeat--client.json").read_text().replace('{"agent"', '{"id":"msg_zzzzzzzz","agent"', 1)
    )
    with pytest.raises(codec.DuplicateKeyError):
        codec.parse(text)


@pytest.mark.parametrize("bad", [True, "5", 5.0])
def test_strict_mode_rejects_coercible_values_for_ints(bad: Any) -> None:
    msg = load(VALID / "heartbeat--client.json")
    msg["body"]["seq"] = bad
    with pytest.raises(ModelError):
        codec.parse(json.dumps(msg))


def test_valid_insert_text_survives_escaping() -> None:
    text = (VALID / "act--insert-special-chars.json").read_text(encoding="utf-8")
    message = codec.parse(text)
    assert isinstance(message, codec.Act)
    assert message.body.args.op == "insert"
    assert message.body.args.text == 'line one\nsaid "hi" \\ a/b café 🙂'


def test_all_keys_are_lowercase_snake_case() -> None:
    pattern = re.compile(r"^[a-z][a-z0-9_]*$")

    def keys(obj: Any) -> set[str]:
        if isinstance(obj, dict):
            return set(obj) | {k for v in obj.values() for k in keys(v)}
        if isinstance(obj, list):
            return {k for v in obj for k in keys(v)}
        return set()

    for path in valid():
        assert all(pattern.match(k) for k in keys(load(path))), path.name


@pytest.mark.parametrize(("field", "value"), [("id", "msg_abcdefgh\n"), ("agent", "agt_x\n")])
def test_trailing_newline_rejected_by_models_too(field: str, value: str) -> None:
    msg = load(VALID / "overlay.json")  # "any"-scope type: only the pattern can reject the agent
    msg[field] = value
    assert not validator("overlay").is_valid(msg)
    assert (field,) in model_error_locs(json.dumps(msg))


def test_observation_element_cap_is_400_in_schema_and_model() -> None:
    msg = load(VALID / "observation.json")
    element = msg["body"]["elements"][0]
    for count, ok in [(400, True), (401, False)]:
        msg["body"]["elements"] = [{**element, "ref": f"e{i}"} for i in range(count)]
        assert validator("observation").is_valid(msg) == ok
        if ok:
            codec.parse(json.dumps(msg))
        else:
            assert ("body", "elements") in model_error_locs(json.dumps(msg))


def test_bring_back_done_fixtures_cover_every_left_alone_reason() -> None:
    """F053 (v1.5): one valid fixture per closed `left_alone` reason; never free text, never a bundle id."""
    reasons = defs()["bring_back_done"]["properties"]["reason"]["anyOf"][0]["enum"]
    assert set(reasons) == {"user_moved", "secure_input", "home_gone", "unknown_front"}
    seen = {load(p)["body"]["reason"] for p in valid() if type_of(p) == "bring_back_done"}
    assert seen == set(reasons) | {None}
    assert "home_bundle_id" not in defs()["bring_back_done"]["properties"]

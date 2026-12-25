"""F001: the v1 message envelope schema and its golden fixtures (docs/sprints/F001.md)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).parents[2]
SCHEMA_PATH = ROOT / "protocol/schema/envelope.schema.json"
ENVELOPE_VALID = ROOT / "protocol/fixtures/envelope/valid"
ENVELOPE_INVALID = ROOT / "protocol/fixtures/envelope/invalid"
TYPED_VALID = ROOT / "protocol/fixtures/valid"  # per-type fixtures, filled by F002
PLAN = ROOT / "docs/plan.md"

# Each invalid fixture must fail for exactly these (validator keyword, JSON path) reasons.
EXPECTED_ERRORS: dict[str, set[tuple[str, str]]] = {
    "envelope-extra-property.json": {("additionalProperties", "")},
    "envelope-missing-agent.json": {("required", "")},
    "envelope-v-2.json": {("const", "v")},
    "envelope-v-0.json": {("const", "v")},
    "envelope-v-true.json": {("type", "v"), ("const", "v")},
    "envelope-id-no-prefix.json": {("pattern", "id")},
    "envelope-id-too-short.json": {("pattern", "id")},
    "envelope-id-too-long.json": {("pattern", "id")},
    "envelope-type-unknown.json": {("enum", "type")},
    "envelope-type-not-string.json": {("type", "type"), ("enum", "type")},
    "envelope-ts-negative.json": {("minimum", "ts_ns")},
    "envelope-ts-string.json": {("type", "ts_ns")},
    "envelope-ts-over-int64.json": {("maximum", "ts_ns")},
    "envelope-ts-float.json": {("type", "ts_ns")},
    "envelope-body-array.json": {("type", "body")},
    "envelope-body-null.json": {("type", "body")},
    "envelope-agent-no-prefix.json": {("pattern", "agent")},
    "envelope-agent-illegal-chars.json": {("pattern", "agent")},
    "envelope-empty-object.json": {("required", "")},
    "envelope-id-trailing-newline.json": {("pattern", "id")},
    "envelope-agent-trailing-newline.json": {("pattern", "agent")},
}


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    dupes = {k for k in keys if keys.count(k) > 1}
    if dupes:
        raise ValueError(f"duplicate JSON keys: {sorted(dupes)}")
    return dict(pairs)


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)


def canonical(obj: Any) -> str:
    """Canonical JSON for protocol fixtures (defined in docs/sprints/F001.md, used by F002/F003)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"


def integral_floats(obj: Any, path: str = "") -> list[str]:
    """Paths of numbers written with a fraction or exponent but holding a whole value (e.g. 1.0, 5e0).

    Canonical JSON writes integers without a fraction. JSON Schema counts 1.0 as an integer and
    Python round-trips it as "1.0", so neither the schema nor the byte comparison catches it.
    """
    if isinstance(obj, float) and obj.is_integer():
        return [path or "<root>"]
    if isinstance(obj, dict):
        return [p for k, v in obj.items() for p in integral_floats(v, f"{path}/{k}")]
    if isinstance(obj, list):
        return [p for i, v in enumerate(obj) for p in integral_floats(v, f"{path}/{i}")]
    return []


def canonical_problems(text: str) -> list[str]:
    obj = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    problems = [f"whole number written as a float at {p}" for p in integral_floats(obj)]
    if text != canonical(obj):
        problems.append("not byte-identical to canonical form")
    return problems


def validator() -> Draft202012Validator:
    return Draft202012Validator(load(SCHEMA_PATH))


def errors(instance: Any) -> set[tuple[str, str]]:
    found = validator().iter_errors(instance)
    return {(str(e.validator), "/".join(str(p) for p in e.absolute_path)) for e in found}


def fixtures(*dirs: Path) -> list[Path]:
    return sorted(p for d in dirs for p in d.glob("*.json"))


def plan_message_types() -> set[str]:
    """Message types from the Type column of the table in plan.md section 3."""
    text = PLAN.read_text(encoding="utf-8")
    heading = "**Message types (v1).**"
    assert heading in text, f"plan.md section 3 must keep the {heading!r} heading followed by the table"
    table = text.split(heading, 1)[1].split("\n\n", 2)[1]
    types: set[str] = set()
    for row in table.splitlines()[2:]:
        type_cell = row.split("|")[2]
        types.update(re.findall(r"`([a-z_]+)`", type_cell))
    return types


def test_schema_is_valid_2020_12() -> None:
    Draft202012Validator.check_schema(load(SCHEMA_PATH))


def test_type_enum_matches_plan_message_table() -> None:
    enum = set(load(SCHEMA_PATH)["properties"]["type"]["enum"])
    assert (
        len(plan_message_types()) == 40
    )  # F053 v1.5, F102 v1.7, F185 v1.9, F191 v1.12: two each; v1.15 six; v1.23 three; v1.24 two
    assert {"listen", "listen_status"} <= plan_message_types()
    assert enum == plan_message_types()


def test_fixture_counts_guard_against_empty_parametrisation() -> None:
    assert len(fixtures(ENVELOPE_VALID)) >= 4
    assert len(fixtures(ENVELOPE_INVALID)) == len(EXPECTED_ERRORS) == 21


@pytest.mark.parametrize("path", fixtures(ENVELOPE_VALID, TYPED_VALID), ids=lambda p: p.name)
def test_valid_fixture_passes(path: Path) -> None:
    assert errors(load(path)) == set()


@pytest.mark.parametrize("path", fixtures(ENVELOPE_VALID, TYPED_VALID), ids=lambda p: p.name)
def test_valid_fixture_is_canonical(path: Path) -> None:
    assert canonical_problems(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("path", fixtures(ENVELOPE_VALID, TYPED_VALID), ids=lambda p: p.name)
def test_valid_fixture_envelope_integers_are_ints(path: Path) -> None:
    obj = load(path)
    assert type(obj["v"]) is int
    assert type(obj["ts_ns"]) is int


@pytest.mark.parametrize(
    "text",
    [
        '{"agent":"agt_x","body":{},"id":"msg_abcdefgh","ts_ns":5,"type":"act","v":1.0}\n',
        '{"agent":"agt_x","body":{},"id":"msg_abcdefgh","ts_ns":5.0,"type":"act","v":1}\n',
        '{"agent":"agt_x","body":{"n":2e0},"id":"msg_abcdefgh","ts_ns":5,"type":"act","v":1}\n',
    ],
)
def test_whole_numbers_written_as_floats_are_not_canonical(text: str) -> None:
    assert any("whole number written as a float" in p for p in canonical_problems(text))


def test_real_fractions_in_bodies_stay_canonical() -> None:
    text = '{"agent":"agt_x","body":{"conf":0.5},"id":"msg_abcdefgh","ts_ns":5,"type":"act","v":1}\n'
    assert canonical_problems(text) == []


@pytest.mark.parametrize("path", fixtures(ENVELOPE_INVALID), ids=lambda p: p.name)
def test_invalid_fixture_fails_for_its_stated_reason(path: Path) -> None:
    assert path.name in EXPECTED_ERRORS, f"add {path.name} to EXPECTED_ERRORS with its reason"
    assert errors(load(path)) == EXPECTED_ERRORS[path.name]


def test_every_expected_error_has_a_fixture() -> None:
    assert set(EXPECTED_ERRORS) == {p.name for p in fixtures(ENVELOPE_INVALID)}


def test_extra_top_level_property_rejected() -> None:
    assert ("additionalProperties", "") in errors(load(ENVELOPE_INVALID / "envelope-extra-property.json"))


def test_missing_agent_rejected() -> None:
    errs = validator().iter_errors(load(ENVELOPE_INVALID / "envelope-missing-agent.json"))
    assert any(e.validator == "required" and "'agent'" in e.message for e in errs)


def test_v2_rejected_by_v1_schema() -> None:
    assert ("const", "v") in errors(load(ENVELOPE_INVALID / "envelope-v-2.json"))


def test_duplicate_keys_are_refused_when_loading() -> None:
    with pytest.raises(ValueError, match="duplicate JSON keys"):
        json.loads('{"v":1,"v":1}', object_pairs_hook=_no_duplicate_keys)

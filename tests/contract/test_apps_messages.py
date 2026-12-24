"""F191 steps 4 and 5 (protocol v1.12, docs/sprints/F191.md § 3): `apps` (brain -> client) and `apps_result`
(client -> brain), agent-scoped, closed bodies, strict on both sides; the worst-case answer fits the frame
cap. test_messages checks every fixture generically; this file names the F191 set and its extra rules."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from contract.apps_expectations import APPS_EXPECTED
from contract.test_messages import load, schema_errors, validator
from hc.server import hello
from hc.wire import codec, directions
from unit.wire.apps_worst import worst_case_line

ROOT = Path(__file__).parents[2]
VALID = ROOT / "protocol/fixtures/valid"
INVALID = ROOT / "protocol/fixtures/invalid"
CHANGELOG = ROOT / "protocol/CHANGELOG.md"
FRAME_CAP = 4 * 1024 * 1024  # the client's line cap, the `\n` included (CHANGELOG v1)
VALID_NAMES = ["apps", "apps--private-app", "apps_result--listed", "apps_result--listed-empty",
               "apps_result--truncated", "apps_result--refused-private-mode", "apps_result--name-null",
               "apps_result--two-pids", "apps_result--running-only"]  # fmt: skip


def test_the_fixture_set_is_the_contracts() -> None:
    assert {p.stem for p in VALID.glob("apps*.json")} == set(VALID_NAMES)
    assert {p.stem for p in INVALID.glob("apps*.json")} == set(APPS_EXPECTED)
    assert len(APPS_EXPECTED) == 26


@pytest.mark.parametrize("name", VALID_NAMES)
def test_valid_fixtures_round_trip(name: str) -> None:
    text = (VALID / f"{name}.json").read_text(encoding="utf-8")
    assert schema_errors(VALID / f"{name}.json") == set()
    assert codec.dump(codec.parse(text)) == text


@pytest.mark.parametrize("name", sorted(APPS_EXPECTED))
def test_invalid_fixtures_refused(name: str) -> None:
    path = INVALID / f"{name}.json"
    assert schema_errors(path) != set()
    with pytest.raises(ValidationError):
        codec.parse(path.read_text(encoding="utf-8"))


def test_models_are_agent_scoped_and_typed() -> None:
    request = codec.parse((VALID / "apps.json").read_text(encoding="utf-8"))
    answer = codec.parse((VALID / "apps_result--listed.json").read_text(encoding="utf-8"))
    assert isinstance(request, codec.Apps) and request.body.private_app is None
    assert isinstance(answer, codec.AppsResult) and answer.body.status == "listed"
    assert [a.bundle_id for a in answer.body.apps] == ["com.apple.Safari", "com.google.Chrome"]


def test_directions() -> None:
    assert "apps" in directions.BRAIN_TO_CLIENT - directions.CLIENT_TO_BRAIN
    assert "apps_result" in directions.CLIENT_TO_BRAIN - directions.BRAIN_TO_CLIENT
    assert "apps" in directions.BRAIN_SESSION and "apps_result" in directions.CLIENT_SESSION


def test_minor_is_at_least_12() -> None:  # pointer-click v1.13, return-smart v1.14 moved it on
    assert hello.PROTOCOL_MINOR == 21
    for name in ("hello", "hello_ok", "hello--test-harness"):
        assert load(VALID / f"{name}.json")["body"]["minor"] == 21


def test_changelog_records_v1_12() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## v1.12", 1)
    assert len(section) == 2, "protocol/CHANGELOG.md needs a '## v1.12' section (F191)"
    body = section[1].split("\n## ", 1)[0]
    for needle in ("apps_result", "private_app", "truncated", "lockstep", "2,000", "no paths"):
        assert needle in body, needle


def test_a_paths_key_is_refused_everywhere() -> None:
    """No paths, icons or versions cross the wire (D3): every object is closed."""
    base: dict[str, Any] = load(VALID / "apps_result--listed.json")
    for extra in ("path", "icon", "version"):
        message = json.loads(json.dumps(base))
        message["body"]["apps"][0][extra] = "x"
        assert not validator("apps_result").is_valid(message)
        with pytest.raises(ValidationError):
            codec.parse(json.dumps(message))


def test_worst_case_message_under_frame_cap() -> None:
    line = worst_case_line()
    assert len(line.encode("utf-8")) < FRAME_CAP
    assert validator("apps_result").is_valid(json.loads(line))
    message = codec.parse(line)
    assert isinstance(message, codec.AppsResult) and len(message.body.apps) == 2000
    assert all(len(app.pids) == 16 and len(app.bundle_id) == 255 for app in message.body.apps)
    assert codec.dump(message) == line  # canonical on the Python side as well


def test_name_cap_counts_code_points() -> None:
    """maxLength counts scalars on both sides: 128 astral characters pass, 129 don't."""
    base: dict[str, Any] = load(VALID / "apps_result--listed.json")
    for name, ok in (("\U0001f600" * 128, True), ("\U0001f600" * 129, False)):
        message = json.loads(json.dumps(base))
        message["body"]["apps"][0]["name"] = name
        assert validator("apps_result").is_valid(message) is ok
        if ok:
            codec.parse(json.dumps(message))
        else:
            with pytest.raises(ValidationError):
                codec.parse(json.dumps(message))

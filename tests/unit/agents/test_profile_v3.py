"""F053 (contract Rev 1 § 1.6, ADR 0012 amendment): profile schema 3 adds the per-agent "ask before bringing
apps forward" toggle. Q11: off by default (bring-forward is on, always disclosed). Older files migrate in
memory; the toggle is an exact bool."""

from typing import Any

import pytest

from hc.agents import CLI_PROFILE, loads, parse_profile
from hc.agents.migrate import MIGRATIONS, SCHEMA_VERSION, v2_to_v3
from hc.agents.schema import to_dict, to_json
from unit.agents.support import AID, full, refused


def v3(**changes: Any) -> dict[str, Any]:
    data = {**full(), "schema": 3, "ask_before_bring_forward": False}
    data.update(changes)
    return data


def test_schema_is_three_and_two_migrates() -> None:
    assert SCHEMA_VERSION == 3 and set(MIGRATIONS) == {1, 2}
    assert v2_to_v3(full()) == {**full(), "schema": 3, "ask_before_bring_forward": False}


def test_q11_default_is_off_for_every_older_file_and_the_builtin() -> None:
    assert parse_profile(full(), file_id=AID).ask_before_bring_forward is False
    assert CLI_PROFILE.ask_before_bring_forward is False


def test_v3_round_trips_the_toggle() -> None:
    p = parse_profile(v3(ask_before_bring_forward=True), file_id=AID)
    assert p.ask_before_bring_forward is True
    assert to_dict(p)["schema"] == 3 and to_dict(p)["ask_before_bring_forward"] is True
    assert parse_profile(loads(to_json(p)), file_id=AID) == p


@pytest.mark.parametrize("value", [1, 0, "true", None, [], {}])
def test_the_toggle_is_an_exact_bool(value: object) -> None:
    refused(v3(ask_before_bring_forward=value), TYPE_MESSAGE)


def test_v2_files_may_not_carry_the_v3_field() -> None:
    refused({**full(), "ask_before_bring_forward": True}, UNKNOWN_MESSAGE)


def test_v3_needs_the_field() -> None:
    data = v3()
    del data["ask_before_bring_forward"]
    refused(data, MISSING_MESSAGE)


TYPE_MESSAGE = "agent profile ask_before_bring_forward: wrong type"
UNKNOWN_MESSAGE = "agent profile: unknown field"
MISSING_MESSAGE = "agent profile ask_before_bring_forward: missing"

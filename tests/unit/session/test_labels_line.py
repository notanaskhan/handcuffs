"""F188 test step 5 (contract D6, Rev 1 item 4, Rev 2 item 6): the labels line from fixed text, and the app
channel's `state.labels` (1.6): exactly `sends` and `spends`, both bools, from the labels the gate uses."""

import json
from pathlib import Path

import pytest

from hc.app import channel
from hc.safety.labels import Labels
from hc.session import run_text as text
from unit.safety.smooth_support import AGENT

FIXTURES = Path(__file__).parents[3] / "protocol/app/fixtures"


@pytest.mark.parametrize(
    ("sends", "spends", "line"),
    [(True, True, "Sends: on (asks once) · Spends: on (asks once)"),
     (True, False, "Sends: on (asks once) · Spends: off"),
     (False, True, "Sends: off · Spends: on (asks once)"),
     (False, False, "Sends: off · Spends: off")],
)  # fmt: skip
def test_labels_line_for_every_combination(sends: bool, spends: bool, line: str) -> None:
    labels = Labels(agent=AGENT, reads=True, types=True, sends=sends, spends=spends)
    assert text.labels_line(labels) == line


def test_labels_line_reads_only_exact_true() -> None:
    assert text.labels_line(None) == "Sends: off · Spends: off"
    assert text.labels_line(Labels(agent=None, sends=True, spends=True)) == "Sends: off · Spends: off"


def test_state_labels_encode_to_the_fixture_bytes() -> None:
    state = channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli",
                          labels=channel.LabelsInfo(sends=True, spends=True))  # fmt: skip
    assert channel.encode_state(state) == (FIXTURES / "valid/state_labels.json").read_bytes()
    off = channel.State(seq=2, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli",
                        labels=channel.LabelsInfo(sends=True, spends=False))  # fmt: skip
    assert json.loads(channel.encode_state(off))["body"]["labels"] == {"sends": True, "spends": False}


@pytest.mark.parametrize("bad", [1, "true", None])
def test_a_non_bool_label_is_never_encoded(bad: object) -> None:
    state = channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli",
                          labels=channel.LabelsInfo(sends=True, spends=bad))  # type: ignore[arg-type]  # fmt: skip
    with pytest.raises(ValueError):
        channel.encode_state(state)


def test_the_invalid_label_fixtures_exist() -> None:
    names = {"state_labels_missing_spends.json", "state_labels_extra_key.json", "state_labels_not_bool.json",
             "state_labels_null.json"}  # fmt: skip
    assert names <= {p.name for p in (FIXTURES / "invalid").iterdir()}


def test_the_schema_names_channel_1_6() -> None:
    schema = json.loads((FIXTURES.parent / "app-channel.schema.json").read_text(encoding="utf-8"))
    assert "v1.6" in schema["title"] and "state.labels" in schema["description"]
    labels = schema["$defs"]["state"]["properties"]["body"]["properties"]["labels"]
    assert labels["required"] == ["sends", "spends"] and labels["additionalProperties"] is False

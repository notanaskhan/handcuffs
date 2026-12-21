"""F120 app channel 1.4 (contract § 0.4, T11): `state.live_block` (only when set), `ended{live_refused}` and the
two Live progress kinds encode to the fixture bytes; an unknown block is never encoded."""

from pathlib import Path

import pytest

from hc.app import channel
from hc.app.task_messages import Progress, encode_progress

FIXTURES = Path(__file__).parents[3] / "protocol/app/fixtures"


def test_live_block_state_and_live_refused_encode_to_the_fixture_bytes() -> None:
    blocked = channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli",
                            live_block="stop_gesture")  # fmt: skip
    live = channel.State(seq=3, phase="ready", mode="live", agent_id="agt_cli", agent_name="cli")
    assert channel.encode_state(blocked) == (FIXTURES / "valid/state_live_block.json").read_bytes()
    assert channel.encode_state(live) == (FIXTURES / "valid/state_live.json").read_bytes()
    assert channel.encode_ended("live_refused") == (FIXTURES / "valid/ended_live_refused.json").read_bytes()


def test_an_unknown_live_block_is_never_encoded() -> None:
    state = channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli",
                          live_block="secure")  # type: ignore[arg-type]  # fmt: skip
    with pytest.raises(ValueError):
        channel.encode_state(state)


@pytest.mark.parametrize(("kind", "step", "verb", "label", "name"),
                         [("acting", 1, "tap", "Add", "progress_acting"),
                          ("asking", 2, "put", None, "progress_asking")])  # fmt: skip
def test_live_progress_kinds_encode_to_the_fixture_bytes(kind: str, step: int, verb: str, label: str | None,
                                                        name: str) -> None:  # fmt: skip
    progress = Progress(task="tsk_A1b2C3d4E5f6G7h8", agent="agt_cli", app="com.apple.Notes", step=step,
                        verb=verb, kind=kind, label=label)  # type: ignore[arg-type]  # fmt: skip
    assert encode_progress(progress) == (FIXTURES / f"valid/{name}.json").read_bytes()

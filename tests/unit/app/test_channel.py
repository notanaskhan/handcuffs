"""F101 app channel codec (hc.app.channel): strict, total decoding; canonical encoding equal to the
fixtures."""

import json
from pathlib import Path

import pytest

from hc.app import channel

FIXTURES = Path(__file__).parents[3] / "protocol/app/fixtures"
VALID = sorted((FIXTURES / "valid").glob("*.json"))
INVALID = sorted((FIXTURES / "invalid").glob("*.json"))


def test_fixture_sets_are_not_empty() -> None:
    assert len(VALID) >= 6 and len(INVALID) >= 12


APP_TYPES = ("task", "stop", "bye", "listen", "confirm_view", "confirm_reply")  # F153: the pop-up's two (1.3)
APP_TO_BRAIN = [p for p in VALID if json.loads(p.read_text())["type"] in APP_TYPES]


@pytest.mark.parametrize("path", APP_TO_BRAIN, ids=lambda p: p.stem)
def test_valid_app_messages_decode(path: Path) -> None:
    message = channel.decode(path.read_bytes().rstrip(b"\n"))
    assert type(message).__name__.lower() == json.loads(path.read_text())["type"].replace("_", "")


def test_task_fields() -> None:
    message = channel.decode((FIXTURES / "valid/task.json").read_bytes().rstrip(b"\n"))
    assert message == channel.Task(
        id="tsk_A1b2C3d4E5f6G7h8", text="Add bread to the list", app="com.apple.Notes"
    )


@pytest.mark.parametrize("path", INVALID, ids=lambda p: p.stem)
def test_invalid_lines_are_refused(path: Path) -> None:
    with pytest.raises(channel.ChannelError):
        channel.decode(path.read_bytes().rstrip(b"\n"))


@pytest.mark.parametrize(
    "line",
    [b"", b"null", b"[]", b"\xff\xfe", b'{"v":1,"type":"stop","body":{},"v":1}',
     b'{"v":1.0,"type":"stop","body":{}}', b'{"v":1,"type":"task","body":{"text":NaN,"app":"a"}}',
     b'{"v":1,"type":"state","body":{}}', b'{"v":1,"type":"ended","body":{"reason":"stopped"}}',
     b'{"v":1,"type":"task","body":{"text":"x","app":""}}',
     b'{"v":1,"type":"task","body":{"id":"tsk_A1b2C3d4E5f6G7h8\\n","text":"x","app":"a"}}',
     b'{"v":1,"type":"task","body":{"id":5,"text":"x","app":"a"}}',
     b'{"v":1,"type":"progress","body":{}}', b'{"v":1,"type":"result","body":{}}'],
)  # fmt: skip
def test_other_bad_lines(line: bytes) -> None:
    with pytest.raises(channel.ChannelError):
        channel.decode(line)


def test_a_line_over_the_limit_is_refused_before_parsing() -> None:
    with pytest.raises(channel.ChannelError, match="too long"):
        channel.decode(b" " * (channel.MAX_LINE + 1))


def test_error_text_never_carries_the_value() -> None:
    with pytest.raises(channel.ChannelError) as err:
        channel.decode(b'{"v":1,"type":"task","body":{"text":"","app":"SECRET-CANARY"}}')
    assert "SECRET-CANARY" not in str(err.value)


def test_state_and_ended_encode_to_the_fixture_bytes() -> None:
    ready = channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli")
    working = channel.State(seq=2, phase="working", mode="rehearsal", agent_id="agt_cli", agent_name="cli",
                            app=channel.AppInfo(bundle_id="com.apple.Notes", name="Notes"))  # fmt: skip
    assert channel.encode_state(ready) == (FIXTURES / "valid/state_ready.json").read_bytes()
    assert channel.encode_state(working) == (FIXTURES / "valid/state_working.json").read_bytes()
    assert channel.encode_ended("stopped") == (FIXTURES / "valid/ended_stopped.json").read_bytes()


@pytest.mark.parametrize(
    "state",
    [channel.State(seq=-1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli"),
     channel.State(seq=1, phase="armed", mode="rehearsal", agent_id="agt_cli", agent_name="cli"),  # type: ignore[arg-type]
     channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="cli", agent_name="cli"),
     channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli",
                   app=channel.AppInfo(bundle_id="bad id\n", name="x"))],
)  # fmt: skip
def test_invalid_states_are_never_encoded(state: channel.State) -> None:
    with pytest.raises(ValueError):
        channel.encode_state(state)

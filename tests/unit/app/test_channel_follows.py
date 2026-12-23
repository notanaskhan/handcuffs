"""task-stream (app channel 1.12): `task.follows`, the running task this speech continues."""

import pytest

from hc.app import channel
from unit.app.test_channel import FIXTURES


def test_a_task_that_follows_another_decodes_with_its_id() -> None:
    message = channel.decode((FIXTURES / "valid/task_follows.json").read_bytes().rstrip(b"\n"))
    assert message == channel.Task(id="tsk_Z9y8X7w6V5u4T3s2", text="then search for cats",
                                   app="com.apple.Safari", follows="tsk_A1b2C3d4E5f6G7h8")  # fmt: skip


def test_a_plain_task_follows_nothing() -> None:
    message = channel.decode((FIXTURES / "valid/task.json").read_bytes().rstrip(b"\n"))
    assert isinstance(message, channel.Task) and message.follows is None


@pytest.mark.parametrize("follows", [b'"tsk_Z9y8X7w6V5u4T3s2"', b"5", b'""', b'"tsk_A1b2C3d4E5f6G7h8\\n"'])
def test_a_bad_follows_is_refused(follows: bytes) -> None:
    line = (b'{"v":1,"type":"task","body":{"id":"tsk_Z9y8X7w6V5u4T3s2","text":"x","app":"a","follows":'
            + follows + b"}}")  # fmt: skip
    with pytest.raises(channel.ChannelError):
        channel.decode(line)

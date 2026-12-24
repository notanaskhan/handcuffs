"""ADR 0083: the client's mic echo mode (`listen_status.echo`) reaches the app as `mic.echo` on `listening` only,
as a closed value; anything else is refused before it is sent."""

import pytest

from hc.app import voice_messages as vm
from unit.app.test_voice_relay import UTT, World


@pytest.mark.asyncio
async def test_listening_carries_the_echo_mode_and_later_states_do_not() -> None:
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None, "cancelled")
    w.relay.client_status(UTT, "listening", None, "raw")  # a mid-utterance fallback
    w.relay.client_status(UTT, "finishing", None, "cancelled")  # never carried off `listening`
    w.relay.client_status(UTT, "finished", None, None)
    assert [(m.state, m.echo) for m in w.mics] == [
        ("listening", "cancelled"), ("listening", "raw"), ("finishing", None), ("finished", None)]  # fmt: skip


@pytest.mark.asyncio
async def test_a_status_without_echo_still_passes() -> None:
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    assert [(m.state, m.echo) for m in w.mics] == [("listening", None)]


def test_echo_is_encoded_and_checked() -> None:
    line = vm.encode_mic(vm.Mic(id=UTT, state="listening", reason=None, echo="cancelled"))
    assert b'"echo":"cancelled"' in line
    assert b'"echo":null' in vm.encode_mic(vm.Mic(id=UTT, state="finished", reason=None))
    with pytest.raises(ValueError):
        vm.encode_mic(vm.Mic(id=UTT, state="listening", reason=None, echo="on"))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        vm.encode_mic(vm.Mic(id=UTT, state="finished", reason=None, echo="raw"))

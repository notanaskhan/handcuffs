"""F102 app channel v1.2, brain side (ADR 0043): `listen` decodes strictly; `mic` and `heard` encode to the
shared fixture bytes; anything out of range is refused, never sent or truncated; no live or confirm field."""

import json
from pathlib import Path

import pytest

from hc.app import channel
from hc.app import voice_messages as vm

FIXTURES = Path(__file__).parents[3] / "protocol/app/fixtures"
UTT = "utt_K3m9Q2x7Z1b5N8c4V6d0"


def raw(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def body(name: str) -> dict[str, object]:
    return dict(json.loads(raw(name))["body"])


@pytest.mark.parametrize(
    ("name", "op", "app"),
    [
        ("listen_start", "start", "com.apple.Notes"),
        ("listen_end", "end", None),
        ("listen_cancel", "cancel", None),
    ],
)
def test_listen_decodes(name: str, op: str, app: str | None) -> None:
    message = channel.decode(raw(f"valid/{name}.json").rstrip(b"\n"))
    assert message == channel.Listen(id=UTT, op=op, app=app)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "line",
    [b'{"v":1,"type":"listen","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","op":"start","app":"a b"}}',
     b'{"v":1,"type":"listen","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0\\n","op":"end","app":null}}',
     b'{"v":1,"type":"listen","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","op":"end"}}',
     b'{"v":1,"type":"listen","body":{"id":5,"op":"end","app":null}}',
     b'{"v":1,"type":"mic","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","state":"listening","reason":null}}',
     b'{"v":1,"type":"heard","body":{"id":"utt_K3m9Q2x7Z1b5N8c4V6d0","final":true,"text":"yes"}}'],
)  # fmt: skip
def test_bad_listen_lines_and_brain_messages_are_refused(line: bytes) -> None:
    with pytest.raises(channel.ChannelError):
        channel.decode(line)


def test_a_refusal_never_echoes_the_value() -> None:
    canary = "CANARYVOICE_DECODE_51f0"
    line = json.dumps({"v": 1, "type": "listen", "body": {"id": canary, "op": "start", "app": "x"}}).encode()
    with pytest.raises(channel.ChannelError) as info:
        channel.decode(line)
    assert canary not in str(info.value)


MIC_FIXTURES = sorted(p.stem for p in (FIXTURES / "valid").glob("mic_*.json"))
HEARD_FIXTURES = sorted(p.stem for p in (FIXTURES / "valid").glob("heard_*.json"))


def test_fixture_sets() -> None:
    assert len(MIC_FIXTURES) >= 15 and len(HEARD_FIXTURES) == 3


@pytest.mark.parametrize("name", MIC_FIXTURES)
def test_mic_encodes_to_the_fixture_bytes(name: str) -> None:
    fields = body(f"valid/{name}.json")
    assert vm.encode_mic(vm.Mic(**fields)) == raw(f"valid/{name}.json")  # type: ignore[arg-type]


@pytest.mark.parametrize("name", HEARD_FIXTURES)
def test_heard_encodes_to_the_fixture_bytes(name: str) -> None:
    fields = body(f"valid/{name}.json")
    assert vm.encode_heard(vm.Heard(**fields)) == raw(f"valid/{name}.json")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "mic",
    [vm.Mic(id="utt_short", state="listening", reason=None),
     vm.Mic(id=UTT, state="armed", reason=None),  # type: ignore[arg-type]
     vm.Mic(id=UTT, state="refused", reason=None),
     vm.Mic(id=UTT, state="finished", reason="busy"),
     vm.Mic(id=UTT, state="refused", reason="nope")],  # type: ignore[arg-type]
)  # fmt: skip
def test_bad_mic_is_refused(mic: vm.Mic) -> None:
    with pytest.raises(ValueError):
        vm.encode_mic(mic)


@pytest.mark.parametrize(
    "heard",
    [vm.Heard(id="utt_short", final=True, text="x"), vm.Heard(id=UTT, final=True, text="x" * 4001),
     vm.Heard(id=UTT, final=1, text="x")],  # type: ignore[arg-type]
)  # fmt: skip
def test_bad_heard_is_refused(heard: vm.Heard) -> None:
    with pytest.raises(ValueError):
        vm.encode_heard(heard)


def test_terminal_states() -> None:
    assert {"listening", "finishing", "max_duration"}.isdisjoint(vm.TERMINAL)
    terminal = {"finished", "cancelled", "stopped", "timed_out", "speech_failed", "audio_failed", "refused"}
    assert set(vm.TERMINAL) == terminal


def test_the_reason_enums_cover_the_client_wire_and_the_brain_reasons() -> None:
    from typing import get_args

    from hc.wire.session import ListenRefusal, ListenState

    brain = {"stt_not_on_device", "routing_unavailable", "no_client_voice"}
    assert set(get_args(ListenRefusal)) | brain == set(vm.REASONS)
    assert get_args(ListenState) == vm.STATES  # hc.app keeps its own copy (it may not import wire)
    assert get_args(ListenRefusal) == get_args(vm.ListenRefusal)

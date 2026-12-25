"""ADR 0088 hc.session.cloud_voice / voice_support: the app tree's cloud speech wiring, offline."""

import asyncio
import base64
import json
from typing import Any

import pytest

from hc.app import channel
from hc.app.voice import VoiceRelay
from hc.core.clock import FakeClock
from hc.providers.routing_config import parse_routing
from hc.session import cloud_voice
from hc.session import voice_support as vs
from hc.wire import codec
from unit.audio.test_cloud_speech import FakeProvider, settle
from unit.session.test_voice_support import PLANNER, UTT, loader

CLOUD = {"planner": PLANNER, "stt": {"provider": "deepgram", "mode": "cloud"}}
OFF = {"planner": PLANNER, "stt": {"provider": "deepgram"}}


def test_voice_route_for_deepgram() -> None:
    assert vs.voice_route(loader(CLOUD)) == "cloud"
    assert vs.voice_route(loader(OFF)) == "on_device"


def test_listen_message_carries_stream_on_start_only() -> None:
    start = vs.listen_message(UTT, "start", ts_ns=5, stream=True)
    assert start.body.stream is True
    assert codec.parse(codec.dump(start)) == start
    assert vs.listen_message(UTT, "end", ts_ns=5, stream=True).body.stream is False
    assert vs.listen_message(UTT, "start", ts_ns=5).body.stream is False


def relay(heard: list[Any]) -> VoiceRelay:
    return VoiceRelay(mic=lambda _m: None, heard=heard.append, route="cloud", stopped=lambda: False,
                      warm=lambda _a: None)  # fmt: skip


async def to_client(_utt: str, _op: str) -> bool:
    return True


def audio(kind: str, body: dict[str, Any]) -> Any:
    line = {"agent": "agt_session", "id": "msg_00000000audio", "ts_ns": 1, "type": kind, "v": 1, "body": body}
    return codec.parse(json.dumps(line))


@pytest.mark.asyncio
async def test_attach_routes_audio_to_the_provider() -> None:
    heard: list[Any] = []
    r = relay(heard)
    provider = FakeProvider()
    voice = cloud_voice.attach(r, parse_routing(CLOUD).route("stt"), clock=FakeClock(), eager=lambda _t: None,
                               provider=provider)  # fmt: skip
    assert voice is not None and r.merge is not None
    r.bind(to_client, client_voice=True)
    r.listen(channel.Listen(id=UTT, op="start", app="x"))
    await r.settle()
    assert r.streams(UTT)
    pcm = b"\x01\x00" * 640
    handle = vs.client_voice(lambda *_a: None, lambda *_a: None, audio=voice.handle)
    handle(audio("audio_begin", {"utterance_id": UTT, "keyterms": ["Safari"]}))
    handle(audio("audio_frame", {"utterance_id": UTT, "seq": 0, "pcm": base64.b64encode(pcm).decode()}))
    handle(
        audio(
            "audio_frame", {"utterance_id": UTT, "seq": 1, "pcm": base64.b64encode(b"\x01\x02\x03").decode()}
        )
    )
    handle(audio("audio_end", {"utterance_id": UTT, "dropped": 0}))
    await settle()
    assert provider.keyterms == [["Safari"]]
    assert provider.streams[0].sent == [pcm, "END"]  # the odd-length frame was dropped
    await voice.close()
    await asyncio.sleep(0)


def test_attach_does_nothing_unless_streaming() -> None:
    r = relay([])
    assert (
        cloud_voice.attach(r, parse_routing(OFF).route("stt"), clock=FakeClock(), eager=lambda _t: None)
        is None
    )
    assert r.merge is None
    voice = cloud_voice.for_tree(r, loader(OFF), clock=FakeClock(), eager=lambda _t: None)
    voice.handle(object())  # a no-op
    assert voice.speech is None


@pytest.mark.asyncio
async def test_audio_only_for_the_open_streamed_utterance_and_recheck_per_press() -> None:  # security pass
    r = relay([])
    provider = FakeProvider()
    streaming = [True]
    voice = cloud_voice.attach(r, parse_routing(CLOUD).route("stt"), clock=FakeClock(), eager=lambda _t: None,
                               provider=provider, recheck=lambda: streaming[0])  # fmt: skip
    assert voice is not None
    handle = vs.client_voice(lambda *_a: None, lambda *_a: None, audio=voice.handle)
    handle(audio("audio_begin", {"utterance_id": UTT, "keyterms": []}))  # no open utterance: dropped
    await settle()
    assert provider.keyterms == []
    r.bind(to_client, client_voice=True)
    streaming[0] = False  # routing.toml switched to on_device
    r.listen(channel.Listen(id=UTT, op="start", app="x"))
    await r.settle()
    assert not r.streams(UTT)
    handle(audio("audio_begin", {"utterance_id": UTT, "keyterms": []}))
    await settle()
    assert provider.keyterms == []


@pytest.mark.asyncio
async def test_after_a_stop_no_more_audio_goes_out() -> None:  # re-check MEDIUM
    stop = [False]
    r = VoiceRelay(mic=lambda _m: None, heard=lambda _h: None, route="cloud", stopped=lambda: stop[0],
                   warm=lambda _a: None)  # fmt: skip
    provider = FakeProvider()
    voice = cloud_voice.attach(r, parse_routing(CLOUD).route("stt"), clock=FakeClock(), eager=lambda _t: None,
                               provider=provider)  # fmt: skip
    assert voice is not None
    r.bind(to_client, client_voice=True)
    r.listen(channel.Listen(id=UTT, op="start", app="x"))
    await r.settle()
    pcm = b"\x01\x00" * 640
    handle = vs.client_voice(lambda *_a: None, lambda *_a: None, audio=voice.handle)
    handle(audio("audio_begin", {"utterance_id": UTT, "keyterms": []}))
    handle(audio("audio_frame", {"utterance_id": UTT, "seq": 0, "pcm": base64.b64encode(pcm).decode()}))
    await settle()
    stop[0] = True
    handle(audio("audio_frame", {"utterance_id": UTT, "seq": 1, "pcm": base64.b64encode(pcm).decode()}))
    handle(audio("audio_end", {"utterance_id": UTT, "dropped": 0}))
    await settle()
    assert provider.streams[0].sent == [pcm]  # nothing after the stop, not even the end
    await voice.close()
    await asyncio.sleep(0)

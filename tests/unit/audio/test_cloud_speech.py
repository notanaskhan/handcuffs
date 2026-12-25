"""ADR 0088: the brain's cloud speech session, offline (a scripted stream stands in for Deepgram Flux)."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest

from hc.audio.cloud import CloudSpeech
from hc.core.clock import FakeClock
from hc.providers.stt_stream import StreamEvent, StreamFailed
from unit.providers.routing_helpers import load
from unit.providers.test_routing_config import PLANNER

CLOUD = '[stt]\nprovider = "deepgram"\nmode = "cloud"\n'
OFF = '[stt]\nprovider = "deepgram"\n'


class FakeStream:
    def __init__(self) -> None:
        self.sent: list[object] = []
        self.events_in: asyncio.Queue[StreamEvent | None] = asyncio.Queue()
        self.closed = False
        self.fail_send = False

    async def send(self, pcm16: bytes) -> None:
        if self.fail_send:
            raise StreamFailed("speech stream: connection lost")
        self.sent.append(pcm16)

    async def end_turn(self) -> None:
        self.sent.append("END")

    async def events(self) -> AsyncIterator[StreamEvent]:
        while True:
            event = await self.events_in.get()
            if event is None:
                return
            yield event

    async def close(self) -> None:
        self.closed = True


class FakeProvider:
    name = "deepgram"
    leaves_mac = True

    def __init__(self, fail_open: bool = False) -> None:
        self.streams: list[FakeStream] = []
        self.keyterms: list[list[str]] = []
        self.fail_open = fail_open

    async def start(self, *, keyterms: Sequence[str]) -> FakeStream:
        self.keyterms.append(list(keyterms))
        if self.fail_open:
            raise StreamFailed("speech stream: could not connect")
        stream = FakeStream()
        self.streams.append(stream)
        return stream


class Sink:
    def __init__(self) -> None:
        self.seen: list[tuple[str, str, str]] = []

    def partial(self, utt: str, text: str) -> None:
        self.seen.append(("partial", utt, text))

    def eager(self, utt: str, text: str) -> None:
        self.seen.append(("eager", utt, text))

    def final(self, utt: str, text: str) -> None:
        self.seen.append(("final", utt, text))

    def failed(self, utt: str) -> None:
        self.seen.append(("failed", utt, ""))


async def settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


def make(
    tmp: Path,
    text: str = CLOUD,
    private: str | None = None,
    provider: FakeProvider | None = None,
    **kw: object,
) -> tuple[CloudSpeech, FakeProvider, Sink]:
    provider = provider or FakeProvider()
    sink = Sink()
    route = load(tmp, PLANNER + text).route("stt")
    speech = CloudSpeech(provider, route, private_app=private, sink=sink, clock=FakeClock(), **kw)  # type: ignore[arg-type]
    return speech, provider, sink


@pytest.mark.asyncio
async def test_round_trip(tmp_path: Path) -> None:
    speech, provider, sink = make(tmp_path)
    assert speech.wanted()
    speech.begin("utt_a", ["Safari", "Sam"])
    speech.frame("utt_a", b"\x01\x00" * 4)
    speech.end("utt_a")
    await settle()
    stream = provider.streams[0]
    assert provider.keyterms == [["Safari", "Sam"]]
    assert stream.sent == [b"\x01\x00" * 4, "END"]
    for event in (
        StreamEvent("partial", "open"),
        StreamEvent("eager", "open safari"),
        StreamEvent("resumed", "open safari and"),
        StreamEvent("final", "open safari and notes"),
    ):
        stream.events_in.put_nowait(event)
    await settle()
    assert sink.seen == [
        ("partial", "utt_a", "open"),
        ("eager", "utt_a", "open safari"),
        ("partial", "utt_a", "open safari and"),
        ("final", "utt_a", "open safari and notes"),
    ]
    assert "utt_a" in speech.terminal
    # the stream stays open for the next utterance
    speech.begin("utt_b", [])
    speech.frame("utt_b", b"\x02\x00")
    await settle()
    assert len(provider.streams) == 1 and stream.sent[-1] == b"\x02\x00"
    await speech.close()
    assert stream.closed


@pytest.mark.asyncio
async def test_private_mode_and_on_device_refuse(tmp_path: Path) -> None:
    for text, private in ((CLOUD, "com.example.private"), (OFF, None)):
        speech, provider, sink = make(tmp_path, text, private)
        assert not speech.wanted()
        speech.begin("utt_a", [])
        speech.frame("utt_a", b"\x00\x00")
        speech.end("utt_a")
        await settle()
        assert provider.keyterms == [] and sink.seen == []


@pytest.mark.asyncio
async def test_open_failure_falls_back(tmp_path: Path) -> None:
    speech, provider, sink = make(tmp_path, provider=FakeProvider(fail_open=True))
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x00\x00")
    speech.frame("utt_a", b"\x00\x00")
    await settle()
    assert sink.seen == [("failed", "utt_a", "")]
    speech.frame("utt_a", b"\x00\x00")  # the rest of that utterance is dropped
    await settle()
    assert len(provider.keyterms) == 1
    speech.begin("utt_b", [])  # the next utterance tries again
    speech.frame("utt_b", b"\x00\x00")
    await settle()
    assert len(provider.keyterms) == 2 and sink.seen[-1] == ("failed", "utt_b", "")


@pytest.mark.asyncio
async def test_provider_error_mid_stream(tmp_path: Path) -> None:
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x00\x00")
    await settle()
    stream = provider.streams[0]
    stream.events_in.put_nowait(StreamEvent("partial", "hello"))
    stream.events_in.put_nowait(StreamEvent("error"))
    await settle()
    assert sink.seen == [("partial", "utt_a", "hello"), ("failed", "utt_a", "")]
    assert stream.closed


@pytest.mark.asyncio
async def test_send_failure_fails_once(tmp_path: Path) -> None:
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x00\x00")
    await settle()
    provider.streams[0].fail_send = True
    speech.frame("utt_a", b"\x00\x00")
    speech.frame("utt_a", b"\x00\x00")
    await settle()
    assert sink.seen == [("failed", "utt_a", "")]


@pytest.mark.asyncio
async def test_queue_drops_oldest(tmp_path: Path) -> None:
    speech, provider, _sink = make(tmp_path, max_frames=3)
    speech.begin("utt_a", [])
    for i in range(6):  # no await: the worker hasn't run, so the queue fills
        speech.frame("utt_a", bytes([i, 0]))
    assert speech.dropped == 3
    await settle()
    assert provider.streams[0].sent == [bytes([3, 0]), bytes([4, 0]), bytes([5, 0])]


@pytest.mark.asyncio
async def test_idle_close_and_reopen(tmp_path: Path) -> None:
    speech, provider, _sink = make(tmp_path, idle_s=0.01)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x00\x00")
    await settle()
    await asyncio.sleep(0.05)
    assert provider.streams[0].closed
    speech.begin("utt_b", [])
    speech.frame("utt_b", b"\x00\x00")
    await settle()
    assert len(provider.streams) == 2 and not provider.streams[1].closed
    await speech.close()


@pytest.mark.asyncio
async def test_other_utterance_frames_ignored(tmp_path: Path) -> None:
    speech, provider, _sink = make(tmp_path)
    speech.frame("utt_x", b"\x00\x00")  # no begin
    speech.begin("utt_a", [])
    speech.frame("utt_x", b"\x09\x00")
    speech.frame("utt_a", b"\x01\x00")
    await settle()
    assert provider.streams[0].sent == [b"\x01\x00"]
    await speech.close()


def test_check_stream_reasons(tmp_path: Path) -> None:
    from hc.audio.stt import SttRefused, check_stream

    cloud = load(tmp_path, PLANNER + CLOUD).route("stt")
    off = load(tmp_path, PLANNER + OFF).route("stt")
    assert cloud is not None and off is not None
    check_stream(cloud, FakeProvider(), private_app=None)
    local = FakeProvider()
    local.leaves_mac = False
    for route, provider, private, reason in (
        (off, FakeProvider(), None, "on_device"),
        (cloud, local, None, "mismatch"),
        (cloud, FakeProvider(), "com.example.app", "private_mode"),
    ):
        with pytest.raises(SttRefused) as caught:
            check_stream(route, provider, private_app=private)
        assert caught.value.reason == reason


# --- security pass 2026-12-25 ---


@pytest.mark.asyncio
async def test_abort_with_frames_queued_sends_nothing(tmp_path: Path) -> None:  # H1
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    for _ in range(5):
        speech.frame("utt_a", b"\x01\x00")
    speech.abort("utt_a")  # before the worker ran: the queue is dropped
    speech.end("utt_a")
    await settle()
    assert all(not s.sent for s in provider.streams) and sink.seen == []


@pytest.mark.asyncio
async def test_abort_mid_stream_closes_it_and_drops_the_rest(tmp_path: Path) -> None:  # H1
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x01\x00")
    await settle()
    stream = provider.streams[0]
    for _ in range(5):
        speech.frame("utt_a", b"\x02\x00")
    speech.abort("utt_a")
    speech.frame("utt_a", b"\x03\x00")
    speech.end("utt_a")
    await settle()
    assert stream.sent == [b"\x01\x00"] and stream.closed
    stream.events_in.put_nowait(StreamEvent("final", "late"))
    await settle()
    assert sink.seen == []  # no final, and no failure either


@pytest.mark.asyncio
async def test_a_new_utterance_before_the_old_final_gets_a_fresh_stream(tmp_path: Path) -> None:  # H2
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x01\x00")
    speech.end("utt_a")
    await settle()
    old = provider.streams[0]
    speech.begin("utt_b", [])  # A's EndOfTurn hasn't come yet
    await settle()
    assert old.closed
    old.events_in.put_nowait(StreamEvent("final", "send it to everyone", 0))  # A's late final
    await settle()
    assert sink.seen == []
    speech.frame("utt_b", b"\x02\x00")
    await settle()
    assert len(provider.streams) == 2 and provider.streams[1].sent == [b"\x02\x00"]
    provider.streams[1].events_in.put_nowait(StreamEvent("final", "open notes", 0))
    await settle()
    assert sink.seen == [("final", "utt_b", "open notes")]
    await speech.close()


@pytest.mark.asyncio
async def test_a_kept_stream_drops_turns_from_before_the_new_utterance(tmp_path: Path) -> None:  # H2
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x01\x00")
    await settle()
    stream = provider.streams[0]
    stream.events_in.put_nowait(StreamEvent("final", "open safari", 0))
    await settle()
    speech.begin("utt_b", [])  # A had its final: the stream is kept
    speech.frame("utt_b", b"\x02\x00")
    stream.events_in.put_nowait(StreamEvent("partial", "open safari again", 0))  # still turn 0: A's
    stream.events_in.put_nowait(StreamEvent("final", "play jazz", 1))
    await settle()
    assert len(provider.streams) == 1 and not stream.closed
    assert sink.seen == [("final", "utt_a", "open safari"), ("final", "utt_b", "play jazz")]
    await speech.close()


@pytest.mark.asyncio
async def test_a_frame_after_the_idle_close_restarts_the_worker(tmp_path: Path) -> None:
    speech, provider, _sink = make(tmp_path, idle_s=0.01)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x01\x00")
    await settle()
    await asyncio.sleep(0.05)  # idle: the worker ended
    speech.frame("utt_a", b"\x02\x00")
    await settle()
    assert provider.streams[-1].sent[-1] == b"\x02\x00"
    await speech.close()


@pytest.mark.asyncio
async def test_nothing_of_an_utterance_goes_out_after_its_final(tmp_path: Path) -> None:  # re-check H2
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x01\x00")
    await settle()
    stream = provider.streams[0]
    stream.events_in.put_nowait(StreamEvent("final", "open safari", 0))
    await settle()
    sent = list(stream.sent)
    speech.frame("utt_a", b"\x09\x00")  # the user's tail after the provider's end of turn
    speech.end("utt_a")
    await settle()
    assert stream.sent == sent  # never opens a turn the next utterance could inherit
    assert sink.seen == [("final", "utt_a", "open safari")]
    await speech.close()


@pytest.mark.asyncio
async def test_an_error_on_a_kept_stream_is_never_filtered_by_turn(tmp_path: Path) -> None:  # re-check MEDIUM
    speech, provider, sink = make(tmp_path)
    speech.begin("utt_a", [])
    speech.frame("utt_a", b"\x01\x00")
    await settle()
    stream = provider.streams[0]
    stream.events_in.put_nowait(StreamEvent("final", "open safari", 0))
    await settle()
    speech.begin("utt_b", [])
    speech.frame("utt_b", b"\x02\x00")
    stream.events_in.put_nowait(StreamEvent("error", "", 0))
    await settle()
    assert ("failed", "utt_b", "") in sink.seen  # B falls back at once
    await speech.close()

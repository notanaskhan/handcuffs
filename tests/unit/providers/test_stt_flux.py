"""ADR 0088: the Deepgram Flux adapter, offline (a scripted socket stands in for the WebSocket)."""

import asyncio
import json
import urllib.parse

import pytest

from hc.providers.stt_flux import (
    MAX_KEYTERMS,
    NO_KEY,
    OPEN_FAILED,
    FluxConfig,
    FluxProvider,
    clean_keyterms,
    flux_url,
    parse_event,
)
from hc.providers.stt_stream import StreamEvent, StreamFailed

KEY = "dg-test-key-0123456789abcdef"


class FakeSocket:
    def __init__(self, script: list[object]) -> None:
        self.script = list(script)
        self.sent: list[str | bytes] = []
        self.closed = False

    async def send(self, message: str | bytes) -> None:
        if self.closed:
            raise ConnectionError("closed")
        self.sent.append(message)

    async def recv(self) -> str | bytes:
        await asyncio.sleep(0)
        if not self.script:
            raise ConnectionError("closed by peer")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item  # type: ignore[return-value]

    async def close(self) -> None:
        self.closed = True


def turn(event: str, text: str = "", index: int = 0) -> str:
    return json.dumps(
        {
            "type": "TurnInfo",
            "event": event,
            "turn_index": index,
            "transcript": text,
            "words": [],
            "end_of_turn_confidence": 0.5,
            "audio_window_start": 0.0,
            "audio_window_end": 1.0,
        }
    )


def query(url: str) -> list[tuple[str, str]]:
    return urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)


def test_url_always_opts_out_of_retention() -> None:
    for config in (FluxConfig(), FluxConfig(eot_threshold=0.8, eager_eot_threshold=0.5, eot_timeout_ms=3000)):
        url = flux_url(config, ["Safari", "Notes"])
        assert url.startswith("wss://api.deepgram.com/v2/listen?")
        params = query(url)
        assert ("mip_opt_out", "true") in params
        assert ("model", "flux-general-en-v1.5") in params
        assert ("encoding", "linear16") in params and ("sample_rate", "16000") in params
        assert [v for k, v in params if k == "keyterm"] == ["Safari", "Notes"]
    tuned = dict(
        query(flux_url(FluxConfig(eot_threshold=0.8, eager_eot_threshold=0.5, eot_timeout_ms=3000), []))
    )
    assert tuned["eot_threshold"] == "0.8" and tuned["eager_eot_threshold"] == "0.5"
    assert tuned["eot_timeout_ms"] == "3000"
    assert "eager_eot_threshold" not in dict(query(flux_url(FluxConfig(), [])))


def test_keyterms_are_capped_and_cleaned() -> None:
    terms = [f"App{i}" for i in range(80)]
    assert len(clean_keyterms(terms)) == MAX_KEYTERMS
    mixed: list[object] = ["Notes", "notes", " Visual  Studio Code ", "a\nb", "", "x" * 41, "&bad", "Sam", 3]
    assert clean_keyterms(mixed) == ["Notes", "Visual Studio Code", "Sam"]  # type: ignore[arg-type]
    url = flux_url(FluxConfig(), ["Zoë", "AT&T"])
    assert [v for k, v in query(url) if k == "keyterm"] == ["Zoë", "AT&T"]


@pytest.mark.parametrize(
    "bad",
    [
        {"model": "nova-3"},
        {"eot_threshold": 0.2},
        {"eager_eot_threshold": 0.95},
        {"eot_timeout_ms": 100},
        {"eot_threshold": 0.6, "eager_eot_threshold": 0.8},
        {"key_env": "lower"},
        {"base_url": "https://evil.example/v2/listen"},
        {"eot_threshold": float("nan")},
    ],
)
def test_config_rejects(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        FluxConfig(**bad)  # type: ignore[arg-type]


def test_repr_hides_key_env_and_text() -> None:
    assert "HC_" not in repr(FluxConfig()) and "deepgram.com" not in repr(FluxConfig())
    assert "secret words" not in repr(StreamEvent("final", "secret words"))


def test_parse_events() -> None:
    assert parse_event(turn("Update", "open  safari")) == StreamEvent("partial", "open safari", 0)
    assert parse_event(turn("StartOfTurn")) is None
    assert parse_event(turn("EagerEndOfTurn", "open safari", 2)) == StreamEvent("eager", "open safari", 2)
    assert parse_event(turn("TurnResumed", "open safari and", 2)).kind == "resumed"  # type: ignore[union-attr]
    assert parse_event(turn("EndOfTurn", "open safari", 1)) == StreamEvent("final", "open safari", 1)
    assert parse_event(json.dumps({"type": "Connected", "request_id": "x"})) is None
    assert parse_event(json.dumps({"type": "Warning", "code": "x", "description": "y"})) is None
    for bad in (
        "not json",
        "[]",
        json.dumps({"type": "FatalError", "code": "x", "description": "y"}),
        json.dumps({"type": "TurnInfo", "event": "Nope"}),
        b"bytes",
        "x" * 70_000,
        json.dumps({"type": "TurnInfo", "event": "Update", "transcript": 3}),
    ):
        assert parse_event(bad) == StreamEvent("error")


def _provider(socket: FakeSocket, seen: list[tuple[str, dict[str, str]]]) -> FluxProvider:
    async def connect(url: str, headers: dict[str, str], open_s: float) -> FakeSocket:
        seen.append((url, headers))
        return socket

    return FluxProvider(FluxConfig(), connect=connect)


@pytest.mark.asyncio
async def test_stream_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_DEEPGRAM_KEY", KEY)
    socket = FakeSocket(
        [
            json.dumps({"type": "Connected"}),
            turn("Update", "open"),
            turn("EagerEndOfTurn", "open notes"),
            turn("TurnResumed", "open notes"),
            turn("EndOfTurn", "open notes and safari"),
        ]
    )
    seen: list[tuple[str, dict[str, str]]] = []
    stream = await _provider(socket, seen).start(keyterms=["Notes"])
    assert seen[0][1] == {"Authorization": "Token " + KEY}
    assert "mip_opt_out=true" in seen[0][0] and KEY not in seen[0][0]
    await stream.send(b"\x00\x01" * 1280)
    await stream.end_turn()
    kinds = [(e.kind, e.text) async for e in stream.events()]
    assert kinds == [
        ("partial", "open"),
        ("eager", "open notes"),
        ("resumed", "open notes"),
        ("final", "open notes and safari"),
        ("error", ""),
    ]
    await stream.close()
    assert socket.sent == [b"\x00\x01" * 1280, '{"type":"ForceEndTurn"}', '{"type":"CloseStream"}']
    assert socket.closed
    await stream.send(b"\x00\x00")  # after close: nothing
    assert len(socket.sent) == 3


@pytest.mark.asyncio
async def test_fatal_error_ends_events(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_DEEPGRAM_KEY", KEY)
    socket = FakeSocket(
        [
            turn("Update", "hi"),
            json.dumps({"type": "FatalError", "code": "c", "description": "d"}),
            turn("Update", "never"),
        ]
    )
    stream = await _provider(socket, []).start(keyterms=[])
    assert [e.kind async for e in stream.events()] == ["partial", "error"]


@pytest.mark.asyncio
async def test_send_failure_is_fixed_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_DEEPGRAM_KEY", KEY)
    socket = FakeSocket([])
    stream = await _provider(socket, []).start(keyterms=[])
    socket.closed = True
    with pytest.raises(StreamFailed) as caught:
        await stream.send(b"\x00\x00")
    assert KEY not in str(caught.value) and caught.value.__context__ is None


@pytest.mark.asyncio
async def test_no_key_never_connects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HC_DEEPGRAM_KEY", raising=False)
    seen: list[tuple[str, dict[str, str]]] = []
    with pytest.raises(StreamFailed, match=NO_KEY):
        await _provider(FakeSocket([]), seen).start(keyterms=[])
    assert seen == []


@pytest.mark.asyncio
async def test_connect_failure_hides_library_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_DEEPGRAM_KEY", KEY)

    async def connect(url: str, headers: dict[str, str], open_s: float) -> FakeSocket:
        raise OSError(f"failed {url} {headers}")

    with pytest.raises(StreamFailed) as caught:
        await FluxProvider(FluxConfig(), connect=connect).start(keyterms=[])
    assert str(caught.value) == OPEN_FAILED and caught.value.__context__ is None
    assert KEY not in repr(caught.value)

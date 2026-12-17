"""F095 section 3 and rev 2 items 2, 3: the one way to transcribe. Router-issued pairs only, mismatch and
Private-mode refusals before any request, refusal spans, and a final TranscriptBody on the wire."""

import asyncio
import inspect
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.audio import stt as audio_stt
from hc.audio.stt import SttRefused, transcribe_utterance
from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.providers.base import ProviderError, ProviderTimeout
from hc.providers.routing import OnDeviceSTT, Router, SpeechRoute, load_router
from hc.providers.stt import SpeechAudio
from hc.wire import codec
from hc.wire.codec import Transcript
from unit.providers.compat_helpers import FAKE_KEY, Body, Server
from unit.providers.routing_helpers import write
from unit.providers.stt_helpers import audio, body_reply, pcm, reply

AGENT = AgentId("agt_session")
UTT = "utt_0123456789ab_1"
PRIVATE_APP = "dev.hcfixture.FixtureApp"
LOCAL_PLANNER = '[planner]\nprovider = "ollama"\nmodel = "llama3.2:3b"\n'
OPENAI_STT = '[stt]\nprovider = "openai"\nmodel = "whisper-1"\n'
WHISPER_STT = '[stt]\nprovider = "whisper_cpp"\nmodel = "ggml-base.en"\n'
CUSTOM_LOCAL_STT = ('[stt]\nprovider = "openai"\nmodel = "whisper-1"\nbase_url = "http://localhost:9000/v1"\n'
                    "allow_custom_host = true\n")  # fmt: skip


class Spans:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def span(self, **fields: Any) -> None:
        self.rows.append(fields)


class Spy:
    """Wraps a provider and records whether `transcribe` was entered."""

    def __init__(self, inner: Any, leaves_mac: bool | None = None) -> None:
        self.inner = inner
        self.name = inner.name
        self.leaves_mac = inner.leaves_mac if leaves_mac is None else leaves_mac
        self.entered = 0

    async def transcribe(self, request: Any) -> Any:
        self.entered += 1
        return await self.inner.transcribe(request)


@pytest.fixture(autouse=True)
def key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_OPENAI_KEY", FAKE_KEY)


def router(tmp: Path, text: str, server: Server) -> Router:
    tmp.mkdir(exist_ok=True)
    return load_router(write(tmp, LOCAL_PLANNER + text), clock=FakeClock(),
                       client_factory=lambda job, _r: server.client() if job == "stt" else None)  # fmt: skip


def run(stt: Any, data: SpeechAudio | None = None, *, private_app: str | None = None,
        spans: Spans | None = None, clock: FakeClock | None = None) -> Any:  # fmt: skip
    call = transcribe_utterance(stt, data or audio(1500), utterance_id=UTT, private_app=private_app,
                                agent=AGENT, timing=spans or Spans(), clock=clock or FakeClock())  # fmt: skip
    return asyncio.run(call)


def forge(route: Any, provider: Any) -> SpeechRoute:
    pair = object.__new__(SpeechRoute)
    object.__setattr__(pair, "route", route)
    object.__setattr__(pair, "provider", provider)
    return pair


@pytest.mark.parametrize("text", [OPENAI_STT, WHISPER_STT])
def test_transcript_json_gives_a_final_transcript(tmp_path: Path, text: str) -> None:
    server = reply({"text": " Open Safari."})
    spans = Spans()
    body = run(router(tmp_path, text, server).stt(), spans=spans)
    assert (body.utterance_id, body.is_final, body.text, body.confidence_pct, body.audio_end_us) == (
        UTT, True, "Open Safari.", None, 1_500_000)  # fmt: skip
    message = Transcript(v=1, id="msg_00000001", agent="agt_session", ts_ns=1, type="transcript", body=body)
    assert codec.parse(codec.dump(message)) == message
    assert len(server.requests) == 1
    (row,) = spans.rows
    assert row["span"] == "stt_request" and row["outcome"] == "ok" and row["agent"] == AGENT
    assert set(row) == {"agent", "span", "ms", "model", "provider", "outcome"}
    assert "Open" not in json.dumps(row)


def test_private_mode_refuses_cloud_before_any_request(tmp_path: Path) -> None:
    server = reply({"text": "x"})
    stt = router(tmp_path, OPENAI_STT, server).stt()
    assert isinstance(stt, SpeechRoute)
    spy = Spy(stt.provider)
    spans = Spans()
    with pytest.raises(SttRefused) as info:
        run(forge(stt.route, spy), private_app=PRIVATE_APP, spans=spans)
    assert info.value.reason == "private_mode"
    assert str(info.value) == ("hc: speech stays on this Mac in Private mode; the [stt] route (openai) would "
                               "send it to api.openai.com.")  # fmt: skip
    assert spy.entered == 0 and server.requests == []
    assert [(r["outcome"], r["ms"]) for r in spans.rows] == [("refused", 0)]


def test_private_mode_refuses_a_custom_local_host(tmp_path: Path) -> None:
    server = reply({"text": "x"})
    with pytest.raises(SttRefused) as info:
        run(router(tmp_path, CUSTOM_LOCAL_STT, server).stt(), private_app=PRIVATE_APP)
    assert info.value.reason == "private_mode" and server.requests == []


def test_private_mode_allows_local_whisper(tmp_path: Path) -> None:
    server = reply({"text": "local words"})
    assert run(router(tmp_path, WHISPER_STT, server).stt(), private_app=PRIVATE_APP).text == "local words"


def test_a_mismatched_pair_is_refused_with_zero_requests(tmp_path: Path) -> None:
    whisper = router(tmp_path / "a", WHISPER_STT, reply({"text": "x"})).stt()
    openai_server = reply({"text": "x"})
    cloud = router(tmp_path / "b", OPENAI_STT, openai_server).stt()
    assert isinstance(whisper, SpeechRoute) and isinstance(cloud, SpeechRoute)
    spy = Spy(cloud.provider)
    for private_app in (None, PRIVATE_APP):
        spans = Spans()
        with pytest.raises(SttRefused) as info:
            run(forge(whisper.route, spy), private_app=private_app, spans=spans)
        assert info.value.reason == "mismatch"
        assert [r["outcome"] for r in spans.rows] == ["refused"]
    assert spy.entered == 0 and openai_server.requests == []


def test_a_lying_adapter_is_a_mismatch(tmp_path: Path) -> None:
    server = reply({"text": "x"})
    cloud = router(tmp_path, OPENAI_STT, server).stt()
    assert isinstance(cloud, SpeechRoute)
    with pytest.raises(SttRefused) as info:
        run(forge(cloud.route, Spy(cloud.provider, leaves_mac=False)))
    assert info.value.reason == "mismatch" and server.requests == []


def test_on_device_is_refused_without_a_span() -> None:
    spans = Spans()
    with pytest.raises(SttRefused) as info:
        run(OnDeviceSTT(), spans=spans)
    assert info.value.reason == "on_device" and spans.rows == []


def test_only_a_speech_route_is_accepted(tmp_path: Path) -> None:
    stt = router(tmp_path, OPENAI_STT, reply({"text": "x"})).stt()
    assert isinstance(stt, SpeechRoute)
    with pytest.raises(TypeError):
        run(stt.provider)
    with pytest.raises(TypeError):
        run((stt.route, stt.provider))


def test_empty_audio_is_an_empty_final_with_no_request(tmp_path: Path) -> None:
    server = reply({"text": "x"})
    spans = Spans()
    body = run(router(tmp_path, OPENAI_STT, server).stt(), SpeechAudio(b""), spans=spans)
    assert (body.text, body.is_final, body.audio_end_us) == ("", True, 0)
    assert server.requests == [] and spans.rows == []


@pytest.mark.parametrize(("server", "outcome", "kind"), [
    (reply(raw=b"nope"), "error", ProviderError),
    (body_reply(Body([], stall=True)), "timeout", ProviderTimeout),
])  # fmt: skip
def test_failure_spans(tmp_path: Path, server: Server, outcome: str, kind: type[Exception]) -> None:
    text = OPENAI_STT.replace('model = "whisper-1"\n', 'model = "whisper-1"\ntotal_s = 0.05\n')
    spans = Spans()
    with pytest.raises(kind):
        run(router(tmp_path, text, server).stt(), spans=spans)
    assert [r["outcome"] for r in spans.rows] == [outcome]


def test_cancellation_writes_a_cancelled_span(tmp_path: Path) -> None:
    server = body_reply(Body([], stall=True))
    stt = router(tmp_path, OPENAI_STT, server).stt()
    spans = Spans()

    async def main() -> None:
        call = transcribe_utterance(stt, audio(), utterance_id=UTT, private_app=None, agent=AGENT,
                                    timing=spans, clock=FakeClock())  # fmt: skip
        task = asyncio.create_task(call)
        while not server.requests:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert [r["outcome"] for r in spans.rows] == ["cancelled"]


def test_a_broken_timing_log_never_reaches_the_caller(tmp_path: Path) -> None:
    class Broken:
        def span(self, **_: Any) -> None:
            raise OSError("disk full")

    stt = router(tmp_path, OPENAI_STT, reply({"text": "ok"})).stt()
    body = asyncio.run(transcribe_utterance(stt, audio(), utterance_id=UTT, private_app=None, agent=AGENT,
                                            timing=Broken(), clock=FakeClock()))  # fmt: skip
    assert body.text == "ok"


def test_bad_utterance_id_is_refused_before_a_request(tmp_path: Path) -> None:
    server = reply({"text": "x"})
    stt = router(tmp_path, OPENAI_STT, server).stt()
    with pytest.raises(ValueError):
        asyncio.run(transcribe_utterance(stt, audio(), utterance_id="bad id", private_app=None, agent=AGENT,
                                         timing=Spans(), clock=FakeClock()))  # fmt: skip
    assert server.requests == []


def test_private_app_is_keyword_only_without_default() -> None:
    param = inspect.signature(transcribe_utterance).parameters["private_app"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is inspect.Parameter.empty


def test_refusal_reasons_are_closed() -> None:
    with pytest.raises(ValueError):
        SttRefused("other", "x")
    assert frozenset({"on_device", "mismatch", "private_mode"}) == audio_stt.REASONS


def test_no_audio_in_errors(tmp_path: Path) -> None:
    server = Server(lambda _r: httpx.Response(500, json={"error": "x"}))
    with pytest.raises(ProviderError) as info:
        run(router(tmp_path, OPENAI_STT, server).stt(), SpeechAudio(pcm(100)))
    assert "PCMMARK" not in repr(info.value) and str(info.value) == "HTTP 500"

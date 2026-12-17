"""F095 contract section 2 (limits, timeouts, client lifecycle, error boundary) and section 5 (audio is never
in a repr, an error or a log)."""

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers.base import ProviderError, ProviderTimeout
from hc.providers.pool import ClientPool
from hc.providers.stt import MAX_PCM_BYTES, SpeechAudio, SttRequest
from hc.providers.stt_openai import OpenAISttProvider, SttConfig
from unit.providers.compat_helpers import ENV, FAKE_KEY, Body, Server
from unit.providers.stt_helpers import AGENT, OPENAI, PCM_MARK, SttEnv, body_reply, pcm, reply, stt_request

OK = {"text": "ok"}


@pytest.mark.parametrize(("data", "rate", "kind"), [
    (pcm(60_000) + b"\x00\x00", 16_000, ValueError),
    (b"\x00" * 3, 16_000, ValueError),
    (pcm(10), 8_000, ValueError),
    (pcm(10), 16_000.0, ValueError),
    (bytearray(pcm(10)), 16_000, TypeError),
])  # fmt: skip
def test_bad_audio_is_refused_before_anything(data: Any, rate: Any, kind: type[Exception]) -> None:
    with pytest.raises(kind) as info:
        SpeechAudio(data, rate)
    assert "PCMMARK" not in str(info.value) and "\\x11" not in str(info.value)


def test_max_audio_is_sixty_seconds() -> None:
    assert MAX_PCM_BYTES == 1_920_000
    assert SpeechAudio(pcm(60_000)).duration_ms == 60_000


def test_reprs_hold_sizes_and_names_only() -> None:
    req = stt_request(250)
    assert repr(req.audio) == "SpeechAudio(8000 bytes, 250 ms)"
    assert (
        repr(req)
        == "SttRequest(agent='agt_session', model='whisper-1', audio=SpeechAudio(8000 bytes, 250 ms))"
    )
    config = SttConfig(base_url=OPENAI, key_env=ENV, name="openai")
    assert ENV not in repr(config)
    assert repr(OpenAISttProvider(config, clock=None)) == "OpenAISttProvider(name='openai')"  # type: ignore[arg-type]


@pytest.mark.parametrize("settings", [{"name": "groq"}, {"path": "../x"}, {"path": "v1/inference"},
                                      {"language": "english"}, {"language": "EN"}, {"total_s": 0},
                                      {"base_url": "http://stt.example.com"}])  # fmt: skip
def test_config_refuses_bad_settings(settings: dict[str, Any]) -> None:
    with pytest.raises((ValueError, TypeError, ProviderError)):
        SttConfig(**{"base_url": OPENAI, "key_env": ENV, "name": "openai", **settings})


@pytest.mark.timing
def test_stalled_server_hits_the_total_deadline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    started = time.monotonic()
    with pytest.raises(ProviderTimeout) as info:
        asyncio.run(env.stt(body_reply(Body([], stall=True)), total_s=0.05).transcribe(stt_request()))
    assert str(info.value) == "transcription took longer than the total deadline"
    assert info.value.__context__ is None and time.monotonic() - started < 1.0


@pytest.mark.parametrize(("error", "message", "kind"), [
    (httpx.ConnectTimeout("t"), "timed out", ProviderTimeout),
    (httpx.ReadTimeout("t"), "timed out", ProviderTimeout),
    (httpx.ConnectError(f"refused {FAKE_KEY}"), "connect failed", ProviderError),
    (httpx.RemoteProtocolError("bad"), "protocol error", ProviderError),
    (RuntimeError(f"boom {FAKE_KEY}"), "provider request failed", ProviderError),
])  # fmt: skip
def test_transport_errors_are_fixed_messages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                             error: Exception, message: str,
                                             kind: type[Exception]) -> None:  # fmt: skip
    env = SttEnv(tmp_path, monkeypatch)

    def respond(_req: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(kind) as info:
        asyncio.run(env.stt(Server(respond)).transcribe(stt_request()))
    assert type(info.value) is kind and str(info.value) == message
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_cancellation_passes_and_closes_our_own_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = body_reply(Body([], stall=True))
    made: list[httpx.AsyncClient] = []
    config = SttConfig(base_url=OPENAI, key_env=ENV, name="openai")
    provider = OpenAISttProvider(config, clock=env.clock)

    def new_client() -> httpx.AsyncClient:
        made.append(server.client())
        return made[-1]

    monkeypatch.setattr(provider, "_new_client", new_client)

    async def main() -> None:
        task = asyncio.create_task(provider.transcribe(stt_request()))
        while not server.requests:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert len(made) == 1 and made[0].is_closed


def test_an_injected_client_is_not_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    client = server.client()
    asyncio.run(env.stt(server, client=client).transcribe(stt_request()))
    assert not client.is_closed and len(client.cookies) == 0


def test_a_closed_injected_client_is_a_fixed_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    client = server.client()
    asyncio.run(client.aclose())
    with pytest.raises(ProviderError) as info:
        asyncio.run(env.stt(server, client=client).transcribe(stt_request()))
    assert str(info.value) == "provider connection closed" and server.requests == []


def test_cookies_are_cleared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK, headers={"set-cookie": "session=abc; Path=/"})
    client = server.client()
    asyncio.run(env.stt(server, client=client).transcribe(stt_request()))
    assert len(client.cookies) == 0


def test_an_unpooled_client_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    rogue = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)), trust_env=False)
    with pytest.raises(ValueError):
        env.stt(reply(OK), client=rogue)
    assert ClientPool.register_for_tests(rogue) is rogue  # registered, it passes the setting checks


def test_transcribe_needs_an_stt_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    with pytest.raises(TypeError):
        asyncio.run(env.stt(reply(OK)).transcribe("audio"))  # type: ignore[arg-type]


def test_nothing_is_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    env = SttEnv(tmp_path, monkeypatch)
    asyncio.run(env.stt(reply({"text": "SECRET SPOKEN WORDS"})).transcribe(stt_request()))
    with pytest.raises(ProviderError):
        asyncio.run(env.stt(reply(raw=b"nope")).transcribe(stt_request()))
    logged = "\n".join(r.getMessage() + repr(r.args) for r in caplog.records)
    for secret in ("SECRET SPOKEN WORDS", "PCMMARK", repr(PCM_MARK), FAKE_KEY, ENV):
        assert secret not in logged
    assert not any(p.is_file() for p in tmp_path.rglob("*") if "logs" not in p.parts)


def test_request_validates_its_fields() -> None:
    with pytest.raises(ValueError):
        SttRequest(AGENT, "https://evil.example/model", SpeechAudio(b""))
    with pytest.raises(TypeError):
        SttRequest(AGENT, "whisper-1", b"raw")  # type: ignore[arg-type]


@pytest.mark.parametrize(("settings", "ok"), [
    ({"name": "whisper_cpp", "base_url": "http://127.0.0.1:8080"}, True),
    ({"name": "whisper_cpp", "base_url": "http://localhost:9000/v1"}, True),
    ({"name": "whisper_cpp", "base_url": "https://stt.example.com"}, False),
    ({"name": "openai", "base_url": OPENAI}, False),
    ({"name": "openai", "base_url": "http://localhost:9000/v1"}, False),
])  # fmt: skip
def test_config_send_key_locally_only_for_local_whisper(settings: dict[str, Any], ok: bool) -> None:
    """Security LOW 3: the adapter's own config refuses it too, not only routing."""
    make = lambda: SttConfig(key_env=ENV, send_key_locally=True, **settings)  # noqa: E731
    if ok:
        assert make().send_key_locally is True
    else:
        with pytest.raises(ValueError, match="send_key_locally"):
            make()


def test_config_total_s_is_capped() -> None:
    assert SttConfig(base_url=OPENAI, key_env=ENV, name="openai", total_s=120).total_s == 120
    with pytest.raises(ValueError, match="total_s"):
        SttConfig(base_url=OPENAI, key_env=ENV, name="openai", total_s=121)

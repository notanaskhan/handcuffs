"""F095 feature step 2 ("Audio sent only to configured endpoint, golden request"), contract section 2 and
rev 2 item 5: the exact URL, header list (with what httpx 0.29.0 adds), multipart body and key rules."""

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers import multipart
from hc.providers.base import ProviderError
from unit.providers.compat_helpers import ENV, FAKE_KEY
from unit.providers.stt_helpers import (
    BOUNDARY,
    HEX,
    OPENAI,
    WHISPER,
    SttEnv,
    audio,
    expected_body,
    fixed,
    pcm,
    reply,
    stt_request,
    wav_header,
)

OK = {"text": " Open Safari.", "usage": {"type": "duration", "seconds": 1}}


def run(provider: Any, ms: int = 1000) -> Any:
    return asyncio.run(provider.transcribe(stt_request(ms)))


def headers(req: httpx.Request) -> list[tuple[str, str]]:
    return [(k.decode(), v.decode()) for k, v in req.headers.raw]


def expected_headers(host: str, length: int, key: str | None = None) -> list[tuple[str, str]]:
    out = [("Host", host), ("Accept", "application/json"), ("Accept-Encoding", "identity"),
           ("Connection", "keep-alive"), ("User-Agent", "python-httpx/0.29.0"),
           ("Content-Type", f"multipart/form-data; boundary={BOUNDARY}")]  # fmt: skip
    if key is not None:
        out.append(("Authorization", f"Bearer {key}"))
    return [*out, ("Content-Length", str(length))]


def test_openai_golden_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    assert run(env.stt(server)).text == "Open Safari."
    (req,) = server.requests
    body = expected_body("whisper-1", pcm(1000))
    assert req.method == "POST" and str(req.url) == "https://api.openai.com/v1/audio/transcriptions"
    assert req.content == body
    assert sorted(headers(req)) == sorted(expected_headers("api.openai.com", len(body), FAKE_KEY))
    assert {k.lower() for k, _ in headers(req)} == {"host", "accept", "accept-encoding", "connection",
                                                    "user-agent", "content-type", "authorization",
                                                    "content-length"}  # fmt: skip


def test_language_is_sent_only_when_configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    run(env.stt(server, language="en"))
    assert server.requests[0].content == expected_body("whisper-1", pcm(1000), language="en")


def test_whisper_cpp_default_endpoint_gets_no_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)  # the key is set in the env, and still not sent
    server = reply({"text": " Open Safari.\n"})
    provider = env.stt(server, base_url=WHISPER, name="whisper_cpp")
    assert run(provider).text == "Open Safari." and provider.leaves_mac is False
    (req,) = server.requests
    assert str(req.url) == "http://127.0.0.1:8080/inference"
    assert sorted(headers(req)) == sorted(expected_headers("127.0.0.1:8080", len(req.content)))


def test_whisper_cpp_with_v1_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    run(env.stt(server, base_url=WHISPER + "/v1", name="whisper_cpp", path="audio/transcriptions"))
    assert str(server.requests[0].url) == "http://127.0.0.1:8080/v1/audio/transcriptions"


def test_send_key_locally_sends_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    run(env.stt(server, base_url=WHISPER, name="whisper_cpp", send_key_locally=True))
    assert ("Authorization", f"Bearer {FAKE_KEY}") in headers(server.requests[0])


def test_openai_at_a_local_stand_in_never_gets_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    provider = env.stt(server, base_url="http://localhost:9000/v1")
    run(provider)
    assert all(k.lower() != "authorization" for k, _ in headers(server.requests[0]))
    assert provider.leaves_mac is True  # not openai's usual host: a custom host leaves the Mac


def test_custom_https_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    provider = env.stt(server, base_url="https://stt.example.com/v1")
    run(provider)
    assert str(server.requests[0].url) == "https://stt.example.com/v1/audio/transcriptions"
    assert provider.leaves_mac is True


@pytest.mark.parametrize(("base", "name"), [(OPENAI, "openai"), ("https://stt.example.com", "whisper_cpp")])
def test_remote_without_key_sends_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base: str,
                                          name: str) -> None:  # fmt: skip
    env = SttEnv(tmp_path, monkeypatch, key=None)
    server = reply(OK)
    with pytest.raises(ProviderError) as info:
        run(env.stt(server, base_url=base, name=name))
    assert str(info.value) == f"API key missing (set {ENV})"
    assert server.requests == []


def test_redirect_is_not_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(raw=b"", status=302, headers={"location": "https://evil.example/steal"})
    with pytest.raises(ProviderError) as info:
        run(env.stt(server))
    assert str(info.value) == "HTTP 302" and len(server.requests) == 1


def test_exactly_sixty_seconds_is_one_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    result = run(env.stt(server), ms=60_000)
    assert result.audio_ms == 60_000
    assert len(server.requests[0].content) == len(expected_body("whisper-1", pcm(60_000)))


def test_wav_header_golden() -> None:
    assert multipart.wav_bytes(audio(10)) == wav_header(320) + pcm(10)
    assert multipart.wav_bytes(audio(0)) == wav_header(0)


def test_boundary_in_the_audio_draws_a_second_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    other = "f" * 32
    server = reply(OK)
    data = pcm(1000)[:-36] + b"hc-" + other.encode() + b"\x00"
    req = stt_request()
    hit = type(req)(req.agent, req.model, type(req.audio)(data))
    provider = env.stt(server, token=fixed(other, HEX))
    asyncio.run(provider.transcribe(hit))
    assert b"boundary=hc-" + HEX.encode() in server.requests[0].headers["content-type"].encode()


def test_two_boundary_hits_give_up_without_a_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply(OK)
    data = pcm(1000)[:-36] + b"hc-" + HEX.encode() + b"\x00"
    req = stt_request()
    hit = type(req)(req.agent, req.model, type(req.audio)(data))
    with pytest.raises(ProviderError) as info:
        asyncio.run(env.stt(server, token=fixed(HEX, HEX)).transcribe(hit))
    assert str(info.value) == "could not build the request" and server.requests == []


@pytest.mark.parametrize(("fields", "boundary"), [((("model", 'a"b'),), BOUNDARY),
                                                  ((("model", "a\r\nb"),), BOUNDARY),
                                                  ((("Model", "x"),), BOUNDARY),
                                                  ((("model", "x"),), "hc-xyz"),
                                                  ((("model", ""),), BOUNDARY)])  # fmt: skip
def test_multipart_refuses_unsafe_fields(fields: tuple[tuple[str, str], ...], boundary: str) -> None:
    with pytest.raises(ValueError):
        multipart.encode(fields, b"", boundary)

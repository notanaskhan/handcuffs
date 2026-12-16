"""F086: Gemini streamGenerateContent adapter, stream, request, URL and model (docs/sprints/F086.md rev 2)."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from hc.providers.base import ProviderError, ProviderRequest
from hc.providers.gemini import MAX_REQUEST_BYTES, GeminiConfig, GeminiProvider
from hc.providers.http_common import png_base64
from unit.providers.adapter_helpers import (
    GEMINI,
    GEMINI_DIR,
    GEMINI_ENV,
    GEMINI_KEY,
    HTTPS,
    AdapterEnv,
    assert_clean,
    gemini_finish,
    gemini_text,
)
from unit.providers.compat_helpers import PNG, Body, collect, failure, request, sse, stream_server

GOLDEN_URL = "https://api.example.test/v1beta/models/fake-chat-model:streamGenerateContent?alt=sse"
BAD_MODEL = "model name must be letters, digits, '.', '_' or '-'"


def env_for(tmp: Path, monkeypatch: Any, **kw: Any) -> AdapterEnv:
    return AdapterEnv(tmp, monkeypatch, GEMINI, **kw)


def golden(name: str) -> bytes:
    obj = json.loads((GEMINI_DIR / name).read_text())
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def ok_server() -> Any:
    return stream_server(Body([sse("gemini_crlf.txt")]))


def test_recorded_crlf_stream_with_ttft(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [p + b"\r\n\r\n" for p in sse("gemini_crlf.txt").split(b"\r\n\r\n") if p]
    assert len(pieces) == 4  # the source comment, then three events
    body = Body(pieces, before=env.tick(10))
    got = asyncio.run(collect(env.run(env.provider(stream_server(body)))))
    assert "".join(c.text for c in got) == "Type hello into the search field"
    assert [(c.seq, c.truncated) for c in got] == [(0, False), (1, False), (2, False)]
    spans = env.spans()
    assert [s["span"] for s in spans] == ["ttft", "inference"]
    assert spans[0]["ms"] == 20.0 and spans[0]["provider"] == "gemini"  # comment, then the first text
    assert spans[1]["outcome"] == "ok" and body.closed


def test_request_url_golden_and_headers(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = ok_server()
    asyncio.run(collect(env.run(env.provider(server))))
    req = server.requests[0]
    assert req.method == "POST" and str(req.url) == GOLDEN_URL
    assert req.content == golden("body_text.json")
    assert req.headers["x-goog-api-key"] == GEMINI_KEY and req.headers["content-type"] == "application/json"
    assert "authorization" not in req.headers
    assert "key=" not in str(req.url) and GEMINI_KEY not in str(req.url)
    assert GEMINI_KEY.encode() not in req.content


@pytest.mark.parametrize(("base", "url"), [
    ("https://api.example.test", GOLDEN_URL),
    ("https://api.example.test/", GOLDEN_URL),
    ("https://gw.example.test/gemini/", "https://gw.example.test/gemini/v1beta/models/fake-chat-model"
                                        ":streamGenerateContent?alt=sse"),
    ("http://localhost:8080", "http://localhost:8080/v1beta/models/fake-chat-model:streamGenerateContent?alt=sse"),
])  # fmt: skip
def test_url_is_built_from_parts(tmp_path: Path, monkeypatch: Any, base: str, url: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = ok_server()
    asyncio.run(collect(env.provider(server, base_url=base).stream(request())))
    assert str(server.requests[0].url) == url
    assert dict(server.requests[0].url.params) == {"alt": "sse"}


@pytest.mark.parametrize("base", ["https://api.example.test/v1beta", "https://api.example.test/v1beta/",
                                  "https://gw.example.test/x/V1BETA", "https://api.example.test/v1beta/models",
                                  "https://api.example.test/V1Beta/models/x/", "https://h.example.test/a/v1beta/b",
                                  "https://h.example.test/%761beta/models"])  # fmt: skip
def test_base_url_with_a_v1beta_segment_is_refused(tmp_path: Path, monkeypatch: Any, base: str) -> None:
    with pytest.raises(ProviderError) as info:
        GeminiConfig(base_url=base, key_env=GEMINI_ENV)
    assert str(info.value) == "base URL must not contain a /v1beta segment (the adapter adds it)"
    env = env_for(tmp_path, monkeypatch)
    server = ok_server()
    with pytest.raises(ProviderError):
        env.provider(server, base_url=base)
    assert server.requests == []


@pytest.mark.parametrize("base", ["https://h.example.test/v1beta2", "https://h.example.test/xv1beta/y"])
def test_base_url_with_v1beta_inside_a_segment_is_allowed(base: str) -> None:
    assert GeminiConfig(base_url=base, key_env=GEMINI_ENV).base_url == base


def bad_model_request(model: str) -> ProviderRequest:
    """Some of these names already fail the telemetry check; set them anyway to test the adapter's own."""
    req = request()
    object.__setattr__(req, "model", model)
    return req


@pytest.mark.parametrize("model", ["models/fake", "fake:model", "..", ".", "a/b", "a?b", "a#b", "a%2Fb",
                                   "fake model", "", "tunedModels/x"])  # fmt: skip
def test_bad_model_segment_sends_nothing(tmp_path: Path, monkeypatch: Any, model: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    for wrap in (False, True):
        server = ok_server()
        provider = env.provider(server)
        req = bad_model_request(model)
        if wrap and model in ("models/fake", "fake:model", "..", ".", "a/b", "tunedModels/x"):
            gen = env.run(provider, req)  # stream_turn accepts these: the adapter must refuse them
        else:
            gen = provider.stream(req)
        _, err = asyncio.run(failure(gen))
        assert str(err) == BAD_MODEL and server.requests == []
        assert_clean(err, GEMINI_KEY)


@pytest.mark.parametrize("model", ["gemini-2.5-flash", "gemini-3.0-pro-preview_06", "a.b", "...x"])
def test_good_model_segments(tmp_path: Path, monkeypatch: Any, model: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = ok_server()
    asyncio.run(collect(env.provider(server).stream(request(model=model))))
    assert server.requests[0].url.path == f"/v1beta/models/{model}:streamGenerateContent"


def test_image_request_golden(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = ok_server()
    asyncio.run(collect(env.run(env.provider(server), request(images=(PNG,)))))
    sent = server.requests[0].content
    assert sent == golden("body_image.json")
    parts = json.loads(sent)["contents"][0]["parts"]
    assert "text" in parts[0] and parts[1]["inlineData"]["data"] == png_base64(PNG)


def test_text_part_first_then_images_in_order(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = ok_server()
    second = PNG + b"-two"
    asyncio.run(collect(env.provider(server).stream(request(images=(PNG, second)))))
    body = json.loads(server.requests[0].content)
    parts = body["contents"][0]["parts"]
    assert [list(p) for p in parts] == [["text"], ["inlineData"], ["inlineData"]]
    assert [p["inlineData"]["data"] for p in parts[1:]] == [png_base64(PNG), png_base64(second)]
    assert body["contents"][0]["role"] == "user" and len(body["contents"]) == 1
    assert body["systemInstruction"] == {"parts": [{"text": "You are a fake planner."}]}
    assert body["generationConfig"] == {"maxOutputTokens": 256}


def test_total_request_size_limit(tmp_path: Path, monkeypatch: Any) -> None:
    """Inline data limits the whole request (prompt, system instruction and inline bytes) to 20 MB."""
    assert MAX_REQUEST_BYTES == 20_000_000
    env = env_for(tmp_path, monkeypatch)
    big = PNG[:8] + b"\0" * (4 * 1024 * 1024 - 8)  # the largest image a ProviderRequest allows
    server = ok_server()
    asyncio.run(collect(env.provider(server).stream(request(images=(big, big, big)))))
    assert len(server.requests) == 1 and len(server.requests[0].content) <= MAX_REQUEST_BYTES
    for wrap in (False, True):
        server = ok_server()
        provider = env.provider(server)
        req = request(images=(big, big, big, big))
        _, err = asyncio.run(failure(env.run(provider, req) if wrap else provider.stream(req)))
        assert str(err) == "request too large for the provider" and server.requests == []
        assert_clean(err, GEMINI_KEY)


def test_max_output_tokens_is_passed_through(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = ok_server()
    asyncio.run(collect(env.provider(server).stream(request(max_output_tokens=4321))))
    assert json.loads(server.requests[0].content)["generationConfig"] == {"maxOutputTokens": 4321}


def test_key_never_in_errors_or_tracebacks(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    body = json.dumps({"error": {"code": 400, "message": f"API key not valid {GEMINI_KEY}",
                                 "status": "INVALID_ARGUMENT"}}).encode()  # fmt: skip
    server = stream_server(Body([body]), status=400, ctype="application/json")
    _, err = asyncio.run(failure(env.run(env.provider(server))))
    assert str(err) == "HTTP 400 (code 400)"
    assert_clean(err, GEMINI_KEY, "not valid", "INVALID_ARGUMENT")


def test_config_defaults() -> None:
    config = GeminiConfig(base_url=HTTPS, key_env=GEMINI_ENV)
    assert (config.connect_s, config.read_s, config.total_s, config.send_key_locally) == (5, 30, 120, False)


@pytest.mark.parametrize("field", ["connect_s", "read_s", "total_s"])
@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), "5"])
def test_bad_timeouts(field: str, value: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        GeminiConfig(base_url=HTTPS, key_env=GEMINI_ENV, **{field: value})  # type: ignore[arg-type]


def test_provider_needs_its_config_and_a_real_client() -> None:
    with pytest.raises(TypeError):
        GeminiProvider("https://api.example.test", clock=None)  # type: ignore[arg-type]
    config = GeminiConfig(base_url=HTTPS, key_env=GEMINI_ENV)
    with pytest.raises(TypeError):
        GeminiProvider(config, clock=None, client=object())  # type: ignore[arg-type]
    assert GeminiProvider(config, clock=None).name == "gemini"  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        GeminiProvider(config, clock=None).stream("not a request")  # type: ignore[arg-type]


def test_config_repr_has_no_key(monkeypatch: Any) -> None:
    monkeypatch.setenv(GEMINI_ENV, GEMINI_KEY)
    assert GEMINI_KEY not in repr(GeminiConfig(base_url=HTTPS, key_env=GEMINI_ENV))


def test_first_chunk_arrives_before_the_body_ends(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    body = Body([gemini_text("tap")], stall=True)

    async def main() -> str:
        gen = env.provider(stream_server(body)).stream(request())
        chunk = await asyncio.wait_for(anext(gen), 1)
        await gen.aclose()
        return chunk.text

    assert asyncio.run(main()) == "tap" and body.closed


def test_inline_happy_path(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [gemini_text("a"), gemini_text(""), gemini_text("b"), gemini_finish("STOP")]
    got = asyncio.run(collect(env.run(env.provider(stream_server(Body(pieces))))))
    assert [(c.seq, c.text, c.truncated) for c in got] == [(0, "a", False), (1, "b", False)]

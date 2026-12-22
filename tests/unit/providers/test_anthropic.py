"""F085: Anthropic Messages streaming adapter, stream and request (docs/sprints/F085.md rev 2)."""

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import pytest

from hc.providers.anthropic import MAX_IMAGE_BASE64, AnthropicConfig, AnthropicProvider
from hc.providers.http_common import png_base64
from unit.providers.adapter_helpers import (
    ANTHROPIC,
    ANTHROPIC_DIR,
    ANTHROPIC_ENV,
    ANTHROPIC_KEY,
    BLOCK,
    HTTPS,
    START,
    STOP,
    AdapterEnv,
    anthropic_fixture,
    assert_clean,
    stop_reason,
    text_delta,
)
from unit.providers.compat_helpers import PNG, Body, collect, failure, request, sse, stream_server


def env_for(tmp: Path, monkeypatch: Any, **kw: Any) -> AdapterEnv:
    return AdapterEnv(tmp, monkeypatch, ANTHROPIC, **kw)


def golden(name: str) -> bytes:
    obj = json.loads((ANTHROPIC_DIR / name).read_text())
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def test_recorded_stream_joins_text_with_ttft(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [p + b"\n\n" for p in sse("anthropic.txt").split(b"\n\n") if p]
    body = Body(pieces, before=env.tick(10))
    got = asyncio.run(collect(env.run(env.provider(stream_server(body)))))
    assert "".join(c.text for c in got) == "Open the notes app"
    assert [(c.seq, c.truncated) for c in got] == [(0, False), (1, False), (2, False)]
    spans = env.spans()
    assert [s["span"] for s in spans] == ["ttft", "inference"]
    assert spans[0]["ms"] == 50.0 and spans[0]["provider"] == "anthropic"  # comment, start, block, ping, text
    assert spans[1]["outcome"] == "ok"


def test_request_golden_and_headers(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = stream_server(Body([sse("anthropic.txt")]))
    asyncio.run(collect(env.run(env.provider(server))))
    req = server.requests[0]
    assert req.method == "POST" and str(req.url) == "https://api.example.test/v1/messages"
    assert req.content == golden("body_text.json")
    assert req.headers["x-api-key"] == ANTHROPIC_KEY and req.headers["anthropic-version"] == "2023-06-01"
    assert req.headers["content-type"] == "application/json"
    assert "authorization" not in req.headers and "anthropic-beta" not in req.headers
    assert ANTHROPIC_KEY not in str(req.url) and ANTHROPIC_KEY.encode() not in req.content


def test_image_request_golden(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = stream_server(Body([sse("anthropic.txt")]))
    asyncio.run(collect(env.run(env.provider(server), request(images=(PNG,)))))
    assert server.requests[0].content == golden("body_image.json")
    assert png_base64(PNG) == base64.b64encode(PNG).decode("ascii")


def test_image_size_limit_on_the_base64_sent(tmp_path: Path, monkeypatch: Any) -> None:
    """Anthropic's strictest per-image limit is 5 MB of base64 (Bedrock; the first-party API allows 10 MB)."""
    assert MAX_IMAGE_BASE64 == 5_000_000
    env = env_for(tmp_path, monkeypatch)
    magic = PNG[:8]
    at_limit = magic + b"\0" * (MAX_IMAGE_BASE64 // 4 * 3 - len(magic))  # base64 is exactly the limit
    just_over = at_limit + b"\0"  # one more raw byte: 4 more base64 bytes
    assert (
        len(png_base64(at_limit)) == MAX_IMAGE_BASE64 and len(png_base64(just_over)) == MAX_IMAGE_BASE64 + 4
    )
    server = stream_server(Body([sse("anthropic.txt")]))
    got = asyncio.run(collect(env.provider(server).stream(request(images=(at_limit,)))))
    assert len(got) == 3 and len(server.requests) == 1
    for wrap in (False, True):
        server = stream_server(Body([sse("anthropic.txt")]))
        provider = env.provider(server)
        req = request(images=(PNG, just_over))
        _, err = asyncio.run(failure(env.run(provider, req) if wrap else provider.stream(req)))
        assert str(err) == "image too large for the provider" and server.requests == []
        assert_clean(err, ANTHROPIC_KEY)


@pytest.mark.parametrize(("asked", "cap", "sent"), [(256, 8192, 256), (10_000, 8192, 8192), (300, 100, 100)])
def test_max_tokens_is_capped(tmp_path: Path, monkeypatch: Any, asked: int, cap: int, sent: int) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = stream_server(Body([sse("anthropic.txt")]))
    provider = env.provider(server, max_tokens_cap=cap)
    asyncio.run(collect(provider.stream(request(max_output_tokens=asked))))
    expected = {**json.loads(golden("body_text.json")), "max_tokens": sent}
    assert server.requests[0].content == json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_effort_is_sent_in_output_config(tmp_path: Path, monkeypatch: Any, effort: str) -> None:
    """chrome-task: `effort` (routing.toml) is the documented control for how much a current model thinks
    (https://platform.claude.com/docs/en/build-with-claude/effort, checked 2026-12-22); unset, none sent."""
    env = env_for(tmp_path, monkeypatch)
    server = stream_server(Body([sse("anthropic.txt")]))
    asyncio.run(collect(env.provider(server, effort=effort).stream(request())))
    expected = {**json.loads(golden("body_text.json")), "output_config": {"effort": effort}}
    assert server.requests[0].content == json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize("effort", ["", "LOW", "fast", 1, None.__class__])
def test_bad_effort_rejected_at_config(effort: object) -> None:
    with pytest.raises((ValueError, TypeError), match="effort"):
        AnthropicConfig(base_url=HTTPS, key_env=ANTHROPIC_ENV, effort=effort)  # type: ignore[arg-type]


def test_config_defaults() -> None:
    config = AnthropicConfig(base_url=HTTPS, key_env=ANTHROPIC_ENV)
    assert (config.anthropic_version, config.max_tokens_cap, config.send_key_locally) == (
        "2023-06-01",
        8192,
        False,
    )
    assert (config.connect_s, config.read_s, config.total_s) == (5, 30, 120)
    assert config.effort is None


def test_anthropic_version_is_pinned_from_config(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = stream_server(Body([sse("anthropic.txt")]))
    asyncio.run(collect(env.provider(server, anthropic_version="2026-10-21").stream(request())))
    assert server.requests[0].headers["anthropic-version"] == "2026-10-21"


@pytest.mark.parametrize("version", ["2023-06-01\r\nX-Evil: 1", "2023-06-01\n", "2023-6-1", "latest", "",
                                     " 2023-06-01", "2023-06-01 ", "\uff12\uff10\uff12\uff13-06-01",
                                     20230601])  # fmt: skip
def test_bad_anthropic_version_rejected_at_config(version: object) -> None:
    with pytest.raises((ValueError, TypeError), match="anthropic_version"):
        AnthropicConfig(base_url=HTTPS, key_env=ANTHROPIC_ENV, anthropic_version=version)  # type: ignore[arg-type]


@pytest.mark.parametrize("cap", [0, -1, True, 1.5, "8192"])
def test_bad_max_tokens_cap(cap: object) -> None:
    with pytest.raises((ValueError, TypeError), match="max_tokens_cap"):
        AnthropicConfig(base_url=HTTPS, key_env=ANTHROPIC_ENV, max_tokens_cap=cap)  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["connect_s", "read_s", "total_s"])
@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), "5"])
def test_bad_timeouts(field: str, value: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        AnthropicConfig(base_url=HTTPS, key_env=ANTHROPIC_ENV, **{field: value})  # type: ignore[arg-type]


def test_provider_needs_its_config_and_a_real_client() -> None:
    with pytest.raises(TypeError):
        AnthropicProvider("https://api.example.test", clock=None)  # type: ignore[arg-type]
    config = AnthropicConfig(base_url=HTTPS, key_env=ANTHROPIC_ENV)
    with pytest.raises(TypeError):
        AnthropicProvider(config, clock=None, client=object())  # type: ignore[arg-type]
    assert AnthropicProvider(config, clock=None).name == "anthropic"  # type: ignore[arg-type]


def test_config_repr_has_no_key(monkeypatch: Any) -> None:
    monkeypatch.setenv(ANTHROPIC_ENV, ANTHROPIC_KEY)
    assert ANTHROPIC_KEY not in repr(AnthropicConfig(base_url=HTTPS, key_env=ANTHROPIC_ENV))


def test_text_across_block_indexes_after_thinking(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    got = asyncio.run(
        collect(env.run(env.provider(stream_server(Body([anthropic_fixture("thinking.txt")])))))
    )
    assert [(c.seq, c.text) for c in got] == [(0, "click"), (1, " Save"), (2, " now")]
    assert "ignored start text" not in "".join(c.text for c in got)


def test_first_chunk_arrives_before_the_body_ends(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    body = Body([START + BLOCK + text_delta("tap")], stall=True)

    async def main() -> str:
        gen = env.provider(stream_server(body)).stream(request())
        chunk = await asyncio.wait_for(anext(gen), 1)
        await gen.aclose()
        return chunk.text

    assert asyncio.run(main()) == "tap" and body.closed


def test_inline_happy_path(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [
        START,
        BLOCK,
        text_delta("a"),
        text_delta(""),
        text_delta("b"),
        stop_reason("stop_sequence"),
        STOP,
    ]
    got = asyncio.run(collect(env.run(env.provider(stream_server(Body(pieces))))))
    assert [(c.seq, c.text, c.truncated) for c in got] == [(0, "a", False), (1, "b", False)]

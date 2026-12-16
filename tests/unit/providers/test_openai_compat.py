"""F084: OpenAI-compatible streaming adapter, happy paths and stream shapes (docs/sprints/F084.md)."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers.base import ProviderError
from hc.providers.openai_compat import OpenAICompatConfig, OpenAICompatProvider
from hc.telemetry.timing import PROVIDERS
from unit.providers.compat_helpers import (
    DONE,
    ENV,
    FAKE_KEY,
    GOLDEN,
    HTTPS,
    PNG,
    Body,
    Env,
    collect,
    delta,
    event,
    failure,
    request,
    sse,
    stream_server,
)


def _golden_bytes(name: str) -> bytes:
    golden = json.loads((GOLDEN / name).read_text())
    return json.dumps(golden, sort_keys=True, separators=(",", ":")).encode()


def test_openai_replay_yields_text_in_order_with_ttft(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    pieces = sse("openai_done.txt").split(b"\n\n")
    body = Body([p + b"\n\n" for p in pieces if p], before=env.tick(10))
    server = stream_server(body)
    got = asyncio.run(collect(env.run(env.provider(server))))
    assert [(c.seq, c.text, c.truncated) for c in got] == [(0, "tap ", False), (1, "the blue button", False)]
    spans = env.spans()
    assert [s["span"] for s in spans] == ["ttft", "inference"]
    assert spans[0]["ms"] == 30.0 and spans[0]["provider"] == "openai"  # comment, role-only, then "tap "
    assert spans[1]["outcome"] == "ok"
    assert body.closed and len(server.requests) == 1


@pytest.mark.parametrize("name", ["openai", "openrouter"])
def test_request_matches_golden(tmp_path: Path, monkeypatch: Any, name: str) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([sse("openai_done.txt")]))
    asyncio.run(collect(env.run(env.provider(server, name=name))))
    req = server.requests[0]
    golden = "body_openai.json" if name == "openai" else "body_max_tokens.json"
    assert req.method == "POST" and req.content == _golden_bytes(golden)
    assert req.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert req.headers["content-type"] == "application/json"
    assert req.headers["accept"] == "text/event-stream"
    assert req.headers["accept-encoding"] == "identity"


@pytest.mark.parametrize(("name", "field"), [("openai", "max_completion_tokens"), ("openrouter", "max_tokens"),
                                             ("ollama", "max_tokens"), ("lmstudio", "max_tokens"),
                                             ("vllm", "max_tokens")])  # fmt: skip
def test_token_field_defaults_by_provider(name: str, field: str) -> None:
    assert OpenAICompatConfig(base_url=HTTPS, key_env=ENV, name=name).token_field == field


def test_token_field_override_and_bad_value(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([sse("openai_done.txt")]))
    asyncio.run(collect(env.run(env.provider(server, token_field="max_tokens"))))
    assert server.requests[0].content == _golden_bytes("body_max_tokens.json")
    with pytest.raises(ValueError, match="token_field"):
        OpenAICompatConfig(base_url=HTTPS, key_env=ENV, name="openai", token_field="max_new_tokens")


def test_image_request_matches_golden(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([sse("openai_done.txt")]))
    asyncio.run(collect(env.run(env.provider(server), request(images=(PNG,)))))
    assert server.requests[0].content == _golden_bytes("body_image.json")


@pytest.mark.parametrize(("base", "url"), [
    ("https://api.example.test/v1", "https://api.example.test/v1/chat/completions"),
    ("https://api.example.test/v1/", "https://api.example.test/v1/chat/completions"),
    ("https://api.example.test", "https://api.example.test/chat/completions"),
    ("https://api.example.test/", "https://api.example.test/chat/completions"),
    ("http://127.0.0.1:1234/v1", "http://127.0.0.1:1234/v1/chat/completions"),
    ("http://[::1]:8000/v1/", "http://[::1]:8000/v1/chat/completions"),
])  # fmt: skip
def test_endpoint_url_goldens(tmp_path: Path, monkeypatch: Any, base: str, url: str) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([sse("openai_done.txt")]))
    asyncio.run(collect(env.run(env.provider(server, base_url=base))))
    assert str(server.requests[0].url) == url


def test_every_byte_split_gives_the_same_chunks(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    data = sse("openai_done.txt")
    for cut in range(len(data) + 1):
        server = stream_server(Body([data[:cut], data[cut:]]))
        got = asyncio.run(collect(env.provider(server).stream(request())))
        assert [c.text for c in got] == ["tap ", "the blue button"], cut
    server = stream_server(Body([data[i : i + 1] for i in range(len(data))]))
    assert [c.text for c in asyncio.run(collect(env.provider(server).stream(request())))] == [
        "tap ", "the blue button"]  # fmt: skip


def test_skipped_shapes_and_seq_over_yielded_chunks(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    pieces = [
        delta(""),  # empty content: not yielded, no ttft
        event({"choices": []}),
        event({"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}),
        event({"choices": [{"index": 0, "delta": {"content": None}}]}),
        event({"choices": [{"index": 0, "delta": {"role": "assistant"}}]}),
        delta("a", reasoning="thinking", prompt_filter_results=[]),
        event({"choices": [{"index": 0, "delta": {"reasoning_content": "hmm", "content": None}}]}),
        delta("b"),
        b"event: message\n" + delta("c"),
        delta(None, "stop"),
        DONE,
    ]
    server = stream_server(Body(pieces, before=env.tick(5)))
    got = asyncio.run(collect(env.run(env.provider(server))))
    assert [(c.seq, c.text) for c in got] == [(0, "a"), (1, "b"), (2, "c")]
    assert env.spans()[0] == {**env.spans()[0], "span": "ttft", "ms": 30.0}


def test_length_finish_adds_one_final_empty_truncated_chunk(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([delta("tap"), delta(None, "length"), DONE]))
    got = asyncio.run(collect(env.run(env.provider(server))))
    assert [(c.seq, c.text, c.truncated) for c in got] == [(0, "tap", False), (1, "", True)]


def test_length_with_content_in_the_same_delta(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([delta("tap", "length"), DONE]))
    got = asyncio.run(collect(env.run(env.provider(server))))
    assert [(c.text, c.truncated) for c in got] == [("tap", False), ("", True)]


def test_truncated_only_chunk_does_not_fire_ttft(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([delta(""), delta(None, "length"), DONE]))
    got = asyncio.run(collect(env.run(env.provider(server))))
    assert [(c.text, c.truncated) for c in got] == [("", True)]
    assert [(s["span"], s["outcome"]) for s in env.spans()] == [("inference", "ok")]


def test_first_chunk_arrives_before_the_body_ends(tmp_path: Path, monkeypatch: Any) -> None:
    """No read-side buffering: one small event comes out while the server is still sending."""
    env = Env(tmp_path, monkeypatch)
    body = Body([delta("tap")], stall=True)

    async def main() -> str:
        gen = env.provider(stream_server(body)).stream(request())
        chunk = await asyncio.wait_for(anext(gen), 1)
        await gen.aclose()
        return chunk.text

    assert asyncio.run(main()) == "tap"
    assert body.closed


def test_names_are_checked_and_lmstudio_vllm_exist() -> None:
    assert {"lmstudio", "vllm"} <= PROVIDERS
    for name in ("lmstudio", "vllm", "ollama"):
        OpenAICompatConfig(base_url="http://localhost:1234/v1", key_env=ENV, name=name)
    with pytest.raises(ValueError, match="name"):
        OpenAICompatConfig(base_url=HTTPS, key_env=ENV, name="nope")


@pytest.mark.parametrize("field", ["connect_s", "read_s", "total_s"])
@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), "5"])
def test_bad_timeouts_rejected(field: str, value: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        OpenAICompatConfig(base_url=HTTPS, key_env=ENV, name="openai", **{field: value})  # type: ignore[arg-type]


def test_provider_needs_a_config() -> None:
    with pytest.raises(TypeError):
        OpenAICompatProvider("https://api.example.test", clock=None)  # type: ignore[arg-type]


def test_injected_client_is_never_closed(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([sse("openai_done.txt")]))
    client = server.client()
    asyncio.run(collect(env.run(env.provider(server, client=client))))
    assert not client.is_closed
    server2 = stream_server(Body([b"data: nope\n\n"]))
    client2 = server2.client()
    asyncio.run(failure(env.run(env.provider(server2, client=client2))))
    assert not client2.is_closed


def test_adapter_client_is_closed_on_end_and_on_cancel(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    made: list[httpx.AsyncClient] = []
    bodies = [Body([sse("openai_done.txt")]), Body([delta("tap")], stall=True)]

    def fake_new_client(connect_s: float, read_s: float) -> httpx.AsyncClient:
        server = stream_server(bodies[len(made)])
        made.append(server.client(follow_redirects=False, trust_env=False))
        return made[-1]

    monkeypatch.setattr("hc.providers.openai_compat.new_client", fake_new_client)
    config = OpenAICompatConfig(base_url=HTTPS, key_env=ENV, name="openai")
    provider = OpenAICompatProvider(config, clock=env.clock)
    asyncio.run(collect(env.run(provider)))
    assert made[0].is_closed

    async def cancel() -> None:
        task = asyncio.ensure_future(collect(provider.stream(request())))
        while bodies[1].pulled == 0:
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel())
    assert made[1].is_closed and bodies[1].closed


def test_cancellation_through_stream_turn_closes_the_response(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    body = Body([delta("tap"), delta(" more")], stall=True)

    async def main() -> None:
        gen = env.run(env.provider(stream_server(body)))
        assert (await anext(gen)).text == "tap"
        await gen.aclose()

    asyncio.run(main())
    assert body.closed
    assert env.spans()[-1]["outcome"] == "cancelled"


def test_provider_error_type_is_kept(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    _, err = asyncio.run(failure(env.provider(stream_server(Body([b"data: {\n\n"]))).stream(request())))
    assert type(err) is ProviderError

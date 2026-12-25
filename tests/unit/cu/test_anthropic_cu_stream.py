"""Release 2 item 1: the Anthropic computer-use reply read as a stream (offline: a mock transport that
sends a recorded event stream with the tool input split into partial JSON pieces)."""

import json
from typing import Any

import httpx
import pytest

from hc.providers.anthropic_cu import AnthropicCuConfig, AnthropicCuProvider
from hc.providers.anthropic_cu_stream import CuStreamReader
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuContent, CuImage, CuTurn
from hc.providers.sse import SSEEvent

IMG = CuImage("image/jpeg", "AAAA")


def ev(name: str, **data: Any) -> bytes:
    return f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode()


def tool(index: int, tid: str, name: str, pieces: list[str], toolset: bool = True) -> list[bytes]:
    block: dict[str, Any] = {"type": "tool_use", "id": tid, "name": name, "input": {}}
    if toolset:
        block["toolset_name"] = "computer"
    out = [ev("content_block_start", index=index, content_block=block)]
    out += [ev("content_block_delta", index=index, delta={"type": "input_json_delta", "partial_json": p})
            for p in pieces]  # fmt: skip
    return [*out, ev("content_block_stop", index=index)]


def recorded(stop: str = "tool_use") -> list[bytes]:
    return [
        ev("message_start", message={"usage": {"input_tokens": 12, "cache_read_input_tokens": 4000}}),
        ev(
            "content_block_start",
            index=0,
            content_block={"type": "thinking", "thinking": "", "signature": ""},
        ),
        ev("content_block_delta", index=0, delta={"type": "thinking_delta", "thinking": "click then type"}),
        ev("content_block_delta", index=0, delta={"type": "signature_delta", "signature": "sig1"}),
        ev("content_block_stop", index=0),
        ev("ping"),
        *tool(1, "toolu_1", "left_click", ['{"coordi', 'nate": [64', "0, 120]}"]),
        ev("content_block_start", index=2, content_block={"type": "text", "text": ""}),
        ev("content_block_delta", index=2, delta={"type": "text_delta", "text": "Typing now."}),
        ev("content_block_stop", index=2),
        *tool(3, "toolu_2", "type", ['{"text": "lo-fi"}']),
        ev("message_delta", delta={"stop_reason": stop}, usage={"output_tokens": 55}),
        ev("message_stop"),
    ]


def provider(events: list[bytes], monkeypatch: pytest.MonkeyPatch, *, status: int = 200,
             seen: list[httpx.Request] | None = None) -> AnthropicCuProvider:  # fmt: skip
    monkeypatch.setenv("HC_ANTHROPIC_KEY", "sk-test-key")

    def answer(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if status != 200:
            return httpx.Response(status, json={"type": "error", "error": {"type": "overloaded_error"}})
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"".join(events))

    from hc.providers import http_common

    monkeypatch.setattr(http_common, "new_client", lambda *a, **k: httpx.AsyncClient(
        transport=httpx.MockTransport(answer), trust_env=False))  # fmt: skip
    return AnthropicCuProvider(AnthropicCuConfig())


@pytest.mark.asyncio
async def test_calls_come_out_one_by_one_then_the_turn_and_the_history_keeps_the_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []
    cu = provider(recorded(), monkeypatch, seen=seen)
    assert cu.streams
    history = cu.new_history("SYSTEM")
    items = [item async for item in cu.step_stream(history, CuContent(text="Task: x", image=IMG))]
    body = json.loads(seen[0].content)
    assert body["stream"] is True and seen[0].headers["x-api-key"] == "sk-test-key"
    assert seen[0].headers["accept"] == "text/event-stream"
    assert [i["id"] for i in items[:2]] == ["toolu_1", "toolu_2"] and isinstance(items[2], CuTurn)
    assert items[0]["input"] == {"coordinate": [640, 120]} and items[0]["toolset_name"] == "computer"
    turn = items[2]
    assert [c["name"] for c in turn.calls] == ["left_click", "type"]
    assert turn.text == "Typing now." and turn.stop_reason == "tool_use"
    assert turn.usage.input_tokens == 12 and turn.usage.output_tokens == 55 and turn.usage.cache_read == 4000
    assert turn.first_call_ms > 0
    kept = history.messages[-1]
    assert kept["role"] == "assistant"
    assert kept["content"][0] == {"type": "thinking", "thinking": "click then type", "signature": "sig1"}
    assert [b["type"] for b in kept["content"]] == ["thinking", "tool_use", "text", "tool_use"]


@pytest.mark.asyncio
async def test_an_error_status_is_a_fixed_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    cu = provider([], monkeypatch, status=529)
    with pytest.raises(ProviderError) as got:
        [item async for item in cu.step_stream(cu.new_history("S"), CuContent(text="x"))]
    assert "sk-test" not in str(got.value)


@pytest.mark.asyncio
async def test_a_stream_cut_before_message_stop_fails_after_the_calls_it_gave(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = recorded()[:-2]
    cu = provider(events, monkeypatch)
    out: list[Any] = []
    with pytest.raises(ProviderError):
        async for item in cu.step_stream(cu.new_history("S"), CuContent(text="x")):
            out.append(item)
    assert [i["id"] for i in out] == ["toolu_1", "toolu_2"]


def test_a_tool_input_cut_by_max_tokens_becomes_an_empty_object() -> None:
    reader = CuStreamReader()
    got: list[Any] = []
    for raw in [recorded()[0], *tool(0, "toolu_9", "left_click", ['{"coordinate": [1']),
                ev("message_delta", delta={"stop_reason": "max_tokens"}), ev("message_stop")]:  # fmt: skip
        name, data = raw.decode().split("\n")[:2]
        got += reader.read(SSEEvent(name.removeprefix("event: "), data.removeprefix("data: ")))
    assert got[0]["input"] == {} and isinstance(got[1], CuTurn) and got[1].stop_reason == "max_tokens"


def test_an_unknown_event_is_ignored_and_a_mismatched_type_refused() -> None:
    reader = CuStreamReader()
    assert reader.read(SSEEvent("brand_new_event", "not json")) == []
    with pytest.raises(ProviderError):
        reader.read(SSEEvent("message_start", json.dumps({"type": "ping"})))


def test_a_client_the_stream_core_refuses_keeps_the_whole_reply_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_ANTHROPIC_KEY", "sk-test-key")
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))  # not pooled
    assert not AnthropicCuProvider(AnthropicCuConfig(), client=client).streams

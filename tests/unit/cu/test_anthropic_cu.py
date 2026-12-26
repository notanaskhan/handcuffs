"""vision-core: the Anthropic computer-use request (toolset per the docs, caching, pruning) on a mock
transport."""

import json
from typing import Any

import httpx
import pytest

from hc.providers.anthropic_cu import (
    PLACEHOLDER,
    PRUNE_BETA,
    AnthropicCuConfig,
    AnthropicCuProvider,
    History,
    prune,
    request_body,
)
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuContent, CuImage, CuResult

pytestmark = pytest.mark.asyncio
IMG = CuImage("image/jpeg", "AAAA")


def answer(content: list[dict[str, Any]], stop: str = "tool_use") -> dict[str, Any]:
    return {"content": content, "stop_reason": stop,
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 4000,
                      "cache_creation_input_tokens": 0}}  # fmt: skip


class Recorder:
    def __init__(self, *answers: dict[str, Any], status: int = 200) -> None:
        self.answers, self.status = list(answers), status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(
            self.status, json=self.answers.pop(0) if self.answers else answer([], "end_turn")
        )

    def body(self, i: int) -> dict[str, Any]:
        out: dict[str, Any] = json.loads(self.requests[i].content)
        return out


def provider(rec: Recorder, monkeypatch: pytest.MonkeyPatch) -> AnthropicCuProvider:
    monkeypatch.setenv("HC_ANTHROPIC_KEY", "sk-test-key")
    client = httpx.AsyncClient(transport=httpx.MockTransport(rec))
    return AnthropicCuProvider(AnthropicCuConfig(), client=client)


async def test_request_uses_the_toolset_without_a_beta_header(monkeypatch: pytest.MonkeyPatch) -> None:
    call = {"type": "tool_use", "id": "toolu_1", "name": "left_click", "toolset_name": "computer",
            "input": {"coordinate": [1, 2]}}  # fmt: skip
    rec = Recorder(answer([{"type": "thinking", "thinking": "", "signature": "s"}, call]))
    cu = provider(rec, monkeypatch)
    history = cu.new_history("SYSTEM")
    turn = await cu.step(history, CuContent(text="Task: x", image=IMG))
    body = rec.body(0)
    assert body["model"] == "claude-sonnet-5-6" and body["tools"][0] == {"type": "computer_toolset_20260801"}
    assert "anthropic-beta" not in rec.requests[0].headers
    assert rec.requests[0].headers["x-api-key"] == "sk-test-key"
    names = {t.get("name") for t in body["tools"][1:]}
    assert names == {
        "launch",
        "open_url",
        "spotlight",
        "space_left",
        "space_right",
        "paste",
        "task_done",
        "ask_user",
        "media",
        "window",
        "files",
        "calendar",
        "reminders",
        "contacts",
        "map",
        "pick",
        "press",
        "type_into",
        "choose",
        "set",
        "hover",
        "drag",
    }  # ADR 0076, 0077 (task_done), 0078 (media, window), 0079 (files), v0.2 (ask_user), 0085, v1.25 (map),
    # v1.28 (forms), v1.29 (hover, drag), 2026-12-26 (pick)
    assert body["tools"][-1]["strict"] is True
    assert body["messages"][0]["content"][0]["type"] == "text"  # instruction text before the screenshot
    assert turn.calls == (call,) and turn.usage.cache_read == 4000
    assert history.messages[-1]["content"][0]["type"] == "thinking"  # kept verbatim (preserved thinking)


async def test_results_echo_the_toolset_and_at_most_four_cache_breakpoints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = Recorder(*(answer([]) for _ in range(4)))
    cu = provider(rec, monkeypatch)
    history = cu.new_history("SYSTEM")
    await cu.step(history, CuContent(text="Task", image=IMG))
    for n in range(3):
        result = CuResult(f"toolu_{n}", "computer", text="done", image=IMG)
        await cu.step(history, CuContent(results=(result,)))
    body = json.dumps(rec.body(3))
    assert body.count('"cache_control"') <= 4
    last = rec.body(3)["messages"][-1]["content"][0]
    assert last["toolset_name"] == "computer" and last["type"] == "tool_result"


async def test_pruning_keeps_two_screenshots_and_sends_the_drop_block_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = Recorder(*(answer([]) for _ in range(3)))
    cu = provider(rec, monkeypatch)
    history = cu.new_history("SYSTEM")
    await cu.step(history, CuContent(text="Task", image=IMG))
    await cu.step(history, CuContent(results=(CuResult("toolu_a", "computer", image=IMG),)))
    assert "anthropic-beta" not in rec.requests[1].headers
    await cu.step(history, CuContent(results=(CuResult("toolu_b", "computer", image=IMG),)))
    assert rec.requests[2].headers["anthropic-beta"] == PRUNE_BETA
    body = rec.body(2)
    assert body["thinking"] == {
        "type": "adaptive",
        "block_binding": {"prefix_mismatch_behavior": "drop_block"},
    }
    text = json.dumps(body)
    assert text.count('"type": "image"') == 2 and PLACEHOLDER in text


def test_prune_is_a_no_op_under_the_limit() -> None:
    history = History("s", [{"role": "user", "content": [{"type": "image", "source": {}}]}])
    prune(history, 2)
    assert not history.pruned and request_body(history, AnthropicCuConfig()).get("thinking") is None


async def test_errors_are_fixed_text(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder({"type": "error", "error": {"type": "overloaded_error", "message": "SECRET upstream"}},
                   status=529)  # fmt: skip
    cu = provider(rec, monkeypatch)
    with pytest.raises(ProviderError) as info:
        await cu.step(cu.new_history("s"), CuContent(text="t"))
    assert "overloaded_error" in str(info.value) and "SECRET" not in str(info.value)

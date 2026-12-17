"""F116: provider-reported usage from each stream reader (docs/sprints/F116.md section 2, rev 2 4-7, 10)."""

import json
from typing import Any

import pytest

from hc.core.spans import COUNT_MAX
from hc.providers.anthropic_events import AnthropicReader
from hc.providers.base import Chunk, ProviderRequest, valid_chunk
from hc.providers.gemini_events import GeminiReader
from hc.providers.openai_compat import OpenAICompatConfig, OpenAICompatProvider, _Reader, request_body
from hc.providers.sse import SSEEvent
from hc.telemetry.usage import Usage, usage_from
from unit.providers.compat_helpers import request

# --- Usage and usage_from -----------------------------------------------------------------------------------


def test_usage_validates() -> None:
    assert Usage(1, 0) == Usage(input_tokens=1, output_tokens=0)
    for bad in [(0, 1), (-1, 1), (1, -1), (True, 1), (1, 1.0), (COUNT_MAX + 1, 1), (1, COUNT_MAX + 1)]:
        with pytest.raises((TypeError, ValueError)):
            Usage(*bad)  # type: ignore[arg-type]


def test_usage_from_checks_fields_then_sums() -> None:
    assert usage_from([3, 4, 5], [6]) == Usage(12, 6)
    half = COUNT_MAX // 2 + 1
    assert usage_from([half, half], [1]) is None  # each field under the cap, the sum over it
    assert usage_from([1], [half, half]) is None
    for bad in ["3", True, -1, 1.5, None, COUNT_MAX + 1]:
        assert usage_from([bad], [1]) is None
        assert usage_from([1], [bad]) is None
    assert usage_from([0, 0, 0], [5]) is None  # zero input is malformed (rev 2 item 5)


def test_chunk_usage_type_is_checked() -> None:
    assert valid_chunk(Chunk(0, "", usage=Usage(1, 1)))
    assert not valid_chunk(Chunk(0, "", usage=(1, 1)))  # type: ignore[arg-type]

    class Sub(Usage):
        pass

    assert not valid_chunk(Chunk(0, "", usage=Sub(1, 1)))


# --- Anthropic ----------------------------------------------------------------------------------------------


def a_event(obj: dict[str, Any]) -> SSEEvent:
    return SSEEvent(obj["type"], json.dumps(obj))


def a_start(usage: object) -> SSEEvent:
    return a_event({"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant",
                                                         "content": [], "usage": usage}})  # fmt: skip


def a_text(text: str) -> SSEEvent:
    return a_event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}})


def a_delta(usage: object, stop: str | None = "end_turn") -> SSEEvent:
    return a_event({"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                    "usage": usage})  # fmt: skip


def a_run(*events: SSEEvent) -> list[Chunk]:
    reader = AnthropicReader()
    out: list[Chunk] = []
    for event in [*events, a_event({"type": "message_stop"})]:
        out += reader.read(event)
    assert reader.done
    return out


def test_anthropic_usage_sums_cache_fields_and_takes_last_cumulative_output() -> None:
    start = a_start({"input_tokens": 100, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 30,
                     "output_tokens": 1})  # fmt: skip
    chunks = a_run(start, a_text("tap e1\n"), a_delta({"output_tokens": 7}, stop=None),
                   a_delta({"output_tokens": 15}))  # fmt: skip
    assert [c.text for c in chunks] == ["tap e1\n", ""]
    assert chunks[-1].usage == Usage(150, 15) and not chunks[-1].truncated
    assert [c.seq for c in chunks] == [0, 1]


def test_anthropic_delta_input_overrides_start() -> None:
    chunks = a_run(a_start({"input_tokens": 5, "output_tokens": 1}), a_text("x"),
                   a_delta({"input_tokens": 10682, "cache_creation_input_tokens": 0,
                            "cache_read_input_tokens": 0,
                            "output_tokens": 510}))  # fmt: skip
    assert chunks[-1].usage == Usage(10682, 510)


def test_anthropic_truncated_chunk_carries_usage() -> None:
    chunks = a_run(a_start({"input_tokens": 9, "output_tokens": 1}), a_text("x"),
                   a_delta({"output_tokens": 1024}, stop="max_tokens"))  # fmt: skip
    assert chunks[-1].truncated and chunks[-1].usage == Usage(9, 1024)
    assert len(chunks) == 2


@pytest.mark.parametrize(
    "usage",
    [None, "lots", {"input_tokens": "9"}, {"input_tokens": True}, {"input_tokens": -1}, {"input_tokens": 0},
     {"input_tokens": COUNT_MAX // 2 + 1, "cache_read_input_tokens": COUNT_MAX // 2 + 1}, {}],
)  # fmt: skip
def test_anthropic_malformed_usage_is_ignored_text_kept(usage: object) -> None:
    chunks = a_run(a_start(usage), a_text("tap e1\n"), a_delta({"output_tokens": 3}))
    assert [c.text for c in chunks] == ["tap e1\n"]
    assert all(c.usage is None for c in chunks)


def test_anthropic_bad_delta_usage_is_ignored() -> None:
    chunks = a_run(a_start({"input_tokens": 9, "output_tokens": 1}), a_text("x"), a_delta("oops"))
    assert chunks[-1].usage == Usage(9, 1)


# --- OpenAI-compatible --------------------------------------------------------------------------------------


def o_event(obj: object) -> SSEEvent:
    return SSEEvent(None, json.dumps(obj))


def o_text(text: str, finish: str | None = None) -> SSEEvent:
    return o_event({"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}],
                    "usage": None})  # fmt: skip


def o_usage(prompt: object, completion: object) -> SSEEvent:
    return o_event({"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                                             "prompt_tokens_details": {"cached_tokens": 3},
                                             "completion_tokens_details": {"reasoning_tokens": 2}},
                    })  # fmt: skip


def o_run(*events: SSEEvent) -> list[Chunk]:
    reader = _Reader()
    out: list[Chunk] = []
    for event in [*events, SSEEvent(None, "[DONE]")]:
        out += reader.read(event)
    assert reader.done
    return out


def test_openai_usage_chunk_before_done() -> None:
    chunks = o_run(o_text("tap e1\n"), o_text("", "stop"), o_usage(120, 30))
    assert [c.text for c in chunks] == ["tap e1\n", ""]
    assert chunks[-1].usage == Usage(120, 30)


def test_openai_last_valid_usage_wins_and_bad_one_is_ignored() -> None:
    chunks = o_run(o_text("x"), o_usage(10, 1), o_usage(20, 2), o_usage("x", 3))
    assert chunks[-1].usage == Usage(20, 2)


def test_openai_truncated_with_usage() -> None:
    chunks = o_run(o_text("x", "length"), o_usage(10, 1024))
    assert chunks[-1].truncated and chunks[-1].usage == Usage(10, 1024)


@pytest.mark.parametrize("prompt", [0, -5, True, COUNT_MAX + 1, None])
def test_openai_malformed_usage_kept_out(prompt: object) -> None:
    chunks = o_run(o_text("tap e1\n"), o_usage(prompt, 3))
    assert [c.text for c in chunks] == ["tap e1\n"] and chunks[-1].usage is None


def config(name: str, base_url: str, **kw: Any) -> OpenAICompatConfig:
    return OpenAICompatConfig(base_url=base_url, key_env=f"HC_{name.upper()}_KEY", name=name, **kw)


def body_of(
    provider: OpenAICompatProvider, req: ProviderRequest, monkeypatch: Any, env: str
) -> dict[str, Any]:
    monkeypatch.setenv(env, "k" * 20)
    _, body = provider._prepare(req)
    return dict(json.loads(body))


@pytest.mark.parametrize(
    ("name", "url", "wanted"),
    [("openai", "https://api.openai.com/v1", True),
     ("openai", "https://proxy.example.com/v1", False),
     ("openai", "https://api.openai.com:8443/v1", False),
     ("openrouter", "https://openrouter.ai/api/v1", False),
     ("ollama", "http://localhost:11434/v1", False),
     ("vllm", "http://localhost:8000/v1", False)],
)  # fmt: skip
def test_stream_options_only_for_openai_on_its_own_host(
    name: str, url: str, wanted: bool, monkeypatch: Any
) -> None:
    from hc.core.clock import FakeClock

    provider = OpenAICompatProvider(config(name, url), clock=FakeClock())
    got = body_of(provider, request(), monkeypatch, f"HC_{name.upper()}_KEY")
    assert ("stream_options" in got) is wanted
    if wanted:
        assert got["stream_options"] == {"include_usage": True}


def test_other_bodies_are_unchanged() -> None:
    req = request()
    assert request_body(req, "max_tokens") == request_body(req, "max_tokens", include_usage=False)
    assert b"stream_options" not in request_body(req, "max_tokens")


# --- Gemini -------------------------------------------------------------------------------------------------


def g_event(obj: object) -> SSEEvent:
    return SSEEvent(None, json.dumps(obj))


def g_text(text: str, finish: str | None = None, usage: object = None) -> SSEEvent:
    candidate: dict[str, Any] = {"content": {"role": "model", "parts": [{"text": text}]}}
    if finish:
        candidate["finishReason"] = finish
    obj: dict[str, Any] = {"candidates": [candidate]}
    if usage is not None:
        obj["usageMetadata"] = usage
    return g_event(obj)


def g_run(*events: SSEEvent) -> list[Chunk]:
    reader = GeminiReader()
    out: list[Chunk] = []
    for event in events:
        out += reader.read(event)
    return out + reader.end()


def test_gemini_stop_then_usage_only_chunk() -> None:
    chunks = g_run(g_text("tap e1\n", "STOP", {"promptTokenCount": 5}),
                   g_event({"usageMetadata": {"promptTokenCount": 40, "toolUsePromptTokenCount": 2,
                                              "candidatesTokenCount": 7, "thoughtsTokenCount": 11,
                                              "totalTokenCount": 60}}))  # fmt: skip
    assert [c.text for c in chunks] == ["tap e1\n", ""]
    assert chunks[-1].usage == Usage(42, 18) and not chunks[-1].truncated


def test_gemini_max_tokens_chunk_carrying_usage() -> None:
    chunks = g_run(g_text("x", "MAX_TOKENS", {"promptTokenCount": 9, "candidatesTokenCount": 1024}))
    assert [c.text for c in chunks] == ["x", ""]
    assert chunks[-1].truncated and chunks[-1].usage == Usage(9, 1024)


def test_gemini_usage_on_chunk_without_candidates_before_text() -> None:
    chunks = g_run(g_event({"usageMetadata": {"promptTokenCount": 3}}), g_text("x", "STOP"))
    assert chunks[-1].usage == Usage(3, 0)


@pytest.mark.parametrize(
    "usage",
    [{"promptTokenCount": 0}, {"promptTokenCount": "9"}, {"candidatesTokenCount": 3}, "x",
     {"promptTokenCount": COUNT_MAX // 2 + 1, "toolUsePromptTokenCount": COUNT_MAX // 2 + 1},
     {"promptTokenCount": 3, "candidatesTokenCount": COUNT_MAX // 2 + 1,
      "thoughtsTokenCount": COUNT_MAX // 2 + 1}],
)  # fmt: skip
def test_gemini_malformed_usage_ignored(usage: object) -> None:
    chunks = g_run(g_text("tap e1\n", "STOP", usage))
    assert [c.text for c in chunks] == ["tap e1\n"] and all(c.usage is None for c in chunks)


def test_gemini_last_valid_wins_over_later_bad() -> None:
    chunks = g_run(g_text("x", "STOP", {"promptTokenCount": 3, "candidatesTokenCount": 1}),
                   g_event({"usageMetadata": {"promptTokenCount": "bad"}}))  # fmt: skip
    assert chunks[-1].usage == Usage(3, 1)


def test_anthropic_null_in_delta_never_erases_a_good_start_value() -> None:
    """Security LOW 3: only values that pass the int check are merged."""
    start = a_start({"input_tokens": 9, "cache_read_input_tokens": 4, "output_tokens": 1})
    late = a_delta({"input_tokens": None, "cache_read_input_tokens": "x", "output_tokens": 5})
    chunks = a_run(start, a_text("x"), late)
    assert chunks[-1].usage == Usage(13, 5)

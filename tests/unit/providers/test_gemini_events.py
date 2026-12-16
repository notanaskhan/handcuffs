"""F086: Gemini stream events, finish and block reasons, errors and skipped shapes (F086.md rev 2)."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from unit.providers.adapter_helpers import (
    GEMINI,
    GEMINI_KEY,
    GEMINI_USAGE,
    AdapterEnv,
    assert_clean,
    gemini_candidate,
    gemini_event,
    gemini_finish,
    gemini_fixture,
    gemini_text,
)
from unit.providers.compat_helpers import Body, Server, collect, failure, request, stream_server

STOPPED = "provider stopped the response"
BLOCKED = "provider blocked the prompt"
MID_STREAM = "provider reported an error mid-stream"
SHAPE = "unexpected stream shape"
ENDED = "stream ended early"
FINISH_ALLOWED = ["SAFETY", "RECITATION", "OTHER", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "LANGUAGE",
                  "IMAGE_SAFETY", "MALFORMED_FUNCTION_CALL", "FINISH_REASON_UNSPECIFIED"]  # fmt: skip
BLOCK_ALLOWED = ["SAFETY", "OTHER", "BLOCKLIST", "PROHIBITED_CONTENT", "IMAGE_SAFETY"]


def env_for(tmp: Path, monkeypatch: Any) -> AdapterEnv:
    return AdapterEnv(tmp, monkeypatch, GEMINI)


def errors(env: AdapterEnv, server: Server) -> list[BaseException]:
    got = []
    for wrap in (False, True):
        provider = env.provider(server)
        gen = env.run(provider) if wrap else provider.stream(request())
        got.append(asyncio.run(failure(gen))[1])
    return got


def run_pieces(env: AdapterEnv, pieces: list[bytes]) -> list[tuple[str, bool]]:
    got = asyncio.run(collect(env.run(env.provider(stream_server(Body(pieces))))))
    return [(c.text, c.truncated) for c in got]


def test_thought_and_non_text_parts_are_skipped(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [p + b"\n\n" for p in gemini_fixture("thinking.txt").split(b"\n\n") if p]
    body = Body(pieces, before=env.tick(10))
    got = asyncio.run(collect(env.run(env.provider(stream_server(body)))))
    assert [(c.seq, c.text) for c in got] == [(0, "click"), (1, " Save now")]
    joined = "".join(c.text for c in got)
    assert "secret plan" not in joined and "ignored thought" not in joined
    spans = env.spans()
    assert spans[0]["span"] == "ttft" and spans[0]["ms"] == 40.0  # comment, thought, signature, text
    assert spans[1]["outcome"] == "ok"


def test_every_byte_split_of_the_thinking_fixture(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    data = gemini_fixture("thinking.txt")
    for cut in range(0, len(data) + 1, 7):
        got = asyncio.run(
            collect(env.provider(stream_server(Body([data[:cut], data[cut:]]))).stream(request()))
        )
        assert [c.text for c in got] == ["click", " Save now"], cut


@pytest.mark.parametrize("piece", [
    GEMINI_USAGE,
    gemini_event({"candidates": [], "usageMetadata": {"totalTokenCount": 1}}),
    gemini_candidate(),  # no content
    gemini_event({"candidates": [{"index": 0, "content": {"role": "model"}}]}),  # no parts
    gemini_candidate([]),
    gemini_candidate([{"text": ""}]),
    gemini_candidate([{"thought": True, "text": "hidden"}]),
    gemini_candidate([{"thoughtSignature": "c2ln"}]),
    gemini_candidate([{"inlineData": {"mimeType": "image/png", "data": "iVBORw0KGgo="}}]),
    gemini_candidate([{"functionCall": {"name": "fake_tool", "args": {}}}]),
    gemini_event({"promptFeedback": {"safetyRatings": []}, "candidates": []}),
    gemini_event({"error": None, "usageMetadata": {}}),
])  # fmt: skip
def test_shapes_that_are_skipped(tmp_path: Path, monkeypatch: Any, piece: bytes) -> None:
    env = env_for(tmp_path, monkeypatch)
    assert run_pieces(env, [gemini_text("a"), piece, gemini_text("b"), gemini_finish()]) == [
        ("a", False),
        ("b", False),
    ]


def test_parts_concatenate_and_finish_chunk_text_is_kept(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [gemini_candidate([{"text": "tap "}, {"text": "the"}]),
              gemini_candidate([{"text": " end"}], "STOP"), GEMINI_USAGE, GEMINI_USAGE]  # fmt: skip
    assert run_pieces(env, pieces) == [("tap the", False), (" end", False)]


def test_only_the_first_candidate_is_read(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    two = gemini_event({"candidates": [
        {"index": 0, "content": {"role": "model", "parts": [{"text": "one"}]}, "finishReason": "STOP"},
        {"index": 1, "content": {"role": "model", "parts": [{"text": "two"}]}, "finishReason": "SAFETY"},
    ]})  # fmt: skip
    assert run_pieces(env, [two]) == [("one", False)]


def test_max_tokens_gives_a_truncated_chunk_only_at_eof(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    assert run_pieces(env, [gemini_fixture("max_tokens.txt")]) == [("tap the", False), ("", True)]
    assert env.spans()[-1]["outcome"] == "ok"
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(
        Body([gemini_fixture("max_tokens_cut.txt")]))))))  # fmt: skip
    assert [(c.text, c.truncated) for c in got] == [("tap the", False)] and str(err) == ENDED


def test_transport_error_after_max_tokens_is_not_a_truncated_success(tmp_path: Path,
                                                                    monkeypatch: Any) -> None:  # fmt: skip
    env = env_for(tmp_path, monkeypatch)
    body = Body([gemini_text("tap"), gemini_finish("MAX_TOKENS")], fail=httpx.ReadError("reset"))
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(body)))))
    assert [(c.text, c.truncated) for c in got] == [("tap", False)] and str(err) == "network error"


def test_event_cut_mid_way_after_stop_is_an_error(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    for tail in (b'data: {"usageMetadata"', b"data: {}", b"data: {}\n", b": keep-alive"):
        for err in errors(env, stream_server(Body([gemini_text("tap"), gemini_finish("STOP"), tail]))):
            assert str(err) == ENDED


def test_missing_finish_reason_is_an_error(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    for pieces in ([], [gemini_text("tap")], [gemini_text("tap"), GEMINI_USAGE]):
        for err in errors(env, stream_server(Body(pieces))):
            assert str(err) == ENDED


def test_safety_finish_stops_without_its_text(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    got, err = asyncio.run(
        failure(env.run(env.provider(stream_server(Body([gemini_fixture("safety.txt")])))))
    )
    assert [c.text for c in got] == ["tap the"] and str(err) == f"{STOPPED} (SAFETY)"
    assert env.spans()[-1]["outcome"] == "error"
    assert_clean(err, GEMINI_KEY, "unsafe words")


@pytest.mark.parametrize("reason", FINISH_ALLOWED)
def test_allowlisted_finish_reasons_are_named(tmp_path: Path, monkeypatch: Any, reason: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([gemini_text("tap"), gemini_finish(reason)]))):
        assert str(err) == f"{STOPPED} ({reason})"


@pytest.mark.parametrize("reason", ["FUTURE_REASON", "stop", "STOP ", 5, ["STOP"], GEMINI_KEY,
                                    "SAFETY\r\nX: 1"])  # fmt: skip
def test_other_finish_reasons_stop_unnamed(tmp_path: Path, monkeypatch: Any, reason: object) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([gemini_text("tap"), gemini_finish(reason)]))):
        assert str(err) == STOPPED
        assert_clean(err, GEMINI_KEY, "FUTURE")


def test_blocked_prompt(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([gemini_fixture("blocked.txt")]))):
        assert str(err) == f"{BLOCKED} (SAFETY)"
        assert_clean(err, GEMINI_KEY, "HARASSMENT")


@pytest.mark.parametrize(
    "reason", [*BLOCK_ALLOWED, "BLOCK_REASON_UNSPECIFIED", "FUTURE_BLOCK", 3, GEMINI_KEY]
)
def test_block_reasons(tmp_path: Path, monkeypatch: Any, reason: object) -> None:
    env = env_for(tmp_path, monkeypatch)
    piece = gemini_event({"promptFeedback": {"blockReason": reason}})
    named = reason in BLOCK_ALLOWED
    for err in errors(env, stream_server(Body([piece, gemini_finish()]))):
        assert str(err) == (f"{BLOCKED} ({reason})" if named else BLOCKED)
        assert_clean(err, GEMINI_KEY, "FUTURE")


def test_mid_stream_error_names_only_an_int_code(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    got, err = asyncio.run(
        failure(env.run(env.provider(stream_server(Body([gemini_fixture("error_mid_stream.txt")])))))
    )
    assert [c.text for c in got] == ["tap the"] and str(err) == f"{MID_STREAM} (code 503)"
    assert_clean(err, GEMINI_KEY, "upstream", "overloaded", "UNAVAILABLE")
    for code in ("503", 5.0, True, None, GEMINI_KEY):
        piece = gemini_event({"error": {"code": code, "message": f"upstream {GEMINI_KEY}", "status": "X"}})
        for err in errors(env, stream_server(Body([gemini_text("tap"), piece]))):
            assert str(err) == MID_STREAM
            assert_clean(err, GEMINI_KEY, "upstream")


@pytest.mark.parametrize("name", ["message", "error", "content_block_delta", "x"])
def test_any_named_event_is_an_error(tmp_path: Path, monkeypatch: Any, name: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    named = f"event: {name}\n".encode() + gemini_text("tap")
    for err in errors(env, stream_server(Body([named, gemini_finish()]))):
        assert str(err) == "unexpected event type"


@pytest.mark.parametrize(("data", "message"), [
    (b"data: {not json\n\n", "malformed JSON in stream"),
    (b"data: " + GEMINI_KEY.encode() + b"\n\n", "malformed JSON in stream"),
    (b"data: [DONE]\n\n", "malformed JSON in stream"),
    (b"data: [1, 2]\n\n", "unexpected stream shape"),
    (b'data: "text"\n\n', "unexpected stream shape"),
])  # fmt: skip
def test_malformed_data(tmp_path: Path, monkeypatch: Any, data: bytes, message: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([gemini_text("tap"), data, gemini_finish()]))):
        assert str(err) == message
        assert_clean(err, GEMINI_KEY, "not json")


@pytest.mark.parametrize("obj", [
    {"candidates": {"0": {}}},
    {"candidates": ["text"]},
    {"candidates": [{"content": "text"}]},
    {"candidates": [{"content": {"parts": {"text": "x"}}}]},
    {"candidates": [{"content": {"parts": ["x"]}}]},
    {"candidates": [{"content": {"parts": [{"text": 5}]}}]},
    {"candidates": [{"content": {"parts": [{"text": ["x"]}]}}]},
    {"promptFeedback": "blocked"},
])  # fmt: skip
def test_bad_shapes_are_errors(tmp_path: Path, monkeypatch: Any, obj: dict[str, Any]) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([gemini_event(obj), gemini_finish()]))):
        assert str(err) == SHAPE


def test_only_usage_chunks_may_follow_the_finish(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    got, err = asyncio.run(
        failure(env.run(env.provider(stream_server(Body([gemini_fixture("after_finish.txt")])))))
    )
    assert [c.text for c in got] == ["tap the"] and str(err) == SHAPE
    for late in (gemini_finish("STOP"), gemini_candidate(), gemini_event({"candidates": [{}]}),
                 gemini_event({"promptFeedback": {"blockReason": "SAFETY"}}),
                 gemini_event({"promptFeedback": {}})):  # fmt: skip
        for err in errors(env, stream_server(Body([gemini_text("tap"), gemini_finish("MAX_TOKENS"), late]))):
            assert str(err) == SHAPE
    for late in (GEMINI_USAGE, gemini_event({"candidates": [], "usageMetadata": {}}), gemini_event({})):
        assert run_pieces(env, [gemini_text("tap"), gemini_finish(), late, late]) == [("tap", False)]


def test_error_after_finish_is_still_an_error(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    late = gemini_event({"error": {"code": 500, "message": "late"}})
    for err in errors(env, stream_server(Body([gemini_text("tap"), gemini_finish(), late]))):
        assert str(err) == f"{MID_STREAM} (code 500)"


def test_text_in_a_block_chunk_is_not_yielded(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    piece = gemini_event({"promptFeedback": {"blockReason": "OTHER"}, "candidates": [
        {"content": {"parts": [{"text": "leak"}]}}]})  # fmt: skip
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(Body([piece]))))))
    assert got == [] and str(err) == f"{BLOCKED} (OTHER)"


def test_body_is_json_with_sorted_keys(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    server = stream_server(Body([gemini_text("a"), gemini_finish()]))
    asyncio.run(collect(env.provider(server).stream(request())))
    content = server.requests[0].content
    assert list(json.loads(content)) == ["contents", "generationConfig", "systemInstruction"]


@pytest.mark.parametrize("thought", [1, 0, "true", "false", [], {}, 1.0])
def test_non_bool_thought_is_a_shape_error(tmp_path: Path, monkeypatch: Any, thought: object) -> None:
    env = env_for(tmp_path, monkeypatch)
    piece = gemini_candidate([{"text": "maybe hidden", "thought": thought}])
    for err in errors(env, stream_server(Body([gemini_text("tap"), piece, gemini_finish()]))):
        assert str(err) == SHAPE
        assert_clean(err, GEMINI_KEY, "maybe hidden")


@pytest.mark.parametrize(
    ("thought", "texts"), [(None, ["a", "shown"]), (False, ["a", "shown"]), (True, ["a"])]
)
def test_bool_or_null_thought(tmp_path: Path, monkeypatch: Any, thought: object, texts: list[str]) -> None:
    env = env_for(tmp_path, monkeypatch)
    piece = gemini_candidate([{"text": "shown", "thought": thought}])
    got = run_pieces(env, [gemini_text("a"), piece, gemini_finish()])
    assert [t for t, _ in got] == texts

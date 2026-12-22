"""F085: Anthropic stream events, stop reasons and errors (docs/sprints/F085.md rev 2, ADR 0005)."""

import asyncio
import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from hc.providers.sse import SSEParser
from unit.providers.adapter_helpers import (
    ANTHROPIC,
    ANTHROPIC_KEY,
    BLOCK,
    PING,
    START,
    STOP,
    AdapterEnv,
    anthropic_event,
    anthropic_fixture,
    assert_clean,
    stop_reason,
    text_delta,
)
from unit.providers.compat_helpers import Body, Server, collect, failure, request, stream_server

ALLOWED = ["invalid_request_error", "authentication_error", "permission_error", "not_found_error",
           "conflict_error", "request_too_large", "rate_limit_error", "api_error", "overloaded_error",
           "billing_error", "timeout_error"]  # fmt: skip


def env_for(tmp: Path, monkeypatch: Any) -> AdapterEnv:
    return AdapterEnv(tmp, monkeypatch, ANTHROPIC)


def errors(env: AdapterEnv, server: Server) -> list[BaseException]:
    got = []
    for wrap in (False, True):
        provider = env.provider(server)
        gen = env.run(provider) if wrap else provider.stream(request())
        got.append(asyncio.run(failure(gen))[1])
    return got


def error_event(kind: object, message: str = f"upstream text {ANTHROPIC_KEY}") -> bytes:
    return anthropic_event({"type": "error", "error": {"type": kind, "message": message}})


def test_ping_is_ignored(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [PING, START, PING, BLOCK, PING, text_delta("tap"), PING, stop_reason("end_turn"), PING, STOP]
    got = asyncio.run(collect(env.provider(stream_server(Body(pieces))).stream(request())))
    assert [c.text for c in got] == ["tap"]


def test_unknown_events_are_ignored_undecoded(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    got = asyncio.run(
        collect(env.run(env.provider(stream_server(Body([anthropic_fixture("unknown_events.txt")])))))
    )
    assert [c.text for c in got] == ["tap"]
    assert env.spans()[-1]["outcome"] == "ok" and "FAKEDATA" not in env.log_text()


def test_unknown_event_flood_trips_the_per_feed_cap(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    unknown = b"event: future\ndata: {FAKEDATA}\n\n"  # small: 1,001 of them fit in one 64 KiB read
    fine = START + unknown * 998
    got = asyncio.run(collect(env.provider(stream_server(Body([fine, stop_reason("end_turn") + STOP])))
                              .stream(request())))  # fmt: skip
    assert got == []
    for err in errors(env, stream_server(Body([START + unknown * 1001, STOP]))):
        assert str(err) == "too many events in one read"
        assert_clean(err, ANTHROPIC_KEY, "FAKEDATA", "future_event")
    assert "FAKEDATA" not in env.log_text() and ANTHROPIC_KEY not in env.log_text()


def test_unknown_event_flood_hits_the_total_deadline(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    unknown = b"event: future_event\ndata: FAKEDATA-slow " + ANTHROPIC_KEY.encode() + b"\n\n"
    body = Body(itertools.chain([START + BLOCK + text_delta("tap")], itertools.repeat(unknown)),
                before=env.tick(1000))  # fmt: skip
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(body), total_s=60))))
    assert [c.text for c in got] == ["tap"] and str(err) == "turn took longer than the total deadline"
    assert 60 <= body.pulled <= 62 and body.closed
    assert_clean(err, ANTHROPIC_KEY, "FAKEDATA")
    assert "FAKEDATA" not in env.log_text() and env.spans()[-1]["outcome"] == "error"


@pytest.mark.parametrize("piece", [
    b'data: {"type": "message_start", "message": {}}\n\n',  # no event name
    anthropic_event({"type": "message_stop"}, name="message_start"),  # name and type differ
    anthropic_event({"type": "ping"}, name="message_stop"),
    b'event: ping\ndata: {"kind": "ping"}\n\n',
])  # fmt: skip
def test_unnamed_or_mismatched_event_is_an_error(tmp_path: Path, monkeypatch: Any, piece: bytes) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([piece, START, STOP]))):
        assert str(err) == "unexpected event type"


@pytest.mark.parametrize(("pieces", "message"), [
    ([b"event: message_start\ndata: {not json\n\n"], "malformed JSON in stream"),
    ([b"event: ping\ndata: [1]\n\n"], "unexpected stream shape"),
    ([BLOCK, text_delta("tap")], "unexpected stream shape"),  # a delta before message_start
    ([text_delta("tap")], "unexpected stream shape"),
    ([START, START], "unexpected stream shape"),
    ([START, anthropic_event({"type": "content_block_delta", "index": 0, "delta": "x"})],
     "unexpected stream shape"),
    ([START, anthropic_event({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta",
                                                                                    "text": 5}})],
     "unexpected stream shape"),
    ([START, anthropic_event({"type": "content_block_delta", "index": 0, "delta": {"text": "x"}})],
     "unexpected stream shape"),
    ([START, anthropic_event({"type": "message_delta", "delta": []})], "unexpected stream shape"),
])  # fmt: skip
def test_shape_errors(tmp_path: Path, monkeypatch: Any, pieces: list[bytes], message: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([*pieces, STOP]))):
        assert str(err) == message
        assert_clean(err, ANTHROPIC_KEY)


@pytest.mark.parametrize("kind", ["thinking_delta", "signature_delta", "input_json_delta", "citations_delta",
                                  "future_delta"])  # fmt: skip
def test_non_text_deltas_are_skipped(tmp_path: Path, monkeypatch: Any, kind: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    skipped = anthropic_event(
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": kind, "text": "FAKEDATA", "thinking": "x", "partial_json": "{"},
        }
    )
    pieces = [START, BLOCK, skipped, text_delta("tap"), stop_reason("end_turn"), STOP]
    got = asyncio.run(collect(env.provider(stream_server(Body(pieces))).stream(request())))
    assert [c.text for c in got] == ["tap"]


def test_text_in_content_block_start_is_ignored(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    start = anthropic_event(
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "early"}}
    )
    got = asyncio.run(collect(env.provider(stream_server(Body([START, start, stop_reason("end_turn"), STOP])))
                              .stream(request())))  # fmt: skip
    assert got == []


@pytest.mark.parametrize("reason", ["end_turn", "stop_sequence", None])
def test_ok_stop_reasons(tmp_path: Path, monkeypatch: Any, reason: str | None) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [START, BLOCK, text_delta("tap"), stop_reason(reason), STOP]
    got = asyncio.run(collect(env.run(env.provider(stream_server(Body(pieces))))))
    assert [(c.text, c.truncated) for c in got] == [("tap", False)] and env.spans()[-1]["outcome"] == "ok"


@pytest.mark.parametrize("reason", ["max_tokens", "model_context_window_exceeded"])
def test_truncating_stop_reasons(tmp_path: Path, monkeypatch: Any, reason: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    pieces = [START, BLOCK, text_delta("tap"), stop_reason(reason), STOP]
    got = asyncio.run(collect(env.run(env.provider(stream_server(Body(pieces))))))
    assert [(c.seq, c.text, c.truncated) for c in got] == [(0, "tap", False), (1, "", True)]


def test_max_tokens_fixture_truncates_only_at_message_stop(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    got = asyncio.run(
        collect(env.run(env.provider(stream_server(Body([anthropic_fixture("max_tokens.txt")])))))
    )
    assert [(c.text, c.truncated) for c in got] == [("tap the", False), ("", True)]
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(
        Body([anthropic_fixture("max_tokens_cut.txt")]))))))  # fmt: skip
    assert [(c.text, c.truncated) for c in got] == [("tap the", False)] and str(err) == "stream ended early"


def test_refusal_is_an_error(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    got, err = asyncio.run(
        failure(env.run(env.provider(stream_server(Body([anthropic_fixture("refusal.txt")])))))
    )
    assert [c.text for c in got] == ["tap the"] and str(err) == "provider stopped the response (refusal)"
    assert env.spans()[-1]["outcome"] == "error" and env.spans()[-1]["stop"] == "refusal"


@pytest.mark.parametrize("reason", ["tool_use", "pause_turn"])
def test_named_stop_reasons_are_errors_with_their_name(tmp_path: Path, monkeypatch: Any, reason: str) -> None:
    """chrome-task: the closed stop-reason name is in the error and on the error span (never other text)."""
    env = env_for(tmp_path, monkeypatch)
    piece = anthropic_event({"type": "message_delta", "delta": {"stop_reason": reason}})
    for err in errors(env, stream_server(Body([START, BLOCK, text_delta("tap"), piece, STOP]))):
        assert str(err) == f"unexpected stop reason ({reason})"
    span = env.spans()[-1]
    assert (span["span"], span["outcome"], span["stop"]) == ("inference", "error", reason)


@pytest.mark.parametrize("reason", ["future_reason", 5, ANTHROPIC_KEY])
def test_other_stop_reasons_are_errors(tmp_path: Path, monkeypatch: Any, reason: object) -> None:
    env = env_for(tmp_path, monkeypatch)
    piece = anthropic_event({"type": "message_delta", "delta": {"stop_reason": reason}})
    for err in errors(env, stream_server(Body([START, BLOCK, text_delta("tap"), piece, STOP]))):
        assert str(err) == "unexpected stop reason"
        assert_clean(err, ANTHROPIC_KEY, "future_reason")
    assert "stop" not in env.spans()[-1] and "future_reason" not in env.log_text()


def test_thinking_that_uses_the_whole_output_limit_is_a_cut_off(tmp_path: Path, monkeypatch: Any) -> None:
    """chrome-task: thinking counts toward max_tokens; all of it spent on thinking leaves no answer text."""
    env = env_for(tmp_path, monkeypatch)
    got = asyncio.run(collect(env.run(env.provider(stream_server(
        Body([anthropic_fixture("thinking_max_tokens.txt")]))))))  # fmt: skip
    assert [(c.text, c.truncated) for c in got] == [("", True)]
    span = env.spans()[-1]
    assert (span["span"], span["outcome"], span["stop"]) == ("inference", "ok", "cut_off")


def test_mid_stream_error_fixtures(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    for name, text in (("anthropic_error.txt", "Open"), ("error_mid_stream.txt", "tap the")):
        data = anthropic_fixture(name) if name.startswith("error") else (
            Path(__file__).parent / "sse" / name).read_bytes()  # fmt: skip
        got, err = asyncio.run(failure(env.run(env.provider(stream_server(Body([data]))))))
        assert [c.text for c in got] == [text]
        assert str(err) == "provider reported an error mid-stream (overloaded_error)"
        assert_clean(err, "Overloaded", "FAKEDATA")


@pytest.mark.parametrize("kind", ALLOWED)
def test_allowed_error_types_are_named(tmp_path: Path, monkeypatch: Any, kind: str) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([START, error_event(kind)]))):
        assert str(err) == f"provider reported an error mid-stream ({kind})"
        assert_clean(err, ANTHROPIC_KEY, "upstream text")


@pytest.mark.parametrize("kind", ["conflict_error_x", "", None, 5, ["api_error"], ANTHROPIC_KEY,
                                  "api_error " + ANTHROPIC_KEY, "API_ERROR"])  # fmt: skip
def test_other_error_types_are_omitted(tmp_path: Path, monkeypatch: Any, kind: object) -> None:
    env = env_for(tmp_path, monkeypatch)
    for pieces in ([START, error_event(kind)], [error_event(kind)]):
        for err in errors(env, stream_server(Body(pieces))):
            assert str(err) == "provider reported an error mid-stream"
            assert_clean(err, ANTHROPIC_KEY, "upstream text")


def test_error_event_without_error_object(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    for err in errors(env, stream_server(Body([anthropic_event({"type": "error"})]))):
        assert str(err) == "provider reported an error mid-stream"


@pytest.mark.parametrize(("status", "kind", "message"), [
    (529, "overloaded_error", "HTTP 529 (overloaded_error)"),
    (429, "rate_limit_error", "HTTP 429 (rate_limit_error)"),
    (401, "authentication_error", "HTTP 401 (authentication_error)"), (500, "weird_error", "HTTP 500"),
    (400, ANTHROPIC_KEY, "HTTP 400"), (400, 400, "HTTP 400"),
    (409, "conflict_error", "HTTP 409 (conflict_error)"),
])  # fmt: skip
def test_http_error_body_type_allowlist(tmp_path: Path, monkeypatch: Any, status: int, kind: object,
                                        message: str) -> None:  # fmt: skip
    env = env_for(tmp_path, monkeypatch)
    body = json.dumps({"type": "error", "error": {"type": kind, "message": f"bad key {ANTHROPIC_KEY}"},
                       "request_id": "req_fake0001"}).encode()  # fmt: skip
    for err in errors(env, stream_server(Body([body]), status=status, ctype="application/json")):
        assert str(err) == message
        assert_clean(err, ANTHROPIC_KEY, "bad key", "req_fake")


def test_nothing_after_message_stop_is_read(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    data = anthropic_fixture("trailing_garbage.txt")
    got = asyncio.run(collect(env.run(env.provider(stream_server(Body([data]))))))
    assert [c.text for c in got] == ["tap the"] and env.spans()[-1]["outcome"] == "ok"
    body = Body([data, b"more garbage \xff\n\n"], stall=True)
    got = asyncio.run(collect(env.provider(stream_server(body)).stream(request())))
    assert [c.text for c in got] == ["tap the"] and body.pulled == 1 and body.closed


def test_every_byte_split_of_the_thinking_fixture(tmp_path: Path, monkeypatch: Any) -> None:
    env = env_for(tmp_path, monkeypatch)
    data = anthropic_fixture("thinking.txt")
    for cut in range(0, len(data) + 1, 7):
        got = asyncio.run(
            collect(env.provider(stream_server(Body([data[:cut], data[cut:]]))).stream(request()))
        )
        assert [c.text for c in got] == ["click", " Save", " now"], cut


def test_sse_parser_end_events_stop_parsing() -> None:
    parser = SSEParser(frozenset({"message_stop"}))
    events = parser.feed(STOP + b"data: \xff\xfe\n\n" + PING)
    assert [e.event for e in events] == ["message_stop"] and parser.feed(b"\xff\n\n") == []
    with pytest.raises(TypeError):
        SSEParser({"message_stop"})  # type: ignore[arg-type]

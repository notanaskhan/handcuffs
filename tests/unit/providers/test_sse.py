"""F081: shared SSE parser, goldens, chunking and WHATWG cases (docs/sprints/F081.md, rev 2.1).

Limits, errors, parser state and the fuzz test are in test_sse_limits.py.
"""

import json
from pathlib import Path

import pytest

from hc.providers.sse import SSEEvent, SSEParser

FIXTURES = Path(__file__).parent / "sse"
GOLDENS = sorted(p.stem for p in FIXTURES.glob("*.txt"))
BOM = b"\xef\xbb\xbf"


def parse(*chunks: bytes) -> list[SSEEvent]:
    parser = SSEParser()
    events = [e for c in chunks for e in parser.feed(c)]
    return events + parser.close()


def rows(events: list[SSEEvent]) -> list[dict[str, object]]:
    return [{"event": e.event, "data": e.data, "is_done": e.is_done} for e in events]


def golden(name: str) -> tuple[bytes, list[dict[str, object]]]:
    raw = (FIXTURES / f"{name}.txt").read_bytes()
    return raw, json.loads((FIXTURES / f"{name}.expected.json").read_text(encoding="utf-8"))


def test_every_provider_golden_is_present() -> None:
    assert set(GOLDENS) >= {
        "openai_done", "openai_no_done", "anthropic", "anthropic_error", "gemini_crlf", "openrouter_error",
        "unicode",
    }  # fmt: skip
    for name in GOLDENS:
        assert (FIXTURES / f"{name}.expected.json").exists()
        assert (FIXTURES / f"{name}.txt").read_bytes().startswith(b": source: https://")


@pytest.mark.parametrize("name", GOLDENS)
def test_golden_parses_to_expected_events(name: str) -> None:
    raw, expected = golden(name)
    assert expected
    assert rows(parse(raw)) == expected


@pytest.mark.parametrize("name", GOLDENS)
def test_golden_every_split_point_gives_same_events(name: str) -> None:
    raw, expected = golden(name)
    for i in range(len(raw) + 1):
        assert rows(parse(raw[:i], raw[i:])) == expected, f"split at {i}"


@pytest.mark.parametrize("name", GOLDENS)
def test_golden_one_byte_at_a_time(name: str) -> None:
    raw, expected = golden(name)
    assert rows(parse(*(raw[i : i + 1] for i in range(len(raw))))) == expected


def test_goldens_use_their_documented_shapes() -> None:
    assert b"\r\n" in golden("gemini_crlf")[0]
    assert b"\n" not in golden("gemini_crlf")[0].replace(b"\r\n", b"")
    assert b": OPENROUTER PROCESSING" in golden("openrouter_error")[0]
    assert golden("openai_done")[1][-1]["is_done"] is True
    assert not any(r["is_done"] for r in golden("openai_no_done")[1])
    events = [r["event"] for r in golden("anthropic")[1]]
    assert events[0] == "message_start" and events[-1] == "message_stop" and "ping" in events
    assert events.count("content_block_delta") >= 2 and "message_delta" in events
    assert golden("anthropic_error")[1][-1]["event"] == "error"
    unicode_raw = golden("unicode")[0].decode("utf-8")
    assert "🎉" in unicode_raw and "你好" in unicode_raw


def test_doc_link_comments_are_skipped() -> None:
    assert parse(b": source: https://example.invalid/doc\n\ndata: x\n\n") == [SSEEvent(None, "x")]


def test_comments_and_keepalives_are_skipped() -> None:
    stream = b": PROCESSING\n:\n\n:\ndata: a\n: mid-event comment\ndata: b\n\n:\n"
    assert parse(stream) == [SSEEvent(None, "a\nb")]


def test_one_event_split_across_three_chunks_parses_once() -> None:
    parser = SSEParser()
    assert parser.feed(b"event: mes") == []
    assert parser.feed(b'sage_start\ndata: {"a"') == []
    assert parser.feed(b": 1}\n\n") == [SSEEvent("message_start", '{"a": 1}')]
    assert parser.close() == []


def test_crlf_split_across_chunks_is_one_line_end() -> None:
    assert parse(b"data: a\r", b"\n\r", b"\n") == [SSEEvent(None, "a")]
    assert parse(b"data: a\r", b"\ndata: b\r", b"\n\r\n") == [SSEEvent(None, "a\nb")]


def test_multi_line_data_joins_with_lf() -> None:
    assert parse(b"data: a\ndata: b\n\n") == [SSEEvent(None, "a\nb")]


def test_field_without_space_after_colon() -> None:
    assert parse(b"event:x\ndata:hello\n\n") == [SSEEvent("x", "hello")]


def test_only_one_leading_space_is_stripped() -> None:
    assert parse(b"data:  a\n\n") == [SSEEvent(None, " a")]


def test_empty_data_dispatches_empty_string() -> None:
    assert parse(b"data:\n\n") == [SSEEvent(None, "")]
    assert parse(b"data: \n\n") == [SSEEvent(None, "")]


def test_bare_data_line_appends_an_empty_line() -> None:
    assert parse(b"data\n\n") == [SSEEvent(None, "")]
    assert parse(b"data: a\ndata\ndata: b\n\n") == [SSEEvent(None, "a\n\nb")]


def test_event_with_no_data_is_not_dispatched_and_type_resets() -> None:
    assert parse(b"event: lonely\n\ndata: x\n\n") == [SSEEvent(None, "x")]


def test_event_type_resets_after_each_dispatch() -> None:
    stream = b"event: one\ndata: 1\n\ndata: 2\n\nevent: three\ndata: 3\n\n"
    assert parse(stream) == [SSEEvent("one", "1"), SSEEvent(None, "2"), SSEEvent("three", "3")]


def test_field_names_are_case_sensitive() -> None:
    assert parse(b"Data: x\nEVENT: y\n\ndata: z\n\n") == [SSEEvent(None, "z")]


def test_retry_id_and_unknown_fields_are_ignored() -> None:
    stream = b"retry: 1000\nid: 7\nfoo: bar\nevent: e\ndata: x\nretry\nbogus\n\n"
    assert parse(stream) == [SSEEvent("e", "x")]
    assert parse(b"retry: 5\nid: 1\n\n") == []


def test_cr_cr_and_lf_cr_are_two_line_ends() -> None:
    expected = [SSEEvent(None, "a"), SSEEvent(None, "b"), SSEEvent(None, "c")]
    assert parse(b"data: a\r\rdata: b\n\rdata: c\n\n") == expected


def test_cr_only_stream() -> None:
    assert parse(b"event: e\rdata: a\rdata: b\r\r") == [SSEEvent("e", "a\nb")]


def test_lone_cr_at_end_of_stream_is_resolved_by_close() -> None:
    parser = SSEParser()
    events = parser.feed(b"data: a\n\r")
    assert events + parser.close() == [SSEEvent(None, "a")]
    assert not parser.ended_mid_event


def test_value_can_hold_colons() -> None:
    assert parse(b"data: a: b:c\n\n") == [SSEEvent(None, "a: b:c")]


def test_empty_event_field_means_no_type() -> None:
    assert parse(b"event:\ndata: x\n\n") == [SSEEvent(None, "x")]


def test_leading_bom_is_stripped() -> None:
    assert parse(BOM + b"data: x\n\n") == [SSEEvent(None, "x")]


@pytest.mark.parametrize("cut", [1, 2, 3])
def test_bom_split_across_chunks_is_stripped(cut: int) -> None:
    stream = BOM + b"event: e\ndata: x\n\n"
    assert parse(stream[:cut], stream[cut:]) == [SSEEvent("e", "x")]
    assert parse(*(stream[i : i + 1] for i in range(len(stream)))) == [SSEEvent("e", "x")]


def test_bom_later_in_stream_is_data() -> None:
    assert parse(BOM + b"data: x\n\ndata: " + BOM + b"y\n\n") == [
        SSEEvent(None, "x"),
        SSEEvent(None, "\ufeffy"),
    ]
    assert parse(b"\n" + BOM + b"data: x\n\n") == []  # not first: "\ufeffdata" is an unknown field


def test_only_the_first_bom_is_stripped() -> None:
    assert parse(BOM + BOM + b"data: x\n\n") == []  # the second BOM makes the field name unknown


def test_close_with_unterminated_event_dispatches_nothing() -> None:
    parser = SSEParser()
    assert parser.feed(b"data: partial\n") == []
    assert parser.close() == []
    assert parser.ended_mid_event


def test_close_with_unterminated_line_dispatches_nothing() -> None:
    parser = SSEParser()
    assert parser.feed(b"data: a\n\ndata: cut") == [SSEEvent(None, "a")]
    assert parser.close() == []
    assert parser.ended_mid_event


def test_ended_mid_event_false_after_clean_blank_line_end() -> None:
    parser = SSEParser()
    raw, _ = golden("openai_no_done")
    parser.feed(raw)
    assert parser.close() == []
    assert not parser.ended_mid_event


def test_ended_mid_event_false_after_done() -> None:
    parser = SSEParser()
    assert parser.feed(b"data: [DONE]\n\ndata: more") == [SSEEvent(None, "[DONE]")]
    assert parser.close() == []
    assert not parser.ended_mid_event


def test_ended_mid_event_true_with_only_an_event_field() -> None:
    parser = SSEParser()
    parser.feed(b"event: message_stop\n")
    parser.close()
    assert parser.ended_mid_event


def test_done_is_exact() -> None:
    assert SSEEvent(None, "[DONE]").is_done
    assert SSEEvent("x", "[DONE]").is_done
    for data in ("[DONE] ", " [DONE]", "[done]", "[DONE]\n", ""):
        assert not SSEEvent(None, data).is_done
    assert [e.is_done for e in parse(b"data: [DONE] \n\ndata:  [DONE]\n\n")] == [False, False]


def test_nothing_is_parsed_after_done() -> None:
    parser = SSEParser()
    events = parser.feed(b"data: a\n\ndata: [DONE]\n\ndata: b\n\n\xff\xfe garbage")
    assert events == [SSEEvent(None, "a"), SSEEvent(None, "[DONE]")]
    assert parser.feed(b"data: c\n\n\xc3") == []
    assert parser.feed(b"x" * (5 << 20)) == []
    assert parser.close() == []


def test_done_split_across_chunks() -> None:
    raw, expected = golden("openai_done")
    parser = SSEParser()
    events = parser.feed(raw[:-3]) + parser.feed(raw[-3:] + b"data: late\n\n")
    assert rows(events) == expected

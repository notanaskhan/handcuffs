"""F011: each (turn, line_no) is dispatched at most once (docs/sprints/F011.md)."""

import random
from typing import Any

import pytest

from hc.core.ids import TurnId
from hc.lang.dedupe import DispatchLedger, LineConflict, NumberedLine, StreamFinished, TurnAborted, TurnStream

T1, T2 = TurnId("trn_1"), TurnId("trn_2")
SCRIPT = "".join(f'say "line {i}"\n' for i in range(1, 31))
EXPECTED = [f'say "line {i}"' for i in range(1, 31)]


def chunks_of(text: str, n: int, seed: int = 0) -> list[str]:
    rng = random.Random(seed)
    cuts = sorted(rng.sample(range(1, len(text)), n - 1))
    return [text[a:b] for a, b in zip([0, *cuts], [*cuts, len(text)], strict=True)]


def run(stream: TurnStream, items: list[tuple[int, str]], last_seq: int | None = None) -> list[NumberedLine]:
    out: list[NumberedLine] = []
    for seq, chunk in items:
        out += stream.feed(seq, chunk)
    return out + stream.finish(last_seq)


def texts(lines: list[NumberedLine]) -> list[str]:
    return [line.text for line in lines]


def test_full_stream_resent_twice_dispatches_each_line_once() -> None:
    chunks = list(enumerate(chunks_of(SCRIPT, 40)))
    lines = run(TurnStream(T1, DispatchLedger()), chunks + chunks + chunks)
    assert texts(lines) == EXPECTED
    assert [line.line_no for line in lines] == list(range(1, 31))


@pytest.mark.parametrize("seed", range(200))
def test_shuffled_chunks_emit_in_order_exactly_once(seed: int) -> None:
    chunks = list(enumerate(chunks_of(SCRIPT, 40, seed)))
    shuffled = chunks[:]
    random.Random(seed).shuffle(shuffled)
    lines = run(TurnStream(T1, DispatchLedger()), shuffled)
    assert texts(lines) == EXPECTED
    assert [line.line_no for line in lines] == list(range(1, 31))


def test_same_text_on_two_lines_is_dispatched_twice() -> None:
    lines = run(TurnStream(T1, DispatchLedger()), [(0, "tap e1\ntap e1\n")])
    assert [(line.line_no, line.text) for line in lines] == [(1, "tap e1"), (2, "tap e1")]


def test_new_turn_restarts_numbering_and_is_not_suppressed() -> None:
    ledger = DispatchLedger()
    run(TurnStream(T1, ledger), [(0, "tap e1\n")])
    lines = run(TurnStream(T2, ledger), [(0, "tap e1\n")])
    assert [(line.turn, line.line_no) for line in lines] == [(T2, 1)]


def test_second_stream_for_the_same_turn_emits_nothing() -> None:
    ledger = DispatchLedger()
    chunks = list(enumerate(chunks_of(SCRIPT, 10)))
    assert len(run(TurnStream(T1, ledger), chunks)) == 30
    assert run(TurnStream(T1, ledger), chunks) == []


def test_conflicting_resend_aborts_and_nothing_more_is_emitted() -> None:
    stream = TurnStream(T1, DispatchLedger())
    assert texts(stream.feed(0, "tap e1\n")) == ["tap e1"]
    with pytest.raises(TurnAborted):
        stream.feed(0, "tap e9\n")
    with pytest.raises(TurnAborted):
        stream.feed(1, "tap e2\n")
    with pytest.raises(TurnAborted):
        stream.finish()


def test_gap_at_finish_aborts_and_lines_after_the_gap_never_appear() -> None:
    stream = TurnStream(T1, DispatchLedger())
    assert texts(stream.feed(0, "tap e1\n")) == ["tap e1"]
    assert stream.feed(2, "tap e3\n") == []
    with pytest.raises(TurnAborted, match="missing chunk 1"):
        stream.finish()


def test_missing_tail_chunk_is_detected_with_last_seq() -> None:
    stream = TurnStream(T1, DispatchLedger())
    stream.feed(0, "tap e1\n")
    with pytest.raises(TurnAborted):
        stream.finish(last_seq=1)


def test_over_long_line_aborts() -> None:
    stream = TurnStream(T1, DispatchLedger())
    with pytest.raises(TurnAborted):
        stream.feed(0, "x" * (64 * 1024 + 1))


@pytest.mark.parametrize(("chunks", "chars"), [(3, 10**6), (10**3, 10)])
def test_pending_caps_abort(chunks: int, chars: int) -> None:
    stream = TurnStream(T1, DispatchLedger(), max_pending_chunks=chunks, max_pending_chars=chars)
    with pytest.raises(TurnAborted):
        for seq in range(1, 10):
            stream.feed(seq, "x" * 5)


BAD_INPUTS = [(-1, "x", ValueError), (True, "x", TypeError), (0, b"x", TypeError), ("0", "x", TypeError)]


@pytest.mark.parametrize(("seq", "chunk", "error"), BAD_INPUTS)
def test_bad_inputs(seq: Any, chunk: Any, error: type[Exception]) -> None:
    with pytest.raises(error):
        TurnStream(T1, DispatchLedger()).feed(seq, chunk)


def test_ledger_window_closes_old_turns() -> None:
    ledger = DispatchLedger(max_turns=256)
    turns = [TurnId(f"trn_{i}") for i in range(300)]
    for turn in turns:
        assert ledger.accept(turn, 1, "x")
    assert not any(ledger.accept(turn, 2, "x") for turn in turns[:44])
    assert all(ledger.accept(turn, 2, "x") for turn in turns[44:])


class _NoLedger(DispatchLedger):
    def accept(self, turn: TurnId, line_no: int, text: str) -> bool:
        return True


def test_negative_control_without_the_ledger_a_second_stream_re_emits() -> None:
    ledger = _NoLedger()
    chunks = [(0, "tap e1\n")]
    run(TurnStream(T1, ledger), chunks)
    assert len(run(TurnStream(T1, ledger), chunks)) == 1  # so the ledger test above can fail


# --- rev 2 ---------------------------------------------------------------------------------------------


def test_a_new_stream_for_an_aborted_turn_emits_nothing() -> None:
    ledger = DispatchLedger()
    stream = TurnStream(T1, ledger)
    stream.feed(0, "tap e1\n")
    stream.feed(2, "tap e3\n")
    with pytest.raises(TurnAborted):
        stream.finish()
    assert run(TurnStream(T1, ledger), [(0, "tap e1\n"), (1, "tap e2\n"), (2, "tap e3\n")]) == []


def test_same_line_number_with_different_text_across_streams_aborts_and_closes() -> None:
    ledger = DispatchLedger()
    run(TurnStream(T1, ledger), [(0, "tap e1\n")])
    with pytest.raises(LineConflict):
        TurnStream(T1, ledger).feed(0, "tap e9\ntap e2\n")
    assert ledger.accept(T1, 5, "tap e5") is False  # closed for good


def test_closed_turns_stay_closed_after_many_later_turns() -> None:
    ledger = DispatchLedger(max_turns=4)
    ledger.accept(T1, 1, "x")
    for i in range(1200):
        ledger.accept(TurnId(f"trn_later{i}"), 1, "x")
    assert ledger.accept(T1, 2, "y") is False


def test_partial_line_before_a_gap_is_not_flushed() -> None:
    stream = TurnStream(T1, DispatchLedger())
    assert texts(stream.feed(0, 'tap e1\nsay "hal')) == ["tap e1"]
    stream.feed(2, 'f done"\n')
    with pytest.raises(TurnAborted):
        stream.finish()


def test_feed_or_finish_after_finish_is_stream_finished() -> None:
    stream = TurnStream(T1, DispatchLedger())
    run(stream, [(0, "tap e1\n")])
    with pytest.raises(StreamFinished):
        stream.feed(1, "tap e2\n")
    with pytest.raises(StreamFinished):
        stream.finish()


def test_chunk_beyond_last_seq_aborts_at_finish() -> None:
    stream = TurnStream(T1, DispatchLedger())
    stream.feed(0, "tap e1\n")
    stream.feed(1, "tap e2\n")
    with pytest.raises(TurnAborted):
        stream.finish(last_seq=0)


def test_conflicting_resend_of_a_still_buffered_chunk_aborts() -> None:
    stream = TurnStream(T1, DispatchLedger())
    stream.feed(3, "tap e4\n")
    with pytest.raises(TurnAborted, match="conflicting resend of chunk 3"):
        stream.feed(3, "tap e9\n")


@pytest.mark.parametrize("seed", range(50))
def test_mixed_shuffle_duplicates_and_full_resend(seed: int) -> None:
    rng = random.Random(seed)
    chunks = list(enumerate(chunks_of(SCRIPT, 40, seed)))
    items = chunks + rng.sample(chunks, 15) + chunks
    rng.shuffle(items)
    lines = run(TurnStream(T1, DispatchLedger()), items)
    assert texts(lines) == EXPECTED and [line.line_no for line in lines] == list(range(1, 31))


@pytest.mark.parametrize(("last_seq", "error"), [(True, TypeError), (-3, ValueError), ("2", TypeError)])
def test_finish_validates_last_seq(last_seq: Any, error: type[Exception]) -> None:
    stream = TurnStream(T1, DispatchLedger())
    stream.feed(0, "tap e1\n")
    with pytest.raises(error):
        stream.finish(last_seq)


@pytest.mark.parametrize("bad", [0, -1, True])
def test_ledger_window_must_be_positive(bad: Any) -> None:
    with pytest.raises(ValueError):
        DispatchLedger(max_turns=bad)

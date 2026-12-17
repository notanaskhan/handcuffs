"""F009: streaming line splitter (docs/sprints/F009.md)."""

import random
import time

import pytest

from hc.lang.lines import LineSplitter, LineTooLongError

SCRIPT = "\n".join(
    [
        "tap e1",
        'put e7 "milk\\neggs" at end',
        'put e7 "say \\"hi\\"" at end',
        "",
        "keys cmd+shift+n",
        'say "back\\\\slash"',
        "scroll e3 down 3",
    ]
    * 4
    + ['done "ok"']
    + ["look"]
)  # 30 lines; the last one has no newline


def reference(text: str) -> list[str]:
    """Explicit expected output: only \n and \r\n end lines (not str.splitlines)."""
    lines = text.replace("\r\n", "\n").split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def feed_all(chunks: list[str], splitter: LineSplitter | None = None) -> list[str]:
    s = splitter or LineSplitter()
    out: list[str] = []
    for chunk in chunks:
        out.extend(s.feed(chunk))
    return out + s.flush()


def test_lines_split_across_chunks_mid_string() -> None:
    s = LineSplitter()
    assert s.feed('tap e1\nput e2 "a') == ["tap e1"]
    assert s.feed('b"\n') == ['put e2 "ab"']
    assert s.flush() == []


def test_one_char_chunks_equal_whole_feed() -> None:
    script = "\n".join(f"tap e{i}" for i in range(20)) + "\n"
    assert feed_all(list(script)) == feed_all([script]) == [f"tap e{i}" for i in range(20)]


def test_trailing_line_only_on_flush() -> None:
    s = LineSplitter()
    assert s.feed("tap e1\ndone") == ["tap e1"]
    assert s.feed("") == []
    assert s.flush() == ["done"]


def test_crlf_equals_lf_even_split_between_chunks() -> None:
    lf = feed_all(['tap e1\nsay "x"\n'])
    assert feed_all(['tap e1\r\nsay "x"\r\n']) == lf
    assert feed_all(["tap e1\r", '\nsay "x"\r', "\n"]) == lf


def test_pending_cr_alone_is_dropped_on_flush_and_lone_cr_inside_is_content() -> None:
    assert feed_all(["done\r"]) == ["done"]
    assert feed_all(["a\rb\n"]) == ["a\rb"]


def test_escape_split_between_backslash_and_n_does_not_split() -> None:
    assert feed_all(['put e1 "a\\', 'nb"\n']) == ['put e1 "a\\nb"']


def test_blank_lines_are_kept() -> None:
    assert feed_all(["a\n\nb\n"]) == ["a", "", "b"]


@pytest.mark.parametrize("seed", range(200))
def test_random_splits_match_splitlines(seed: int) -> None:
    rng = random.Random(seed)
    text = SCRIPT.replace("\n", "\r\n") if seed % 2 else SCRIPT
    cuts = sorted(rng.sample(range(1, len(text)), rng.randint(1, 40)))
    chunks = [text[a:b] for a, b in zip([0, *cuts], [*cuts, len(text)], strict=True)]
    assert feed_all(chunks) == reference(text)
    assert feed_all(chunks) == feed_all(chunks)  # deterministic


@pytest.mark.parametrize("char", ["\r", "\x0b", "\x0c", "\x1c", "\x85", "\u2028", "\u2029"])
def test_other_line_break_characters_stay_inside_the_line(char: str) -> None:
    assert feed_all([f"say a{char}b\n"]) == [f"say a{char}b"]


def test_held_cr_resolutions() -> None:
    assert feed_all(["a\r", "b\n"]) == ["a\rb"]
    assert feed_all(["a\r", "", "\n"]) == ["a"]
    assert feed_all(["a\r"]) == ["a"]
    assert LineSplitter().feed("") == []


def test_line_cap_at_exact_limit_is_emitted() -> None:
    assert LineSplitter(max_line=10).feed("x" * 10 + "\n") == ["x" * 10]
    assert LineSplitter(max_line=10).feed("x" * 10 + "\r\n") == ["x" * 10]


def test_over_cap_complete_line_in_one_chunk_raises() -> None:
    with pytest.raises(LineTooLongError):
        LineSplitter(max_line=10).feed("x" * 11 + "\n")


def test_over_cap_line_fed_char_by_char_raises_and_poisons_until_flush() -> None:
    s = LineSplitter(max_line=10)
    for c in "x" * 10:
        assert s.feed(c) == []
    with pytest.raises(LineTooLongError):
        s.feed("x")
    with pytest.raises(LineTooLongError):
        s.feed("\ntap e1\n")  # nothing truncated or later is ever emitted
    assert s.flush() == []
    assert s.feed("tap e1\n") == ["tap e1"]


def test_non_str_chunk_is_a_type_error() -> None:
    with pytest.raises(TypeError):
        LineSplitter().feed(b"tap e1\n")  # type: ignore[arg-type]


def _timed_feed(text: str) -> float:
    s = LineSplitter()
    start = time.perf_counter()
    for c in text:
        s.feed(c)
    s.flush()
    return time.perf_counter() - start


def test_flush_resets_for_reuse() -> None:
    s = LineSplitter()
    s.feed("a")
    assert s.flush() == ["a"]
    assert s.flush() == []
    assert s.feed("b\n") == ["b"]


@pytest.mark.timing
def test_near_cap_line_one_char_at_a_time_is_linear() -> None:
    # 4x the input: linear ~4x the time, quadratic ~16x; 8 separates them even under parallel-build load.
    # Interleave short and long runs so a load spike hits both sizes alike; take the best of each.
    shorts, longs = [], []
    for _ in range(9):
        shorts.append(_timed_feed("x" * 15_000))
        longs.append(_timed_feed("x" * 60_000))
    short, long = min(shorts), min(longs)
    assert long < 10.0  # loose backstop only; latency targets belong to make bench
    assert long / max(short, 1e-6) < 8


@pytest.mark.timing
def test_one_megabyte_of_lines_one_char_at_a_time_is_fast() -> None:
    data = ("tap e1\n" * 150_000)[:1_000_000]
    assert "\n" in data
    # Linear scaling is the real check (4x input well under 8x time); the absolute bound is a
    # load-tolerant backstop because parallel builds push load averages past 100.
    short = min(_timed_feed(data[:250_000]) for _ in range(3))
    full = min(_timed_feed(data) for _ in range(3))
    assert full / max(short, 1e-6) < 8
    assert full < 20.0


def test_max_line_must_be_positive() -> None:
    with pytest.raises(ValueError):
        LineSplitter(max_line=0)

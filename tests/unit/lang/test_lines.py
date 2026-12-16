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
    assert feed_all(chunks) == SCRIPT.split("\n")


def test_line_cap() -> None:
    s = LineSplitter(max_line=10)
    assert s.feed("x" * 10) == []
    with pytest.raises(LineTooLongError):
        s.feed("x")
    assert LineSplitter(max_line=10).feed("x" * 10 + "\n") == ["x" * 10]


def test_flush_resets_for_reuse() -> None:
    s = LineSplitter()
    s.feed("a")
    assert s.flush() == ["a"]
    assert s.flush() == []
    assert s.feed("b\n") == ["b"]


def test_one_megabyte_in_one_byte_chunks_is_fast() -> None:
    s = LineSplitter(max_line=2_000_000)
    data = ("tap e1\n" * 150_000)[:1_000_000]
    start = time.perf_counter()
    count = sum(len(s.feed(c)) for c in data)
    assert time.perf_counter() - start < 1.0
    assert count == data.count("\n")

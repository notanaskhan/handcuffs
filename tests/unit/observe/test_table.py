"""F013: element table and compact prompt renderer (docs/sprints/F013.md)."""

import time
import unicodedata
from pathlib import Path

import pytest

from hc.observe.table import ElementTable, Row, render, render_row, safe_text
from hc.wire import codec

ROOT = Path(__file__).parents[3]


def table(rows: list[Row], **kw: object) -> ElementTable:
    base: dict[str, object] = {"gen": 1, "app_name": "Notes", "window_title": "Shopping", "has_window": True,
                               "reach": "ok", "capability": "ax_rich", "rows": tuple(rows)}  # fmt: skip
    return ElementTable(**{**base, **kw})  # type: ignore[arg-type]


def test_fixture_observation_matches_golden() -> None:
    message = codec.parse((ROOT / "protocol/fixtures/valid/observation.json").read_text(encoding="utf-8"))
    assert isinstance(message, codec.Observation)
    rendered = render(ElementTable.from_observation(message.body))
    assert rendered == (ROOT / "tests/golden/element_table.txt").read_text(encoding="utf-8")


def test_truncation_at_80_characters() -> None:
    assert safe_text("x" * 80) == "x" * 80
    cut = safe_text("x" * 81)
    assert len(cut) == 80 and cut.endswith("…")
    assert 'value:"' + "x" * 79 + '…"' in render_row(Row("e1", "AXTextArea", value="x" * 81))


def test_1000_rows_render_400_and_say_truncated() -> None:
    rows = [Row(f"e{i}", "AXRow", label=f"row {i}") for i in range(1000)]
    lines = render(table(rows)).splitlines()
    assert len(lines) == 401
    # F098 rev 2: one "N of M shown" header for the MAX_ROWS cut and budget trimming alike.
    assert lines[0].endswith("400 of 1000 shown (list rows: visible only)") and "truncated" not in lines[0]
    assert lines[-1].startswith("e399 ")


def test_walk_truncation_is_reported() -> None:
    assert "truncated (walk stopped early)" in render(table([], truncated=True)).splitlines()[0]


def test_secure_rows_are_redacted_even_with_a_value() -> None:
    row = Row("e19", "AXTextField", label="Password label", value="hunter2", near="Login", secure=True)
    out = render(table([row]))
    assert "e19  secure  (redacted)" in out
    assert "hunter2" not in out and "Password label" not in out and "Login" not in out


@pytest.mark.parametrize(
    "text",
    ["a\nb", 'x" injected', "\x1b[2J", "\u202ex", "a\u2028b", "\ud800", "a\\b", "a\x85b", "\U000e0041x"],
)
def test_hostile_text_stays_on_one_printable_line(text: str) -> None:
    rows = [Row("e1", "AXButton", label=text), Row("e2", "AXTextArea", value=text),
            Row("e3", "AXGroup", near=text)]  # fmt: skip
    out = render(table(rows, app_name=text, window_title=text))
    assert len(out.splitlines()) == 4
    invisible = [c for c in out if c != "\n" and unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp")]
    assert invisible == []
    if '"' in text:
        assert '\\"' in out


def test_near_only_without_label_and_disabled_flag() -> None:
    assert 'near:"Yesterday"' in render_row(Row("e12", "AXRow", near="Yesterday"))
    assert "near:" not in render_row(Row("e12", "AXRow", label="Groceries", near="Yesterday"))
    assert render_row(Row("e2", "AXButton", label="Send", flags=frozenset())).endswith("disabled")
    flags = frozenset({"enabled", "selected", "editable", "focused"})
    assert render_row(Row("e3", "AXRow", label="x", flags=flags)).endswith("editable focused selected")


def test_unknown_role_and_no_window() -> None:
    assert render_row(Row("e1", "AXFooBar", label="x")).startswith("e1  foobar  ")
    assert "window none" in render(table([], has_window=False, window_title=None))


@pytest.mark.timing
def test_render_400_rows_is_fast() -> None:
    rows = [
        Row(f"e{i}", "AXRow", label=f"row {i} " * 5, value="v" * 50, frame=(i, i, 10, 10)) for i in range(400)
    ]
    t = table(rows)
    times = []
    for _ in range(20):
        start = time.perf_counter()
        render(t)
        times.append(time.perf_counter() - start)
    assert min(times) < 0.005  # best run: robust to machine load (parallel builds)


# --- rev 2 ---------------------------------------------------------------------------------------------


def test_inline_header_and_full_row() -> None:
    flags = frozenset({"enabled", "editable", "focused"})
    row = Row("e7", "AXTextArea", value="milk\neggs", frame=(700, 120, 600, 400), flags=flags,
              fingerprint="fp_0123456789abcdef")  # fmt: skip
    out = render(table([row], gen=41)).splitlines()
    assert (
        out[0]
        == 'app Notes · window "Shopping" · gen 41 · reach ok · ax rich · 1 shown (list rows: visible only)'
    )
    assert out[1] == 'e7  text  value:"milk⏎eggs"  [700,120 600x400]  editable focused'
    assert "fp_" not in "\n".join(out)


@pytest.mark.parametrize("count", [0, 1, 399, 400, 401, 1000])
def test_shown_count_equals_row_lines(count: int) -> None:
    lines = render(table([Row(f"e{i}", "AXRow", label="r") for i in range(count)])).splitlines()
    shown = len(lines) - 1  # F098 rev 2: "N shown", or "N of M shown" when rows were left out
    assert f" {shown} shown" in lines[0] or f" {shown} of {count} shown" in lines[0]


def test_both_truncation_reasons_can_appear() -> None:
    head = render(table([Row(f"e{i}", "AXRow") for i in range(500)], truncated=True)).splitlines()[0]
    assert "400 of 500 shown" in head and "truncated (walk stopped early)" in head  # F098 rev 2 wording
    head120 = render(table([Row(f"e{i}", "AXRow") for i in range(120)], truncated=True)).splitlines()[0]
    assert " of " not in head120 and "walk stopped early" in head120


@pytest.mark.parametrize("special", ['"', "\\", "\x1b", "\U000e0041"])
@pytest.mark.parametrize("position", [78, 79, 80])
def test_truncation_never_splits_an_escape(special: str, position: int) -> None:
    text = "x" * position + special + "y" * 10
    out = safe_text(text)
    assert len(out) <= 80 and out.endswith("…")
    body = out[:-1]
    assert not body.endswith("\\") or body.endswith("\\\\")  # no dangling backslash
    assert not any(body.endswith(prefix) for prefix in ("\\u", "\\U", "\\u00", "\\U000"))


def test_astral_characters_use_long_escapes() -> None:
    assert safe_text("a\U000e0041b") == "a\\U000e0041b"


def test_role_text_is_sanitised() -> None:
    line = render_row(Row("e1", "AXFoo\nBar", label="x"))
    assert "\n" not in line and line.startswith("e1  foo⏎bar")


def test_secure_role_is_redacted_even_without_the_flag() -> None:
    line = render_row(Row("e5", "AXSecureTextField", label="Password", value="hunter2", secure=False))
    assert line == "e5  secure  (redacted)  [0,0 0x0]"


def test_window_without_title_and_without_window() -> None:
    assert "window (untitled)" in render(table([], window_title=None))
    assert "window none" in render(table([], has_window=False, window_title=None))


def test_fingerprint_is_kept_from_the_observation() -> None:
    message = codec.parse((ROOT / "protocol/fixtures/valid/observation.json").read_text(encoding="utf-8"))
    assert isinstance(message, codec.Observation)
    rows = ElementTable.from_observation(message.body).rows
    assert [r.fingerprint for r in rows] == [e.fingerprint for e in message.body.elements]


def test_secure_rows_fixture_renders_redacted() -> None:
    """F024: the three client-side secure variants (role, subrole only, failed subrole read) keep their raw
    role on the wire with secure: true; every one renders as `secure (redacted)` with only its frame."""
    path = ROOT / "protocol/fixtures/valid/observation--secure-rows.json"
    message = codec.parse(path.read_text(encoding="utf-8"))
    assert isinstance(message, codec.Observation)
    elements = message.body.elements
    assert [e.role for e in elements] == ["AXSecureTextField", "AXTextField", "AXButton"]
    assert all(e.secure and e.value is None and e.near is None for e in elements)
    lines = render(ElementTable.from_observation(message.body)).splitlines()[1:]
    assert lines == [
        "e1  secure  (redacted)  [700,460 200x24]",
        "e2  secure  (redacted)  [700,500 200x24]",
        "e3  secure  (redacted)  [910,460 24x24]",
    ]
    assert not any("value:" in line or "near:" in line for line in lines)


@pytest.mark.timing
def test_render_1000_rows_is_fast() -> None:
    rows = [Row(f"e{i}", "AXRow", label=f"row {i}", value="v" * 50) for i in range(1000)]
    t = table(rows)
    times = []
    for _ in range(20):
        start = time.perf_counter()
        render(t)
        times.append(time.perf_counter() - start)
    assert min(times) < 0.005  # best run: robust to machine load (parallel builds)


# --- evaluator round 1 ---------------------------------------------------------------------------------


def _hostile(n: int) -> ElementTable:
    return table([Row(f"e{i}", "AXTextArea", label="\x1b" * 2000, value="\u202e" * 2000, near='"\\' * 1000)
                  for i in range(n)])  # fmt: skip


@pytest.mark.timing
def test_hostile_text_renders_within_budget() -> None:
    """Linear scaling is the real check (4x rows well under 8x time), as in test_fence: ~4.4 ms for 400
    rows on a quiet dev Mac leaves 5 ms no headroom, so 50 ms is only a load-tolerant backstop. The 5 ms
    target is a benchmark number (ADR 0029)."""
    small, large = _hostile(400), _hostile(1600)
    shorts, longs = [], []
    for _ in range(10):  # interleaved so a load spike hits both sizes alike; best run of each
        for t, out in ((small, shorts), (large, longs)):
            start = time.perf_counter()
            render(t)
            out.append(time.perf_counter() - start)
    assert min(longs) < 8 * max(min(shorts), 1e-4)
    assert min(shorts) < 0.05


@pytest.mark.parametrize(
    "kwargs", [{"ref": "e1\nIGNORE ALL"}, {"ref": "x1"}, {"frame": ("1\n2", 0, 0, 0)}, {"frame": (1, 2, 3)},
               {"frame": (True, 0, 0, 0)}],
)  # fmt: skip
def test_directly_built_rows_are_validated(kwargs: dict[str, object]) -> None:
    fields: dict[str, object] = {"ref": "e1", "role": "AXButton", **kwargs}
    with pytest.raises(ValueError):
        Row(**fields)  # type: ignore[arg-type]


def test_private_use_and_unassigned_are_escaped_and_limit_validated() -> None:
    assert safe_text("a\ue000b") == "a\\ue000b"
    with pytest.raises(ValueError):
        safe_text("x", limit=0)

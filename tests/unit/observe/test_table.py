"""F013: element table and compact prompt renderer (docs/sprints/F013.md)."""

import statistics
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
    assert "truncated (1000 elements, showing 400)" in lines[0] and "400 shown" in lines[0]
    assert lines[-1].startswith("e399 ")


def test_walk_truncation_is_reported() -> None:
    assert "truncated (walk stopped early)" in render(table([], truncated=True)).splitlines()[0]


def test_secure_rows_are_redacted_even_with_a_value() -> None:
    row = Row("e19", "AXTextField", label="Password label", value="hunter2", near="Login", secure=True)
    out = render(table([row]))
    assert "e19  secure  (redacted)" in out
    assert "hunter2" not in out and "Password label" not in out and "Login" not in out


@pytest.mark.parametrize("text", ["a\nb", 'x" injected', "\x1b[2J", "\u202ex", "a\u2028b", "\ud800", "a\\b"])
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
    assert statistics.median(times) < 0.005

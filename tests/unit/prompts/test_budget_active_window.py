"""web-act: the prompt budget keeps the active window's content (its page or document) before other windows.

Built on a real, read-only walk of a three-window Chrome (tests/fixtures/walks, shape only), with the front
window's page replaced by a long results page shaped like a video site's (search box and button at the top,
a side guide, filter chips, then results with links, headings and text). Nothing here is site-specific:
tiers come from roles, flags, `in_web` and the window order only.
"""

import dataclasses
import json
from pathlib import Path

from hc.observe.table import MAX_ROWS, ElementTable, Row, render
from hc.prompts.budget import OFFSCREEN, OTHER_WINDOW, active_rows, fit_table, tier
from hc.prompts.planner import build_planner_prompt

FIXTURE = Path(__file__).parents[2] / "fixtures/walks/chrome-three-windows-shape.json"
TAG = "a1b2c3d4e5f6a7b8"


def _rows_from_fixture() -> list[tuple[int, Row]]:
    data = json.loads(FIXTURE.read_text())
    out: list[tuple[int, Row]] = []
    for i, r in enumerate(data["rows"], start=1):
        x, y, w, h = r["frame"]
        value = "v" * r["value_len"] if r["value_len"] and r["role"] != "AXWindow" else None
        row = Row(f"e{i}", r["role"], label=r["label"], value=value, frame=(x, y, w, h),
                  flags=frozenset(r["flags"]), subrole=r["subrole"], in_web=r["in_web"])  # fmt: skip
        out.append((r["window"], row))
    return out


def _results_page(start: int) -> list[Row]:
    """A long results page in the front window: masthead, guide, chips, then results (all on screen first)."""
    rows: list[Row] = []

    def add(role: str, label: str | None = None, value: str | None = None, y: int = 200, *flags: str) -> Row:
        row = Row(f"e{start + len(rows)}", role, label=label, value=value, frame=(300, y, 200, 30),
                  flags=frozenset({"enabled", *flags}), in_web=True)  # fmt: skip
        rows.append(row)
        return row

    add("AXWebArea", "Results page")
    add("AXButton", "Guide")
    add("AXLink", "Home logo")
    add("AXComboBox", "Search", None, 180, "editable")
    add("AXButton", "Search")
    add("AXButton", "Search with your voice")
    for i in range(30):
        add("AXLink", f"Guide entry {i}", None, 250 + i * 20)
        add("AXStaticText", None, f"Guide entry {i}", 250 + i * 20)
    for i in range(12):
        add("AXButton", f"Chip {i}", None, 230)
    for i in range(30):
        y = 260 + i * 120
        offscreen = ("offscreen",) if y > 1000 else ()
        add("AXLink", f"Video thumbnail {i}", None, y, *offscreen)
        add("AXHeading", f"Video title {i}", None, y, *offscreen)
        add("AXLink", f"Video title link {i}", None, y, *offscreen)
        add("AXStaticText", None, f"Channel {i}", y, *offscreen)
        add("AXStaticText", None, f"{i} views", y, *offscreen)
        add("AXListMarker", None, "•", y, *offscreen)
        add("AXButton", f"Action menu {i}", None, y, *offscreen)
    return rows


def _browser_table() -> tuple[ElementTable, dict[str, str]]:
    """Window 1's chrome, then the results page as its web content, then windows 2 and 3 (capped at 400)."""
    fixture = _rows_from_fixture()
    front_native = [r for w, r in fixture if w == 0 and r.in_web is not True]
    others = [r for w, r in fixture if w != 0]
    page = _results_page(1000)
    rows = [*front_native, *page, *others][:MAX_ROWS]
    named = {r.label: r.ref for r in page if r.label}
    return ElementTable(7, "Google Chrome", "Window 1", True, "ok", "ax_rich", tuple(rows), True), named


def test_active_rows_end_at_the_second_window_row() -> None:
    rows = (Row("e1", "AXWindow", label="One"), Row("e2", "AXButton", label="b"),
            Row("e3", "AXWindow", label="Two"), Row("e4", "AXButton", label="c"))  # fmt: skip
    assert active_rows(rows) == [True, True, False, False]
    assert active_rows((Row("e1", "AXButton", label="b"),)) == [True]  # no window row: all active


def test_tiers_for_web_content_and_other_windows() -> None:
    link = Row("e1", "AXLink", label="A result", in_web=True)
    text = Row("e2", "AXStaticText", value="12 views", in_web=True)
    marker = Row("e3", "AXListMarker", in_web=True)
    assert tier(link) == 4 and tier(text) == 5 and tier(marker) == 6
    assert tier(Row("e4", "AXHeading", label="Title", in_web=True)) == 4
    assert tier(link, active=False) == OTHER_WINDOW
    assert tier(Row("e5", "AXTextField", flags=frozenset({"editable"})), active=False) == OTHER_WINDOW
    assert tier(Row("e6", "AXTextField", flags=frozenset({"focused"})), active=False) == 1  # focus stays
    assert tier(Row("e7", "AXLink", label="x", in_web=True, flags=frozenset({"offscreen"}))) == OFFSCREEN


def test_the_front_pages_search_box_button_and_results_fit_a_real_prompt() -> None:
    table, named = _browser_table()
    prompt = build_planner_prompt(task="open youtube and search for lo fi music", table=table, tag=TAG)
    shown = prompt.shown_refs
    assert prompt.over_budget is False
    for label in ("Search", "Search with your voice", "Video thumbnail 0", "Video title link 0",
                  "Video title 1", "Video thumbnail 5"):  # fmt: skip
        assert named[label] in shown, label
    # the browser's own controls of the front window stay too
    chrome = {r.label: r.ref for r in table.rows[:60] if r.in_web is False and r.label}
    for label in ("Back", "Forward", "Address and search bar", "New tab"):
        assert chrome[label] in shown, label


def test_other_windows_and_offscreen_rows_go_first() -> None:
    table, named = _browser_table()
    active = active_rows(table.rows)
    page_refs = {r.ref for r, on in zip(table.rows, active, strict=True) if on and r.in_web is True}
    fit = fit_table(table, 6000)
    kept = fit.shown_refs
    other = [r for r, on in zip(table.rows, active, strict=True) if not on]
    assert other and not any(r.ref in kept for r in other)  # background windows are trimmed first
    assert named["Search"] in kept and named["Video thumbnail 0"] in kept
    offscreen = [r for r in table.rows if "offscreen" in r.flags]
    assert offscreen and not any(r.ref in kept for r in offscreen)
    assert page_refs & kept
    assert len(render(fit.table)) <= 6000


def test_a_native_app_table_without_web_content_keeps_its_order() -> None:
    rows = tuple(Row(f"e{i}", "AXButton", label=f"Button {i}") for i in range(1, 6))
    t = ElementTable(1, "Notes", "Shopping", True, "ok", "ax_rich", rows)
    fit = fit_table(t, len(render(t)))
    assert fit.table is t


def test_another_window_shows_only_as_its_window_row_whatever_the_budget() -> None:
    """Live 2026-12-22: three Chrome windows, three "Address and search bar" rows; the planner picked a
    background window's and the put failed. Only the front window's controls reach the prompt."""
    rows = (
        Row("e1", "AXWindow", label="Front"), Row("e2", "AXTextField", label="Address and search bar"),
        Row("e3", "AXWindow", label="Back"), Row("e4", "AXTextField", label="Address and search bar"),
        Row("e5", "AXButton", label="New tab"),
    )  # fmt: skip
    t = ElementTable(1, "Google Chrome", "Front", True, "ok", "ax_rich", rows)
    fit = fit_table(t, 100_000)
    assert fit.shown_refs == frozenset({"e1", "e2", "e3"})
    assert render(fit.table).splitlines()[0].endswith("3 of 5 shown (list rows: visible only)")
    focused = (*rows[:4], Row("e5", "AXButton", label="x", flags=frozenset({"enabled", "focused"})))
    assert "e5" in fit_table(dataclasses.replace(t, rows=focused), 100_000).shown_refs

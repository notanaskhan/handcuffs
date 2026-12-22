"""Prompt budget: trim the element table by priority so the planner prompt fits (F098, plan.md 7).

Tiers come from AX flags, the role, the secure marker, whether the row is web page content (`in_web`), whether
a label, near text or (web text only) a value is present, and which window the row is in, never from what any
text says:
  1. focused;
  2. visible (not offscreen) and state-bearing: selected, secure or editable;
  3. visible, labelled and the app's own control, not web page content (chrome-task: a browser's tabs,
     New Tab, back / forward stay when a long page fills the budget; with no web area every row is here);
  4. visible web page content you act on or find your way by (links, buttons, fields, headings...) with a
     label, near text or value;
  5. visible web page content with text (a static text's value, a labelled group);
  6. visible and with no text;
  7. web-act: a row of another window (rows after the table's second AXWindow row; the walk sends the
     frontmost window whole first, its web content included), visible;
  8. offscreen.
Tiers 2 to 6 are the active (first) window's rows; another window's visible rows are all tier 7, so the page
or document the user is working with beats a background window's toolbar and tabs. Live 2026-12-22 (three
Chrome windows, three "Address and search bar" rows): the planner put into a background window's address bar
and the act failed. So another window now shows only as its AXWindow row (its title) and a focused row; its
other rows never reach the prompt (they are counted in "N of M shown"), whatever the budget.
Rows are taken in (tier, original position) order while they fit, and the first one that doesn't stops the
fill, so a lower tier never displaces a higher one. Focused rows are always kept, even alone over budget
(the caller then reports over budget). Kept rows keep their refs and order; a row is never split. The
header says "N of M shown" (observe.table.header). Lengths are measured on the rendered, escaped text.

The full untrimmed table stays what the gate and dispatcher check against; `shown_refs` is what the model
saw, so a ref outside it is unknown even when it matches a trimmed row (F030).
"""

import dataclasses
from typing import NamedTuple

from hc.observe.table import MAX_ROWS, SECURE_ROLES, ElementTable, Row, header, render_row

_STATE = frozenset({"selected", "editable"})
WINDOW_ROLE = "AXWindow"
# web-act: page elements a step acts on or finds its way by (roles only; never what they say)
WEB_INTERACTIVE = frozenset({
    "AXLink", "AXButton", "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXCheckBox",
    "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXMenuItem", "AXTab", "AXSlider", "AXHeading",
    "AXCell", "AXRow", "AXDisclosureTriangle", "AXIncrementor",
})  # fmt: skip
OTHER_WINDOW = 7
OFFSCREEN = 8


class Fit(NamedTuple):
    table: ElementTable
    trimmed: int
    shown_refs: frozenset[str]


def tier(row: Row, *, active: bool = True) -> int:
    """The row's tier; `active` is False for a row of another window than the first (see the module doc)."""
    if "focused" in row.flags:
        return 1
    if "offscreen" in row.flags:
        return OFFSCREEN
    if not active:
        return OTHER_WINDOW
    if row.secure or row.role in SECURE_ROLES or not _STATE.isdisjoint(row.flags):
        return 2
    if row.in_web is True:
        if row.label or row.near or row.value:
            return 4 if row.role in WEB_INTERACTIVE else 5
        return 6
    if row.label or row.near:
        return 3
    return 6


def active_rows(rows: tuple[Row, ...]) -> list[bool]:
    """web-act: True for each row of the first window: every row before the table's second AXWindow row."""
    flags: list[bool] = []
    windows = 0
    for row in rows:
        if row.role == WINDOW_ROLE:
            windows += 1
        flags.append(windows <= 1)
    return flags


def _shown_elsewhere(row: Row) -> bool:
    """web-act: the rows of another window that stay: its window row (title) and a focused row."""
    return row.role == WINDOW_ROLE or "focused" in row.flags


def fit_table(table: ElementTable, budget_chars: int) -> Fit:
    """`table` trimmed so `render()` of it is at most `budget_chars` long, where the focused rows allow."""
    if not isinstance(table, ElementTable):
        raise TypeError("fit_table needs an ElementTable")
    if type(budget_chars) is not int or budget_chars < 0:
        raise ValueError("budget_chars must be an int >= 0")
    rows = table.rows
    total = len(rows) + table.trimmed
    active = active_rows(rows)
    sizes = [len(render_row(row)) + 1 for row in rows]  # each row line plus its newline
    compact = all(_shown_elsewhere(row) for row, on in zip(rows, active, strict=True) if not on)
    if (
        compact
        and len(rows) <= MAX_ROWS
        and len(header(table, len(rows), total)) + 1 + sum(sizes) <= budget_chars
    ):
        return Fit(table, 0, frozenset(row.ref for row in rows))
    tiers = [tier(row, active=on) for row, on in zip(rows, active, strict=True)]
    order = sorted(range(len(rows)), key=lambda i: (tiers[i], i))
    kept: list[int] = []
    used = 0
    for i in order:
        if len(kept) == MAX_ROWS:
            break
        if not active[i] and not _shown_elsewhere(rows[i]):
            continue  # web-act: another window shows only as its window row (its controls aren't actable)
        fits = len(header(table, len(kept) + 1, total)) + 1 + used + sizes[i] <= budget_chars
        if not fits and tiers[i] != 1:
            break
        kept.append(i)
        used += sizes[i]
    if len(kept) == len(rows):  # nothing to drop: only the header itself is over
        return Fit(table, 0, frozenset(row.ref for row in rows))
    shown = tuple(rows[i] for i in sorted(kept))
    trimmed = len(rows) - len(shown)
    fitted = dataclasses.replace(table, rows=shown, trimmed=table.trimmed + trimmed)
    return Fit(fitted, trimmed, frozenset(row.ref for row in shown))

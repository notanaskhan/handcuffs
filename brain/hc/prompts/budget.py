"""Prompt budget: trim the element table by priority so the planner prompt fits (F098, plan.md 7).

Tiers come from AX flags, the secure marker, whether the row is web page content (`in_web`) and whether a
label or near text is present, never from what that text says:
  1. focused;
  2. visible (not offscreen) and state-bearing: selected, secure or editable;
  3. visible, labelled and the app's own control, not web page content (chrome-task: a browser's tabs,
     New Tab, back / forward stay when a long page fills the budget; with no web area every row is here);
  4. visible, labelled web page content (label or near text);
  5. visible and unlabelled;
  6. offscreen.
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


class Fit(NamedTuple):
    table: ElementTable
    trimmed: int
    shown_refs: frozenset[str]


def tier(row: Row) -> int:
    if "focused" in row.flags:
        return 1
    if "offscreen" in row.flags:
        return 6
    if row.secure or row.role in SECURE_ROLES or not _STATE.isdisjoint(row.flags):
        return 2
    if row.label or row.near:
        return 4 if row.in_web is True else 3
    return 5


def fit_table(table: ElementTable, budget_chars: int) -> Fit:
    """`table` trimmed so `render()` of it is at most `budget_chars` long, where the focused rows allow."""
    if not isinstance(table, ElementTable):
        raise TypeError("fit_table needs an ElementTable")
    if type(budget_chars) is not int or budget_chars < 0:
        raise ValueError("budget_chars must be an int >= 0")
    rows = table.rows
    total = len(rows) + table.trimmed
    sizes = [len(render_row(row)) + 1 for row in rows]  # each row line plus its newline
    if len(rows) <= MAX_ROWS and len(header(table, len(rows), total)) + 1 + sum(sizes) <= budget_chars:
        return Fit(table, 0, frozenset(row.ref for row in rows))
    order = sorted(range(len(rows)), key=lambda i: (tier(rows[i]), i))
    kept: list[int] = []
    used = 0
    for i in order:
        if len(kept) == MAX_ROWS:
            break
        fits = len(header(table, len(kept) + 1, total)) + 1 + used + sizes[i] <= budget_chars
        if not fits and tier(rows[i]) != 1:
            break
        kept.append(i)
        used += sizes[i]
    if len(kept) == len(rows):  # nothing to drop: only the header itself is over
        return Fit(table, 0, frozenset(row.ref for row in rows))
    shown = tuple(rows[i] for i in sorted(kept))
    trimmed = len(rows) - len(shown)
    fitted = dataclasses.replace(table, rows=shown, trimmed=table.trimmed + trimmed)
    return Fit(fitted, trimmed, frozenset(row.ref for row in shown))

"""F139 output: one result dict (JSON schema 1), rendered as the stdout table and the docs/benchmarks.md
entry. Fixed columns, fixed widths, fixed row order; every output carries the label (docs/sprints/F139.md)."""

import json
from typing import Any

from launchbench.profile import LABEL
from launchbench.rows import ROWS, Row, by_id, not_available

SCHEMA = 1
NUMBERS = ("n", "p50_ms", "p95_ms", "min_ms", "max_ms")
ROW_KEYS = frozenset({"id", "title", "clock", "status", "needs", "n", "p50_ms", "p95_ms", "min_ms", "max_ms",
                      "run_p50s", "counts", "note"})  # fmt: skip
TOP_KEYS = frozenset({"schema", "label", "generated_at", "commit", "machine", "versions", "profile", "load",
                      "runs", "rounds", "samples", "rows"})  # fmt: skip
TARGET = "spec §7 target (real-world)"
DASH = "—"


def row_entry(row: Row, measured: dict[str, Any] | None) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": row.id, "title": row.title, "clock": row.clock, "needs": list(row.needs),
                             "run_p50s": [], "counts": {}, **dict.fromkeys(NUMBERS)}  # fmt: skip
    if row.source is None:
        return {**entry, "status": "not_available", "note": not_available(row)}
    if measured is None:
        return {**entry, "status": "not_measured", "note": "not measured (the bench stopped early)"}
    return {**entry, **measured, "status": "ok"}


def rows_of(measured: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [row_entry(row, measured.get(row.id)) for row in ROWS]


def to_json(result: dict[str, Any]) -> str:
    return json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _num(value: object, *, count: bool = False) -> str:
    if value is None:
        return DASH
    return str(value) if count else f"{float(value):.2f}"  # type: ignore[arg-type]


def _cells(entry: dict[str, Any]) -> list[str]:
    return [entry["id"], entry["clock"], _num(entry["n"], count=True), _num(entry["p50_ms"]),
            _num(entry["p95_ms"]), by_id(entry["id"]).target, entry["note"]]  # fmt: skip


HEAD = ["row", "clock", "n", "p50 ms", "p95 ms", TARGET, "note"]
WIDTHS = [20, 5, 4, 9, 9, 28]
RIGHT = {2, 3, 4}


def _line(cells: list[str]) -> str:
    parts = [
        c.rjust(w) if i in RIGHT else c.ljust(w) for i, (c, w) in enumerate(zip(cells, WIDTHS, strict=False))
    ]
    return "  ".join([*parts, cells[-1]]).rstrip()


def table(result: dict[str, Any]) -> str:
    lines = [LABEL, _line(HEAD)] + [_line(_cells(entry)) for entry in result["rows"]]
    return "\n".join(lines) + "\n"


def markdown(result: dict[str, Any], load_line: str | None) -> str:
    m, v, p = result["machine"], result["versions"], result["profile"]
    load = result["load"]
    lines = [
        f"## {result['generated_at'][:10]} · launch bench (F139)", "", f"> {LABEL}", "",
        f"- generated_at: {result['generated_at']}",
        f"- commit: {result['commit']}",
        f"- machine: {m['model']}, {m['chip']}, {m['cores']} cores, {m['arch']}",
        f"- macOS: {m['macos']}",
        f"- versions: python {v['python']}, httpx {v['httpx']}, hc {v['hc']}",
        f"- profile: {p['name']} (connect_ms {p['connect_ms']}, first_byte_ms {p['first_byte_ms']}); "
        f"runs {result['runs']}, rounds {result['rounds']}, samples {result['samples']}",
        f"- load: 1-min {load['before']:.1f} before, {load['after']:.1f} after, on {load['cores']} cores"
        + (f"; {load_line}" if load_line else ""),
        "", "| " + " | ".join(HEAD) + " |", "|" + "---|" * len(HEAD),
    ]  # fmt: skip
    lines += ["| " + " | ".join(_cells(entry)) + " |" for entry in result["rows"]]
    return "\n".join(lines) + "\n"

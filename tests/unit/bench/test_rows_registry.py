"""F139 row registry: fixed ids and order, placeholders, the stale-placeholder guardrail, the F068 warning."""

import dataclasses
import json
from pathlib import Path

from unit.bench.support import ROOT, ROW_IDS

from launchbench import rows  # isort: skip


def test_ids_and_order_are_fixed() -> None:
    assert tuple(row.id for row in rows.ROWS) == ROW_IDS


def test_placeholders_are_exactly_the_unbuilt_rows() -> None:
    placeholders = {row.id: row.needs for row in rows.ROWS if row.source is None}
    assert placeholders == {"step_overhead": ("F068",), "replay_first_run": ("F150",),
                            "replay_run": ("F150",), "replay_model_calls": ("F147", "F150")}  # fmt: skip
    assert rows.not_available(rows.by_id("replay_model_calls")) == "not available yet (needs F147 + F150)"


def features(tmp_path: Path, passing: dict[str, bool]) -> Path:
    path = tmp_path / "features.json"
    path.write_text(json.dumps([{"id": i, "passes": p} for i, p in passing.items()]), encoding="utf-8")
    return path


def test_the_real_features_file_has_no_stale_placeholder() -> None:
    done = rows.passing(ROOT / "docs/features.json")
    assert rows.stale_placeholders(done) == []


def test_stale_placeholder_guardrail_fires_when_f150_passes(tmp_path: Path) -> None:
    done = rows.passing(features(tmp_path, {"F150": True, "F068": False}))
    found = rows.stale_placeholders(done)
    assert len(found) == 3 and all("Fix: add its measure" in line for line in found)
    assert "replay_run is still a placeholder" in " ".join(found)


def test_a_filled_replay_row_is_no_longer_stale(tmp_path: Path) -> None:
    filled = tuple(dataclasses.replace(r, source="replay") if r.id.startswith("replay_") else r
                   for r in rows.ROWS)  # fmt: skip
    assert rows.stale_placeholders(frozenset({"F150"}), filled) == []


def test_f068_passing_gives_a_warning_not_a_failure(tmp_path: Path) -> None:
    assert rows.f068_warning(rows.passing(features(tmp_path, {"F068": False}))) is None
    line = rows.f068_warning(rows.passing(features(tmp_path, {"F068": True})))
    assert line is not None and line.startswith("warning: F068 passes")


def test_a_broken_features_file_counts_as_nothing_passing(tmp_path: Path) -> None:
    bad = tmp_path / "features.json"
    bad.write_text("{not json", encoding="utf-8")
    assert rows.passing(bad) == frozenset() and rows.passing(tmp_path / "missing.json") == frozenset()

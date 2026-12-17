"""F139 output: the stdout table (golden), the JSON schema, the Markdown entry, the label and the row
notes."""

import json
from pathlib import Path
from typing import Any

import pytest

from unit.bench.support import ROW_IDS, stats

from launchbench import machine, report  # isort: skip
from launchbench.profile import LABEL  # isort: skip
from launchbench.rows import NOTES  # isort: skip

GOLDEN = Path(__file__).parent / "golden_table.txt"
NOTE_ROWS = {"ttft_cold_fake": "ttft_fake", "ttft_warm_fake": "ttft_fake", "ttft_cold_wall": "ttft_wall",
             "ttft_warm_wall": "ttft_wall", "stop_handled": "stop_handled", "stop_drained": "stop_drained",
             "dispatch_per_action": "dispatch"}  # fmt: skip


def measured() -> dict[str, dict[str, Any]]:
    values = {"ttft_cold_fake": (50.0, 50.0), "ttft_warm_fake": (20.0, 20.0), "ttft_cold_wall": (32.81, 33.3),
              "ttft_warm_wall": (0.9, 1.8), "stop_handled": (0.05, 0.07), "stop_drained": (0.2, 0.8),
              "dispatch_per_action": (0.5, 0.6)}  # fmt: skip
    return {row: {**stats(*v), "run_p50s": [v[0]], "counts": {"rounds": 20}, "note": NOTES[NOTE_ROWS[row]]}
            for row, v in values.items()}  # fmt: skip


def result() -> dict[str, Any]:
    return {"schema": 1, "label": LABEL, "generated_at": "2026-12-17T10:00:00+00:00", "commit": "a" * 40,
            "machine": {"model": "Mac15,6", "chip": "Apple M3 Pro", "cores": 11, "macos": "26.2",
                        "arch": "arm64"},
            "versions": {"python": "3.14.3", "httpx": "0.29.0", "hc": "0.0.0"},
            "profile": {"name": "local_synthetic", "connect_ms": 30, "first_byte_ms": 20},
            "load": {"before": 1.0, "after": 2.0, "cores": 11, "warning": False},
            "runs": 3, "rounds": 20, "samples": 20, "rows": report.rows_of(measured())}  # fmt: skip


def test_table_matches_the_golden() -> None:
    assert report.table(result()) == GOLDEN.read_text(encoding="utf-8")


def test_json_schema_key_sets_sorted_with_a_trailing_newline() -> None:
    text = report.to_json(result())
    data = json.loads(text)
    assert (
        text.endswith("}\n") and text == json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    )
    assert set(data) == report.TOP_KEYS
    assert [row["id"] for row in data["rows"]] == list(ROW_IDS)
    assert all(set(row) == report.ROW_KEYS for row in data["rows"])


def test_placeholders_never_carry_a_number() -> None:
    rows = {row["id"]: row for row in result()["rows"]}
    for row_id in ("step_overhead", "replay_first_run", "replay_run", "replay_model_calls"):
        row = rows[row_id]
        assert row["status"] == "not_available" and row["note"].startswith("not available yet (needs F")
        assert all(row[key] is None for key in report.NUMBERS)
    lines = {line.split()[0]: line for line in report.table(result()).splitlines()[2:]}
    assert "not available yet (needs F068)" in lines["step_overhead"]
    assert lines["replay_run"].split()[1:5] == ["—", "—", "—", "—"]


def test_a_placeholder_given_a_measure_renders_its_numbers() -> None:
    """The swap-in path F150 will use: same id, same JSON shape, numbers instead of the placeholder."""
    import dataclasses

    from launchbench import rows

    row = dataclasses.replace(rows.by_id("replay_run"), source="replay")
    entry = report.row_entry(row, {**stats(3.0, 4.0, 10), "run_p50s": [3.0], "counts": {}, "note": "x"})
    assert entry["status"] == "ok" and entry["p50_ms"] == 3.0 and set(entry) == report.ROW_KEYS


def test_a_measured_row_missing_after_a_failure_is_not_measured() -> None:
    rows = {row["id"]: row for row in report.rows_of({})}
    assert rows["ttft_cold_fake"]["status"] == "not_measured" and rows["ttft_cold_fake"]["p50_ms"] is None


def test_label_and_row_notes_in_table_json_and_markdown() -> None:
    res = result()
    outputs = {
        "table": report.table(res),
        "json": report.to_json(res),
        "markdown": report.markdown(res, None),
    }
    for name, text in outputs.items():
        assert LABEL in text, name
        for note in NOTES.values():
            assert note in text, (name, note)
    assert json.loads(outputs["json"])["label"] == LABEL


def test_markdown_entry_has_date_commit_machine_and_versions() -> None:
    text = report.markdown(result(), "warning: machine under load (x)")
    for part in ("## 2026-12-17 · launch bench (F139)", "- generated_at: 2026-12-17T10:00:00+00:00",
                 f"- commit: {'a' * 40}", "- machine: Mac15,6, Apple M3 Pro, 11 cores, arm64",
                 "- macOS: 26.2", "- versions: python 3.14.3, httpx 0.29.0, hc 0.0.0",
                 "; warning: machine under load (x)"):  # fmt: skip
        assert part in text
    assert all(f"| {row_id} |" in text for row_id in ROW_IDS)


def test_machine_info_falls_back_to_unknown() -> None:
    def broken(name: str) -> str:
        raise OSError("no sysctl")

    info = machine.machine(broken)
    assert info["model"] == info["chip"] == "unknown" and info["cores"] > 0


def test_git_commit_reads_a_worktree_gitdir_without_a_subprocess(tmp_path: Path) -> None:
    common = tmp_path / "repo.git"
    gitdir = common / "worktrees" / "w"
    gitdir.mkdir(parents=True)
    (gitdir / "HEAD").write_text("ref: refs/heads/f139\n")
    (gitdir / "commondir").write_text("../..\n")
    (common / "packed-refs").write_text(f"# pack-refs\n{'b' * 40} refs/heads/f139\n")
    work = tmp_path / "work"
    work.mkdir()
    (work / ".git").write_text(f"gitdir: {gitdir}\n")
    assert machine.git_commit(work) == "b" * 40
    (common / "refs/heads").mkdir(parents=True)
    (common / "refs/heads/f139").write_text("c" * 40 + "\n")
    assert machine.git_commit(work) == "c" * 40


@pytest.mark.parametrize("head", ["not a sha", "ref: refs/heads/missing"])
def test_git_commit_unknown_on_anything_odd(tmp_path: Path, head: str) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git/HEAD").write_text(head)
    assert machine.git_commit(tmp_path) == "unknown"

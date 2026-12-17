"""F165 test step 2: two resets give the same starting state, whatever a take did in between; a crash
mid-reset recovers to it; plus the confirm and launch rules (docs/sprints/F165.md §3.5, §4)."""

import json
import os
import stat
from pathlib import Path

import pytest

from hc.cli.demo import apps, fsops
from hc.cli.demo.layout import DOC, DOC_TEXT, LAUNCH_FAILED, NOT_CONFIRMED, OK, UNSAFE
from unit.demo.kit import Env, checksums, make_env, snapshot


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path)


def _take(root: Path) -> None:
    """What a demo take leaves behind: TextEdit edited the doc, Chrome and a saved skill wrote files."""
    (root / DOC).write_text("handcuffs-demo\nthe agent typed this\n", encoding="utf-8")
    (root / "chrome-profile" / "Default").mkdir()
    (root / "chrome-profile" / "Default" / "History").write_bytes(b"x" * 100)
    (root / "chrome-profile" / "Cache").mkdir()
    (root / "chrome-profile" / "Cache" / "data_0").write_bytes(b"c" * 10)
    (root / "skills" / "handcuffs-demo-search.json").write_text("{}", encoding="utf-8")


def test_two_resets_give_identical_state_after_a_take(env: Env) -> None:
    assert env.reset() == OK
    first = checksums(env.root)
    manifest = (env.root / "MANIFEST.json").read_bytes()
    assert set(first) == {"MANIFEST.json", DOC, "chrome-profile/.handcuffs-demo", "skills/.handcuffs-demo"}
    assert (env.root / DOC).read_text(encoding="utf-8") == DOC_TEXT
    _take(env.root)
    assert env.reset() == OK
    assert checksums(env.root) == first
    assert (env.root / "MANIFEST.json").read_bytes() == manifest
    assert any("changed since the last reset" in line for line in env.lines)


def test_modes_are_private(env: Env) -> None:
    old = os.umask(0o022)
    try:
        assert env.reset() == OK
    finally:
        os.umask(old)
    assert os.umask(old) == old  # the CLI restored the umask
    for rel, (mode, _, digest) in snapshot(env.root).items():
        assert stat.S_IMODE(mode) == (0o600 if digest else 0o700), rel
    assert stat.S_IMODE(env.root.lstat().st_mode) == 0o700


def test_manifest_is_deterministic_and_has_no_absolute_paths(env: Env) -> None:
    assert env.reset() == OK
    raw = (env.root / "MANIFEST.json").read_text(encoding="utf-8")
    body = json.loads(raw)
    assert body["complete"] is True and body["created_parent"] is True
    assert str(env.base) not in raw and "time" not in raw
    assert [e["path"] for e in body["entries"]] == [DOC, "chrome-profile", "skills"]


def test_fault_mid_reset_keeps_old_manifest_and_recovers(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    assert env.reset() == OK
    first, manifest = checksums(env.root), (env.root / "MANIFEST.json").read_bytes()
    real = fsops.write_atomic

    def failing(folder: int, name: str, data: bytes) -> None:
        if name == DOC:
            raise OSError("disk full")
        real(folder, name, data)

    monkeypatch.setattr(fsops, "write_atomic", failing)
    _take(env.root)
    assert env.reset() == UNSAFE
    assert (env.root / "MANIFEST.json").read_bytes() == manifest  # the old manifest stays until replaced
    assert not (env.root / DOC).exists()
    monkeypatch.setattr(fsops, "write_atomic", real)
    assert env.reset() == OK
    assert checksums(env.root) == first


def test_first_run_fault_recovers_from_the_pending_manifest(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = fsops.make_tree

    def failing(folder: int, name: str) -> None:
        if name == "skills":
            raise OSError("boom")
        real(folder, name)

    monkeypatch.setattr(fsops, "make_tree", failing)
    assert env.reset() == UNSAFE
    pending = json.loads((env.root / "MANIFEST.json").read_text(encoding="utf-8"))
    assert pending["complete"] is False and len(pending["entries"]) == 3
    monkeypatch.setattr(fsops, "make_tree", real)
    assert env.reset() == OK
    fresh = make_env(env.base / "again")
    assert fresh.reset() == OK
    assert checksums(env.root) == checksums(fresh.root)


def test_listed_but_missing_entry_is_a_no_op(env: Env) -> None:
    assert env.reset() == OK
    first = checksums(env.root)
    (env.root / DOC).unlink()
    (env.root / "skills" / ".handcuffs-demo").unlink()
    (env.root / "skills").rmdir()
    assert env.reset() == OK
    assert checksums(env.root) == first


@pytest.mark.parametrize("answer", ["n", "", "Y es", "no", "yy", None])
def test_anything_but_y_is_not_confirmed(env: Env, answer: str | None) -> None:
    assert env.reset(answer=answer) == NOT_CONFIRMED
    assert not env.root.exists() and env.runner.opens == []


@pytest.mark.parametrize("answer", ["y", "Y", "yes", " YES "])
def test_y_or_yes_confirms(env: Env, answer: str) -> None:
    assert env.reset(answer=answer) == OK


def test_launch_argv_exact(env: Env) -> None:
    assert env.reset() == OK
    root = str(env.root)
    assert env.runner.opens == [
        [apps.OPEN, "-n", f"{env.repo}/app/.build/FixtureApp.app"],
        [apps.OPEN, "-b", "com.apple.TextEdit", f"{root}/{DOC}"],
        [apps.OPEN, "-n", "-b", "com.google.Chrome", "--args", f"--user-data-dir={root}/chrome-profile",
         f"--disk-cache-dir={root}/chrome-profile/Cache", "--use-mock-keychain", "--no-first-run",
         "--no-default-browser-check", "about:blank"],
    ]  # fmt: skip


def test_open_failure_exits_6_with_files_reset(env: Env) -> None:
    from unit.demo.kit import FakeRunner

    assert env.reset(runner=FakeRunner(open_status=1)) == LAUNCH_FAILED
    assert (env.root / DOC).read_text(encoding="utf-8") == DOC_TEXT
    assert len(env.runner.opens) == 1


def test_dry_run_runs_and_writes_nothing(env: Env) -> None:
    before = snapshot(env.base)
    assert env.run("reset") == OK
    assert env.runner.calls == [] and env.prompts == []
    assert snapshot(env.base) == before
    assert (
        sum(line.startswith("DRY  ") for line in env.lines) == 12
    )  # parent, root, 6 files/trees, 3 apps, 2 untouched


def test_writes_go_through_the_surveyed_descriptor(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Security review LOW 6: an ancestor swapped after the checks can't redirect the writes."""
    from hc.cli.demo import plan

    assert env.reset() == OK
    _take(env.root)
    real = plan.survey
    moved = env.base / "moved"

    def swap(state: plan.RootState) -> plan.Survey:
        found = real(state)
        env.home.rename(moved)  # the checked folder moves away...
        (env.root).mkdir(parents=True)  # ...and a decoy appears at its old path
        return found

    monkeypatch.setattr(plan, "survey", swap)
    assert env.reset() == OK
    assert list(env.root.iterdir()) == []  # the decoy got nothing
    doc = moved / env.root.relative_to(env.home) / DOC
    assert doc.read_text(encoding="utf-8") == DOC_TEXT


def test_crash_between_tree_mkdir_and_marker_recovers(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Evaluator LOW: an unmarked tree left by a crash inside make_tree must not block the next reset."""
    from hc.cli.demo.layout import MARKER

    assert env.reset() == OK
    first = checksums(env.root)
    real = fsops.write_atomic

    def failing(folder: int, name: str, data: bytes) -> None:
        if name == MARKER:
            raise OSError("crash after mkdir")
        real(folder, name, data)

    monkeypatch.setattr(fsops, "write_atomic", failing)
    assert env.reset() == UNSAFE
    assert (env.root / "chrome-profile").is_dir() and not (env.root / "chrome-profile" / MARKER).exists()
    monkeypatch.setattr(fsops, "write_atomic", real)
    assert env.reset() == OK
    assert checksums(env.root) == first


def test_marker_temp_leftover_in_tree_recovers(env: Env) -> None:
    from hc.cli.demo.layout import MARKER

    assert env.reset() == OK
    first = checksums(env.root)
    tree = env.root / "skills"
    (tree / MARKER).unlink()
    (tree / "..0123456789abcdef.tmp").write_bytes(b"partial")
    assert env.reset() == OK
    assert checksums(env.root) == first


def test_unmarked_tree_with_other_content_still_refused(env: Env) -> None:
    from hc.cli.demo.layout import MARKER

    assert env.reset() == OK
    tree = env.root / "skills"
    (tree / MARKER).unlink()
    (tree / "..0123456789abcdef.tmp").write_bytes(b"partial")
    (tree / "notes.txt").write_text("mine", encoding="utf-8")
    assert env.reset() == UNSAFE
    assert (tree / "notes.txt").exists()

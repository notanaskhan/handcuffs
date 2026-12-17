"""F165 test step 3: `make demo-clean` removes exactly what the manifest lists, and nothing that isn't
ours, whatever the manifest says (docs/sprints/F165.md §3.2, §3.3, §4)."""

import json
import os
import shutil
from pathlib import Path

import pytest

from hc.cli.demo import fsops
from hc.cli.demo.layout import DOC, MARKER, MARKER_BYTES, OK, UNSAFE
from unit.demo.kit import Env, make_env, snapshot


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path)


def _manifest(env: Env) -> dict[str, object]:
    body: dict[str, object] = json.loads((env.root / "MANIFEST.json").read_text(encoding="utf-8"))
    return body


def _write_manifest(env: Env, body: object) -> None:
    path = env.root / "MANIFEST.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    path.chmod(0o600)


def test_reset_then_clean_restores_the_snapshot(env: Env) -> None:
    before = snapshot(env.home)
    assert env.reset() == OK
    assert env.clean() == OK
    assert snapshot(env.home) == before  # the created parent went too
    assert env.runner.opens == []  # clean never opens anything


def test_clean_keeps_a_parent_it_did_not_create(env: Env) -> None:
    env.root.parent.mkdir(mode=0o700)
    (env.root.parent / "agents").mkdir()
    assert env.reset() == OK
    assert _manifest(env)["created_parent"] is False
    assert env.clean() == OK
    assert (env.root.parent / "agents").is_dir() and not env.root.exists()


def test_created_parent_with_other_content_is_kept_not_rmtreed(env: Env) -> None:
    assert env.reset() == OK
    (env.root.parent / "agents").mkdir()
    (env.root.parent / "agents" / "a.json").write_text("{}", encoding="utf-8")
    assert env.clean() == OK
    assert (env.root.parent / "agents" / "a.json").exists() and not env.root.exists()


def test_clean_twice_is_a_no_op(env: Env) -> None:
    assert env.reset() == OK
    assert env.clean() == OK
    assert env.clean() == OK
    assert "nothing to clean" in env.lines


def test_unlisted_file_is_kept_and_reported(env: Env) -> None:
    assert env.reset() == OK
    (env.root / "mine.txt").write_text("mine", encoding="utf-8")
    assert env.clean() == OK
    assert sorted(os.listdir(env.root)) == ["mine.txt"]
    assert any("mine.txt" in line and "keep" in line for line in env.lines)
    assert env.reset() == UNSAFE  # reset refuses unlisted entries


def test_only_ds_store_is_tolerated(env: Env) -> None:
    assert env.reset() == OK
    (env.root / ".DS_Store").write_bytes(b"x")
    assert env.reset() == OK
    (env.root / ".secret").write_bytes(b"x")
    assert env.reset() == UNSAFE
    assert env.clean() == OK
    assert sorted(os.listdir(env.root)) == [".DS_Store", ".secret"]


def test_ds_store_alone_goes_with_the_root(env: Env) -> None:
    assert env.reset() == OK
    (env.root / ".DS_Store").write_bytes(b"x")
    assert env.clean() == OK
    assert not env.root.exists()


def test_no_manifest_and_non_empty_root_refused(env: Env) -> None:
    env.root.parent.mkdir()
    env.root.mkdir(mode=0o700)
    (env.root / DOC).write_text("someone's", encoding="utf-8")
    assert env.clean() == UNSAFE
    assert env.reset() == UNSAFE
    assert (env.root / DOC).read_text(encoding="utf-8") == "someone's"


BAD_ENTRIES = [
    [{"path": "../outside.txt", "kind": "file"}],
    [{"path": "/etc/hosts", "kind": "file"}],
    [{"path": "skills/../../x", "kind": "tree"}],
    [{"path": "other.txt", "kind": "file"}],
    [{"path": DOC, "kind": "tree"}],
    [{"path": "skills", "kind": "file"}],
    [{"path": DOC, "kind": "file", "extra": 1}],
    [{"path": DOC, "kind": "file", "sha256": "zz"}],
    [{"path": DOC, "kind": "file"}, {"path": DOC, "kind": "file"}],
]


@pytest.mark.parametrize("entries", BAD_ENTRIES)
def test_tampered_manifest_refused_and_nothing_removed(
    env: Env, entries: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert env.reset() == OK
    (env.base / "outside.txt").write_text("keep", encoding="utf-8")
    body = _manifest(env)
    body["entries"] = entries
    _write_manifest(env, body)
    removed: list[str] = []
    monkeypatch.setattr(fsops, "remove_entry", lambda *a: removed.append(a[1]))
    monkeypatch.setattr(fsops, "remove_plain", lambda *a: removed.append(a[1]))
    before = snapshot(env.base)
    assert env.clean() == UNSAFE
    assert env.reset() == UNSAFE
    assert removed == [] and snapshot(env.base) == before


@pytest.mark.parametrize("change", ["extra_key", "schema", "not_bool", "seventeen"])
def test_manifest_shape_refused(env: Env, change: str) -> None:
    assert env.reset() == OK
    body = _manifest(env)
    if change == "extra_key":
        body["when"] = "now"
    elif change == "schema":
        body["schema"] = "hc.demo.manifest/2"
    elif change == "not_bool":
        body["complete"] = "yes"
    else:
        body["entries"] = [{"path": DOC, "kind": "file"}] * 17
    _write_manifest(env, body)
    assert env.clean() == UNSAFE
    assert (env.root / DOC).exists()
    if change == "seventeen":
        assert env.run("clean") == UNSAFE


def test_seventeen_entries_refused_for_the_limit(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert env.reset() == OK
    body = _manifest(env)
    body["entries"] = [{"path": DOC, "kind": "file"}] * 17
    _write_manifest(env, body)
    assert env.clean() == UNSAFE
    assert "too many entries" in capsys.readouterr().err


def test_manifest_symlink_or_wrong_mode_refused(env: Env) -> None:
    assert env.reset() == OK
    manifest = env.root / "MANIFEST.json"
    manifest.chmod(0o644)
    assert env.clean() == UNSAFE
    manifest.chmod(0o600)
    real = env.base / "real.json"
    shutil.copy(manifest, real)
    manifest.unlink()
    manifest.symlink_to(real)
    assert env.clean() == UNSAFE
    assert (env.root / DOC).exists()


def test_symlinked_tree_is_not_followed(env: Env) -> None:
    assert env.reset() == OK
    outside = env.base / "elsewhere"
    outside.mkdir()
    (outside / MARKER).write_bytes(MARKER_BYTES)
    (outside / "precious").write_text("keep", encoding="utf-8")
    shutil.rmtree(env.root / "chrome-profile")
    (env.root / "chrome-profile").symlink_to(outside)
    assert env.clean() == UNSAFE
    assert env.reset() == UNSAFE
    assert (outside / "precious").read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("marker", [None, b"", MARKER_BYTES + b"x", MARKER_BYTES[:-1]])
def test_tree_needs_the_exact_marker(env: Env, marker: bytes | None) -> None:
    assert env.reset() == OK
    path = env.root / "skills" / MARKER
    path.unlink()
    if marker is not None:
        path.write_bytes(marker)
        path.chmod(0o600)
    (env.root / "skills" / "kept").write_text("x", encoding="utf-8")
    assert env.clean() == UNSAFE
    assert (env.root / "skills" / "kept").exists()


def test_doc_symlink_refused_outside_file_intact(env: Env) -> None:
    assert env.reset() == OK
    outside = env.base / "notes.txt"
    outside.write_text("real notes", encoding="utf-8")
    (env.root / DOC).unlink()
    (env.root / DOC).symlink_to(outside)
    assert env.reset() == UNSAFE
    assert env.clean() == UNSAFE
    assert outside.read_text(encoding="utf-8") == "real notes"


def test_modified_doc_is_removed_by_clean(env: Env) -> None:
    assert env.reset() == OK
    (env.root / DOC).write_text("the take typed here", encoding="utf-8")
    assert env.clean() == OK
    assert not env.root.exists()


def test_rmtree_without_symlink_safety_refuses(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    assert env.reset() == OK
    monkeypatch.setattr(shutil.rmtree, "avoids_symlink_attacks", False)
    assert env.clean() == UNSAFE
    assert (env.root / "chrome-profile" / MARKER).exists()


def test_forged_created_parent_with_root_option_keeps_parent(env: Env) -> None:
    parent = env.base / "pre"
    parent.mkdir(mode=0o700)
    root = parent / "handcuffs-demo"
    assert env.run("reset", "--live", "--root", str(root)) == OK
    body = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
    assert body["created_parent"] is False
    body["created_parent"] = True
    _write_manifest_at(root, body)
    assert env.run("clean", "--live", "--root", str(root)) == OK
    assert parent.is_dir() and not root.exists()


def test_created_parent_with_root_option_is_never_removed(env: Env) -> None:
    root = env.base / "made" / "handcuffs-demo"
    assert env.run("reset", "--live", "--root", str(root)) == OK
    assert env.run("clean", "--live", "--root", str(root)) == OK
    assert root.parent.is_dir() and not root.exists()


def _write_manifest_at(root: Path, body: object) -> None:
    path = root / "MANIFEST.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    path.chmod(0o600)

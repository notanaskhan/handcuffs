"""F165 root guard (docs/sprints/F165.md §3.1): one folder named handcuffs-demo at its real path, ours,
private, and at most one level created above it."""

import os
from pathlib import Path

import pytest

from hc.cli.demo.layout import BAD_ARGS, OK, UNSAFE, Refused, guard_root
from unit.demo.kit import Env, make_env, snapshot


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path)


def _refused(env: Env, root: Path | str) -> None:
    before = snapshot(env.base)
    assert env.run("reset", "--live", "--root", str(root)) == UNSAFE
    assert env.run("clean", "--live", "--root", str(root)) == UNSAFE
    assert snapshot(env.base) == before and env.runner.calls == []


def test_basename_must_be_handcuffs_demo(env: Env) -> None:
    _refused(env, env.base / "demo")


def test_relative_root_refused(env: Env) -> None:
    _refused(env, "handcuffs-demo")


def test_home_or_repo_ancestor_refused(env: Env) -> None:
    named = env.base / "handcuffs-demo"
    (named / "repo").mkdir(parents=True)
    env.repo = named / "repo"
    _refused(env, named)


def test_symlinked_ancestor_refused(env: Env) -> None:
    real = env.base / "real"
    (real / "x").mkdir(parents=True)
    (env.base / "link").symlink_to(real)
    _refused(env, env.base / "link" / "x" / "handcuffs-demo")


def test_dotdot_and_double_slash_refused(env: Env) -> None:
    _refused(env, f"{env.base}/home/../handcuffs-demo")
    _refused(env, f"{env.base}//handcuffs-demo")


def test_root_itself_a_symlink_refused(env: Env) -> None:
    target = env.base / "t" / "handcuffs-demo"
    target.mkdir(parents=True)
    (env.base / "x").mkdir()
    (env.base / "x" / "handcuffs-demo").symlink_to(target)
    _refused(env, env.base / "x" / "handcuffs-demo")


def test_group_writable_root_refused(env: Env) -> None:
    root = env.base / "g" / "handcuffs-demo"
    root.mkdir(parents=True)
    root.chmod(0o770)
    _refused(env, root)


def test_foreign_owner_refused(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    root = env.base / "f" / "handcuffs-demo"
    root.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(os, "getuid", lambda: os.geteuid() + 1)
    _refused(env, root)


def test_missing_grandparent_refused(env: Env) -> None:
    _refused(env, env.base / "no" / "such" / "handcuffs-demo")
    assert not (env.base / "no").exists()


def test_one_missing_level_is_created_and_recorded(env: Env) -> None:
    root = env.base / "one" / "handcuffs-demo"
    assert not root.parent.exists()
    assert env.run("reset", "--live", "--root", str(root)) == OK
    assert (root.parent.lstat().st_mode & 0o777) == 0o700


def test_default_root_is_under_home(env: Env) -> None:
    assert env.run("reset") == OK
    assert "demo folder: ~/Library/Application Support/handcuffs/handcuffs-demo" in env.lines


@pytest.mark.parametrize("argv", [[], ["wipe"], ["reset", "--force"], ["reset", "--root"]])
def test_bad_arguments_exit_2_without_echo(
    env: Env, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert env.run(*argv) == BAD_ARGS
    err = capsys.readouterr().err
    assert "bad arguments" in err and "wipe" not in err and "--force" not in err


@pytest.mark.parametrize("bad", ["\n", "\x00", "\x1f", "\x7f", "\t"])
def test_control_characters_in_root_refused(env: Env, bad: str) -> None:
    with pytest.raises(Refused) as caught:
        guard_root(f"{env.base}/a{bad}b/handcuffs-demo", str(env.home), str(env.repo))
    assert caught.value.code == UNSAFE and "control" in caught.value.message


def test_control_character_root_via_cli_refused(env: Env) -> None:
    _refused(env, f"{env.base}/a\nb/handcuffs-demo")


@pytest.mark.parametrize("abbrev", ["--l", "--li", "--r"])
def test_abbreviated_options_refused(env: Env, abbrev: str) -> None:
    assert env.run("reset", abbrev) == BAD_ARGS
    assert not env.root.exists()

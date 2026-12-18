"""fix-child-session (ADR 0046 addendum): every child hc starts leads its own session, so it has no
controlling terminal and can't TIOCSTI an answer into a Live confirm card. The one exception is the client in
an app tree (ADR 0032): the app signals the tree's process group, and that tree has no terminal."""

import subprocess
from pathlib import Path
from typing import Any

import pytest

from hc.cli import spawn
from hc.cli.demo import apps
from hc.cli.hygiene import gitproc


class Recorder:
    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []

    def __call__(self, args: Any, **kw: Any) -> Any:
        self.seen.append(kw)
        return self

    # enough of Popen / CompletedProcess for the callers under test
    returncode = 0
    stdout = ""
    stdin = None

    def communicate(self) -> tuple[bytes, bytes]:
        return b"", b""


def test_own_session_is_false_only_in_an_app_tree() -> None:
    assert spawn.own_session(spawn.client_env(9, Path("/s"), {})) is True
    assert spawn.own_session(spawn.client_env(9, Path("/s"), {}, app_stop_fd=12)) is False
    assert spawn.own_session({}) is True


def test_hc_run_spawns_the_client_in_a_new_session(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    monkeypatch.setattr(spawn.subprocess, "Popen", rec)
    spawn.spawn_client(Path("/opt/hc-client"), spawn.client_env(9, Path("/s"), {}), 9)
    spawn.spawn_client(Path("/opt/hc-client"), spawn.client_env(9, Path("/s"), {}, app_stop_fd=12), 9)
    assert [kw["start_new_session"] for kw in rec.seen] == [True, False]
    assert all("process_group" not in kw and "preexec_fn" not in kw for kw in rec.seen)


def test_git_runs_in_a_new_session(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    monkeypatch.setattr(gitproc.subprocess, "Popen", rec)
    gitproc.Git("/repo").popen(["status"])
    assert rec.seen[0]["start_new_session"] is True


def test_the_demo_runner_runs_in_a_new_session(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    monkeypatch.setattr(apps.subprocess, "run", rec)
    apps.run([apps.PS, "-axww"])
    assert rec.seen[0]["start_new_session"] is True
    assert rec.seen[0]["stdin"] == subprocess.DEVNULL

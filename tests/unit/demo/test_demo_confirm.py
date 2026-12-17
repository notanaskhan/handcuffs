"""F165 evaluator MEDIUM: the real tty prompt. Piped input is never a yes, so `echo y | make demo LIVE=1`
can't act (docs/sprints/F165.md §1.3 step 7)."""

import io
import sys
from pathlib import Path

import pytest

from hc.cli.demo import cli
from hc.cli.demo.layout import NOT_CONFIRMED
from unit.demo.kit import FakeRunner, make_env, snapshot


class FakeTty(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_piped_y_is_not_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    assert cli.ask_tty("ok? ") is None


def test_piped_y_through_main_exits_5_and_does_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = make_env(tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    runner = FakeRunner()
    before = snapshot(env.base)
    code = cli.main(
        ["reset", "--live"], runner=runner, home=str(env.home), repo=str(env.repo), say=lambda _: None
    )
    assert code == NOT_CONFIRMED
    assert snapshot(env.base) == before and runner.opens == []


def test_tty_at_eof_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", FakeTty(""))
    assert cli.ask_tty("ok? ") is None


def test_tty_answer_is_returned(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "stdin", FakeTty("y\n"))
    assert cli.ask_tty("ok? ") == "y"
    assert "ok? " in capsys.readouterr().out

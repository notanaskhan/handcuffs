"""Skeleton smoke tests: the package imports and the CLI entry point runs."""

import hc
from hc.cli import main


def test_version_is_set() -> None:
    assert hc.__version__ == "0.0.0"


def test_cli_version_exits_zero(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["--version"]) == 0
    assert "handcuffs" in capsys.readouterr().out


def test_cli_unknown_command_exits_two() -> None:
    assert main(["fly"]) == 2

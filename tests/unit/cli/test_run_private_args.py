"""F042: `hc run --private` arguments and the client's environment. Nothing is spawned here."""

from pathlib import Path

import pytest

from hc.cli import spawn
from hc.cli.run_cmd import RunArgs, parse_args


@pytest.mark.parametrize("argv", [["t", "--app", "Notes", "--private"], ["--private", "t", "--app", "Notes"],
                                  ["t", "--private", "--app=Notes"]])  # fmt: skip
def test_private_in_any_position(argv: list[str]) -> None:
    assert parse_args(argv) == RunArgs("t", "Notes", False, True)


def test_default_is_off() -> None:
    assert parse_args(["t", "--app", "Notes"]) == RunArgs("t", "Notes", False, False)


@pytest.mark.parametrize("argv", [["t", "--app", "Notes", "--private", "--private"],
                                  ["t", "--app", "Notes", "--private=1"],
                                  ["t", "--app", "Notes", "--private="],
                                  ["t", "--private", "Notes"]])  # fmt: skip
def test_bad_private_forms_are_usage_errors(argv: list[str]) -> None:
    assert parse_args(argv) is None


def test_client_env_carries_the_private_app_only_when_given() -> None:
    base = {"HOME": "/Users/nobody", "HC_PRIVATE_APP": "com.apple.Safari"}
    env = spawn.client_env(7, Path("/run/brain.sock"), base, private_app="com.apple.Notes")
    assert env["HC_PRIVATE_APP"] == "com.apple.Notes"
    assert "HC_PRIVATE_APP" not in spawn.client_env(7, Path("/run/brain.sock"), base)
    assert "HC_PRIVATE_APP" not in spawn.CLIENT_ENV_KEEP

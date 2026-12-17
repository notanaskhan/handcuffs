"""F033 Rev 2 item 5: `--no-release-replay` on `hc run` and `hc observe` reaches the client only as
HC_NO_RELEASE_REPLAY=1, written by the brain from the flag, never inherited. Nothing is spawned here."""

from pathlib import Path

import pytest

from hc.cli import spawn
from hc.cli.observe_cmd import observe_args
from hc.cli.run_cmd import RunArgs, parse_args

SOCK = Path("/run/brain.sock")


@pytest.mark.parametrize("argv", [["t", "--app", "Notes", "--no-release-replay"],
                                  ["--no-release-replay", "t", "--app=Notes"]])  # fmt: skip
def test_run_flag_in_any_position(argv: list[str]) -> None:
    assert parse_args(argv) == RunArgs("t", "Notes", False, False, True)


def test_run_default_replays() -> None:
    parsed = parse_args(["t", "--app", "Notes"])
    assert parsed is not None and parsed.no_release_replay is False


@pytest.mark.parametrize("argv", [["t", "--app", "Notes", "--no-release-replay", "--no-release-replay"],
                                  ["t", "--app", "Notes", "--no-release-replay=1"]])  # fmt: skip
def test_run_bad_forms_are_usage_errors(argv: list[str]) -> None:
    assert parse_args(argv) is None


def test_observe_flag() -> None:
    assert observe_args(["--app", "Notes"]) == ("Notes", True)
    assert observe_args(["--app", "Notes", "--no-release-replay"]) == ("Notes", False)
    assert observe_args(["--no-release-replay", "--app=Notes"]) == ("Notes", False)
    assert observe_args(["--app", "Notes", "--no-release-replay", "--no-release-replay"]) is None
    assert observe_args(["--no-release-replay"]) is None


def test_env_carries_the_key_only_with_the_flag_and_never_from_the_parent() -> None:
    base = {"HOME": "/Users/nobody", "HC_NO_RELEASE_REPLAY": "1"}
    assert "HC_NO_RELEASE_REPLAY" not in spawn.client_env(7, SOCK, base)
    env = spawn.client_env(7, SOCK, base, release_replay=False)
    assert env["HC_NO_RELEASE_REPLAY"] == "1"
    assert set(env) == {"HOME", "HC_SESSION_TOKEN_FD", "HC_SOCKET", "HC_NO_RELEASE_REPLAY"}

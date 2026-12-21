"""F120 (contract § 0.1, T1; mutants M1/M12): the one Live input of an app tree is the spawn variable
HC_APP_LIVE. `take_live` pops it whatever its value (the client never inherits it) and is True only for exactly
"1"; `session_main` feeds it to `SessionConfig.live_capable` and nothing else does."""

import os
from typing import Any

import pytest

from hc.cli import session_cmd
from hc.cli.session_cmd import LIVE_ENV, SessionConfig, take_live


@pytest.mark.parametrize(("value", "live"), [("1", True), ("0", False), ("true", False), (" 1", False),
                                             ("1\n", False), ("", False), ("11", False)])  # fmt: skip
def test_only_exactly_one_is_live_and_the_variable_always_leaves(value: str, live: bool) -> None:
    environ = {LIVE_ENV: value, "HOME": "/x"}
    assert take_live(environ) is live
    assert environ == {"HOME": "/x"}


def test_absent_is_rehearsal() -> None:
    environ = {"HOME": "/x"}
    assert take_live(environ) is False and environ == {"HOME": "/x"}


def test_the_name_is_the_apps() -> None:
    assert LIVE_ENV == "HC_APP_LIVE"


def test_session_config_defaults_to_rehearsal() -> None:
    assert SessionConfig.__dataclass_fields__["live_capable"].default is False


@pytest.mark.parametrize(("value", "live"), [("1", True), (None, False), ("yes", False)])
def test_session_main_feeds_the_variable_to_the_config_and_pops_it(
    monkeypatch: pytest.MonkeyPatch, value: str | None, live: bool
) -> None:
    seen: list[Any] = []

    async def fake_run(cfg: SessionConfig) -> int:
        seen.append(cfg)
        return 0

    monkeypatch.setattr(session_cmd, "take_fds", lambda environ: (7, 8))
    monkeypatch.setattr(session_cmd, "run_session", fake_run)
    monkeypatch.delenv(LIVE_ENV, raising=False)
    if value is not None:
        monkeypatch.setenv(LIVE_ENV, value)
    assert session_cmd.session_main([]) == 0
    assert seen[0].live_capable is live
    assert LIVE_ENV not in os.environ

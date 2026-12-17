"""F089: `hc check` arguments, dispatch and Ctrl-C (exit 130)."""

from pathlib import Path
from typing import Any

import pytest

import hc.cli as cli
from hc.cli import check_cmd


def test_extra_args_are_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert check_cmd.check_main(["--nope"]) == 2
    assert "usage: hc check" in capsys.readouterr().err


def test_main_dispatches_check(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(cli, "check_main", lambda args: seen.append(args) or 0)
    assert cli.main(["check"]) == 0 and seen == [[]]


def test_version_lists_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--version"]) == 0
    assert "check" in capsys.readouterr().out


def test_ctrl_c_is_exit_130(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    async def interrupted(cfg: Any) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(check_cmd, "check_models", interrupted)
    assert check_cmd.run_check(check_cmd.default_config()) == 130


def test_default_config_uses_the_user_cache_and_no_test_hooks() -> None:
    cfg = check_cmd.default_config()
    assert cfg.providers is None and cfg.clients is None and cfg.routing_path is None
    assert cfg.cache_dir is not None and cfg.cache_dir.name == "handcuffs"

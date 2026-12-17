"""F029: `hc observe` argument handling. Bad input exits 2 with a fixed usage line; nothing is spawned and
user text is echoed escaped."""

from pathlib import Path
from typing import Any

import pytest

from hc import cli
from hc.cli import observe_cmd
from hc.session import observe_text as text


@pytest.mark.parametrize("argv", [["observe"], ["observe", "--app"], ["observe", "--app", ""],
                                  ["observe", "--app", "Notes", "--live"], ["observe", "Notes"],
                                  ["observe", "--ap", "Notes"]])  # fmt: skip
def test_bad_arguments_exit_2_with_usage(argv: list[str], capsys: pytest.CaptureFixture[str],
                                         monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(observe_cmd, "run_observe", _never)
    assert cli.main(argv) == 2
    out, err = capsys.readouterr()
    assert out == "" and err == text.USAGE + "\n"


def test_app_flag_forms_reach_run_observe(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, Any]] = []

    async def fake(app: str, cfg: Any) -> int:
        seen.append((app, cfg))
        return 0

    monkeypatch.setattr(observe_cmd, "run_observe", fake)
    monkeypatch.setenv("HC_CLIENT_PATH", "/abs/hc-client")
    assert cli.main(["observe", "--app", "TextEdit"]) == 0
    assert cli.main(["observe", "--app=com.apple.Notes"]) == 0
    assert [app for app, _ in seen] == ["TextEdit", "com.apple.Notes"]
    cfg = seen[0][1]
    assert cfg.client == Path("/abs/hc-client")
    assert cfg.run_dir == Path.home() / "Library/Application Support/handcuffs/run"
    assert cfg.hello_timeout_s == 5.0


def test_unknown_command_is_echoed_escaped(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["obs\x1b[31merve"]) == 2
    assert "\x1b" not in capsys.readouterr().err


async def _never(app: str, cfg: Any) -> int:
    raise AssertionError("run_observe must not run for bad arguments")

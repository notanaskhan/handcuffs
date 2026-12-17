"""F030: `hc run` arguments and the scrubbing unraisable hook (F087 re-check). Nothing is spawned here."""

import gc
import sys
from typing import Any

import pytest

from hc import cli
from hc.cli import run_cmd
from hc.session import run_text as text

FAKE_KEY = "sk-ant-FAKE-notreal-00123456789"
CANARY = "CANARY-unraisable-41"


@pytest.mark.parametrize("argv", [["run"], ["run", "task"], ["run", "--app", "Notes"],
                                  ["run", "a", "b", "--app", "Notes"], ["run", "a", "--app"],
                                  ["run", "a", "--app", "Notes", "--force"],
                                  ["run", "a", "--app="]])  # fmt: skip
def test_bad_arguments_exit_2_with_usage(argv: list[str], capsys: pytest.CaptureFixture[str],
                                         monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(run_cmd, "run_task", _never)
    assert cli.main(argv) == 2
    out, err = capsys.readouterr()
    assert out == "" and err == text.USAGE + "\n"


def test_forms_reach_run_task(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[Any, Any]] = []

    async def fake(args: Any, cfg: Any) -> int:
        seen.append((args, cfg))
        return 0

    monkeypatch.setattr(run_cmd, "run_task", fake)
    monkeypatch.setenv("HC_CLIENT_PATH", "/abs/hc-client")
    assert cli.main(["run", "add bread", "--app", "Notes"]) == 0
    assert cli.main(["run", "--app=com.apple.Notes", "add milk", "--live"]) == 0
    assert [(a.task, a.app, a.live) for a, _ in seen] == [("add bread", "Notes", False),
                                                          ("add milk", "com.apple.Notes", True)]  # fmt: skip
    cfg = seen[0][1]
    assert cfg.settings.provider is None and cfg.settings.model is None  # never set by the CLI or env


def test_version_line_says_rehearsal(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--version"]) == 0
    assert "Rehearsal" in capsys.readouterr().out


def test_unraisable_hook_scrubs_the_dump(capsys: pytest.CaptureFixture[str]) -> None:
    cli.setup_logging()  # the conftest fixture puts the previous hook back afterwards
    assert getattr(sys.unraisablehook, "hc_scrub", False)

    class Holder:
        def __repr__(self) -> str:
            return f"Holder({CANARY})"

        def __del__(self) -> None:
            raise ValueError(f"key {FAKE_KEY}")

    Holder()
    gc.collect()
    err = capsys.readouterr().err
    assert "ValueError" in err and "Exception ignored" in err
    assert FAKE_KEY not in err and CANARY not in err and "[redacted]" in err


async def _never(args: Any, cfg: Any) -> int:
    raise AssertionError("run_task must not run for bad arguments")

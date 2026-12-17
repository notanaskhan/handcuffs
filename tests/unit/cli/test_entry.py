"""Batch A LOW: a Ctrl-C while `hc` is still importing (before any handler is installed) exits 130 with the
usual line, never a raw KeyboardInterrupt traceback. The console script points at the light `hc.entry`."""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from hc import entry
from hc.session import observe_text as text

ROOT = Path(__file__).parents[3]


def test_an_interrupt_while_importing_exits_130_with_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted() -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(entry, "_load", interrupted)
    assert entry.main() == 130
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", text.INTERRUPTED + "\n")


def test_the_entry_line_and_code_are_the_cli_ones() -> None:
    assert (entry.EXIT_INTERRUPTED, entry.INTERRUPTED) == (text.EXIT_INTERRUPTED, text.INTERRUPTED)


def test_the_cli_runs_through_the_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(entry, "_load", lambda: lambda: 4)
    assert entry.main() == 4


def test_the_console_script_is_the_entry() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["scripts"]["hc"] == "hc.entry:main"


def test_the_entry_imports_nothing_heavy_before_main() -> None:
    """Importing `hc.entry` alone must not pull in the CLI (so the try in `main` covers those imports)."""
    probe = "import sys, hc.entry; print(sorted(m for m in sys.modules if m.startswith('hc')))"
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": str(ROOT / "brain"), "PATH": "/usr/bin:/bin"}).stdout  # fmt: skip
    assert out.strip() == "['hc', 'hc.entry']"

"""F159: the bundled brain finds the signed hc-client inside its own .app, and nowhere else."""

import runpy
from pathlib import Path

import pytest

from hc.cli.spawn import bundled_client

SITE = "Contents/Resources/brain/python/lib/python3.14/site-packages/hc/cli/spawn.py"


def test_the_release_layout_names_the_client_in_contents_macos() -> None:
    spawn = Path("/Applications/handcuffs.app") / SITE
    assert bundled_client(spawn) == (Path("/Applications/handcuffs.app/Contents/MacOS/hc-client"),)


@pytest.mark.parametrize(
    "path",
    [
        "/Users/x/repo/brain/hc/cli/spawn.py",  # a checkout
        "/Users/x/repo/.venv/lib/python3.14/site-packages/hc/cli/spawn.py",  # an installed venv
        "/tmp/handcuffs/" + SITE,  # not inside a .app
        "/A.app/Contents/Resources/other/python/lib/python3.14/site-packages/hc/cli/spawn.py",
        "/A.app/Contents/Resources/brain/python/lib/python3.14/vendor/hc/cli/spawn.py",
        "/hc/cli/spawn.py",
    ],
)
def test_any_other_layout_has_no_bundled_client(path: str) -> None:
    assert bundled_client(Path(path)) == ()


def test_python_dash_m_hc_entry_runs_the_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    import hc.cli

    monkeypatch.setattr(hc.cli, "main", lambda: 7)
    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("hc.entry", run_name="__main__")
    assert stopped.value.code == 7

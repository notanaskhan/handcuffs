"""F154 item 10 (docs/sprints/F154.md § 6.5): the setup tests never reach the real home. Their conftest's
temp HOME/TMPDIR fixture is autouse, and no test file names the routing loader's default path or the home
directory (`DEFAULT_PATH` is bound at import from the real home, so a temp HOME can't redirect it).
Fix-it: pass an explicit path (setup_helpers.private_file) instead of DEFAULT_PATH or Path.home()."""

from pathlib import Path

SETUP_TESTS = Path(__file__).resolve().parents[1] / "unit/setup"
BANNED = ("DEFAULT_PATH", "Path.home(", "expanduser", "~/Library", "load_routing()", "load_router(")


def offenders(texts: dict[str, str]) -> list[str]:
    return [f"{name}: {word}" for name, text in texts.items() for word in BANNED if word in text]


def setup_texts() -> dict[str, str]:
    return {
        p.name: p.read_text(encoding="utf-8") for p in SETUP_TESTS.glob("*.py") if p.name != "conftest.py"
    }


def test_setup_tests_never_name_the_real_home_or_default_path() -> None:
    assert setup_texts(), "the F154 setup tests moved; update SETUP_TESTS"
    assert offenders(setup_texts()) == []


def test_the_temp_home_fixture_is_autouse() -> None:
    conftest = (SETUP_TESTS / "conftest.py").read_text(encoding="utf-8")
    assert "@pytest.fixture(autouse=True)\ndef isolated_home(" in conftest
    assert 'setenv("HOME"' in conftest and 'setenv("TMPDIR"' in conftest


def test_a_planted_default_path_is_caught() -> None:
    planted = {"test_planted.py": "from hc.providers.routing_file import DEFAULT_PATH\nread(DEFAULT_PATH)\n"}
    assert offenders(planted) == ["test_planted.py: DEFAULT_PATH"]

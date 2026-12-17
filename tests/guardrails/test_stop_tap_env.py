"""F035 Rev 2 item 4: the client's tap off switch can't reach a real run, and the brain never spawns the
manual check tool."""

from pathlib import Path

from hc.cli.spawn import CLIENT_CANDIDATES, CLIENT_ENV_KEEP, client_env

HC = Path(__file__).parents[2] / "brain/hc"
OFF = "HC_" + "STOP_TAP"  # in pieces, so a scan of tests would not match this file


def test_the_off_switch_is_not_kept_for_the_client() -> None:
    assert OFF not in CLIENT_ENV_KEEP
    assert all(not key.startswith("HC_STOP") for key in CLIENT_ENV_KEEP)


def test_no_brain_source_names_the_off_switch() -> None:
    named = [p.relative_to(HC).as_posix() for p in HC.rglob("*.py") if OFF in p.read_text(encoding="utf-8")]
    assert named == []


def test_the_brain_spawns_only_hc_client() -> None:
    assert CLIENT_CANDIDATES and all(path.name == "hc-client" for path in CLIENT_CANDIDATES)
    assert all("hc-stop-check" not in str(path) for path in CLIENT_CANDIDATES)


def test_an_off_switch_in_the_brains_environment_never_reaches_the_client() -> None:
    env = client_env(5, Path("/tmp/s.sock"), {"HOME": "/Users/x", OFF: "off", "PATH": "/bin"})
    assert OFF not in env

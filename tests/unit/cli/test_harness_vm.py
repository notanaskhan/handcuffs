"""Live harness: `--harness-confirm` parsing and the harness-VM attestation (hc.cli.harness_vm). Offline: the
marker is planted in tmp_path with the test's own uid standing in for root; the real-machine reads are only
checked to refuse here (this Mac is bare metal and has no root-owned marker)."""

import os
from pathlib import Path

import pytest

from hc.cli import harness_vm
from hc.cli.run_cmd import RunArgs, parse_args
from hc.core.proc_path import hypervisor_present

ME = os.getuid()


def plant(
    tmp_path: Path, data: bytes = harness_vm.MARKER_TEXT, mode: int = 0o644, dir_mode: int = 0o755
) -> str:
    folder = tmp_path / "db"
    folder.mkdir()
    path = folder / "handcuffs-harness-vm"
    path.write_bytes(data)
    path.chmod(mode)
    folder.chmod(dir_mode)
    return str(path)


def good(marker: str, **kw: object) -> harness_vm.Probe:
    base: dict[str, object] = {
        "env": {harness_vm.ENV_NAME: "1"},
        "hypervisor": lambda: True,
        "marker": marker,
        "owner_uid": ME,
    }
    base.update(kw)
    return harness_vm.Probe(**base)  # type: ignore[arg-type]


# --- parsing --------------------------------------------------------------------------------------


def test_flag_parses_only_with_live() -> None:
    assert parse_args(["t", "--app", "Notes", "--live", "--harness-confirm"]) == RunArgs(
        "t", "Notes", live=True, harness_confirm=True
    )
    assert parse_args(["--harness-confirm", "--live", "t", "--app=Notes"]) is not None
    assert parse_args(["t", "--app", "Notes", "--harness-confirm"]) is None  # never without --live
    assert parse_args(["t", "--app", "Notes", "--live", "--harness-confirm", "--harness-confirm"]) is None
    assert parse_args(["t", "--app", "Notes", "--live", "--harness-confirm=1"]) is None
    default = parse_args(["t", "--app", "Notes", "--live"])
    assert default is not None and default.harness_confirm is False


# --- attestation ----------------------------------------------------------------------------------


def test_all_three_hold(tmp_path: Path) -> None:
    assert harness_vm.attested(good(plant(tmp_path))) is True


@pytest.mark.parametrize(
    "env",
    [
        {},
        {harness_vm.ENV_NAME: "0"},
        {harness_vm.ENV_NAME: "true"},
        {harness_vm.ENV_NAME: " 1"},
        {harness_vm.ENV_NAME: "1\n"},
    ],
)
def test_env_must_be_exactly_1(tmp_path: Path, env: dict[str, str]) -> None:
    assert harness_vm.attested(good(plant(tmp_path), env=env)) is False


@pytest.mark.parametrize("hv", [False, None])
def test_hypervisor_must_say_guest(tmp_path: Path, hv: bool | None) -> None:
    assert harness_vm.attested(good(plant(tmp_path), hypervisor=lambda: hv)) is False


def test_hypervisor_read_that_raises_refuses(tmp_path: Path) -> None:
    def boom() -> bool:
        raise RuntimeError("x")

    assert harness_vm.attested(good(plant(tmp_path), hypervisor=boom)) is False


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"handcuffs live harness vm",
        b"handcuffs live harness vm\n\n",
        b"x" * 300,
        b"HANDCUFFS LIVE HARNESS VM\n",
    ],
)
def test_marker_text_must_match_exactly(tmp_path: Path, data: bytes) -> None:
    assert harness_vm.attested(good(plant(tmp_path, data))) is False


@pytest.mark.parametrize("mode", [0o664, 0o666, 0o646])
def test_marker_writable_by_others_refuses(tmp_path: Path, mode: int) -> None:
    assert harness_vm.attested(good(plant(tmp_path, mode=mode))) is False


@pytest.mark.parametrize("dir_mode", [0o775, 0o777, 0o757])
def test_marker_folder_writable_by_others_refuses(tmp_path: Path, dir_mode: int) -> None:
    marker = plant(tmp_path, dir_mode=dir_mode)
    try:
        assert harness_vm.attested(good(marker)) is False
    finally:
        os.chmod(os.path.dirname(marker), 0o755)


def test_marker_owned_by_someone_else_refuses(tmp_path: Path) -> None:
    assert harness_vm.attested(good(plant(tmp_path), owner_uid=0)) is False  # tmp files are ours, not root's


def test_marker_symlink_or_folder_refuses(tmp_path: Path) -> None:
    real = plant(tmp_path)
    link = tmp_path / "db" / "link"
    os.chmod(tmp_path / "db", 0o755)
    link.symlink_to(real)
    assert harness_vm.attested(good(str(link))) is False
    folder = tmp_path / "db" / "dir"
    folder.mkdir()
    assert harness_vm.attested(good(str(folder))) is False
    assert harness_vm.attested(good(str(tmp_path / "db" / "absent"))) is False


def test_default_probe_reads_root_and_the_real_marker() -> None:
    probe = harness_vm.Probe()
    assert (probe.owner_uid, probe.marker) == (0, harness_vm.MARKER) and probe.env is os.environ


def test_this_machine_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real reads on the dev Mac: bare metal, no marker, so refused even with the env var."""
    monkeypatch.setenv(harness_vm.ENV_NAME, "1")
    assert hypervisor_present() in (False, True)  # an exact kernel answer (False on bare metal)
    if hypervisor_present() is False or not os.path.exists(harness_vm.MARKER):
        assert harness_vm.attested() is False

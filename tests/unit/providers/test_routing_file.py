"""F088 rev 2 item 2-4: the routing file is opened once with O_NOFOLLOW, checked with fstat on that
descriptor, and refused unless it is a small, regular, user-owned file that nobody else can write."""

import os
import stat
import subprocess
from pathlib import Path

import pytest

from hc.providers.fs_acl import has_extended_acl
from hc.providers.routing import DEFAULT_PATH, FileAccess, RoutingError, load_routing
from unit.providers.routing_helpers import (
    CLOUD_PLANNER_LOCAL_DECISIONS,
    FAKE_KEY,
    FakeStat,
    assert_no_values,
    load,
    with_dir_uid,
    with_uid,
    write,
)


def test_default_path_is_the_app_support_file() -> None:
    assert Path.home() / "Library/Application Support/handcuffs/routing.toml" == DEFAULT_PATH


def test_good_file_loads(tmp_path: Path) -> None:
    config = load(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    planner = config.route("planner")
    assert planner is not None and planner.provider_name == "anthropic"


def test_missing_file_names_the_file_to_create(tmp_path: Path) -> None:
    with pytest.raises(RoutingError) as info:
        load_routing(tmp_path / "routing.toml")
    assert str(info.value) == (
        "no routing config: create ~/Library/Application Support/handcuffs/routing.toml with a [planner] job"
    )
    assert_no_values(info.value)


@pytest.mark.parametrize("mode", [0o620, 0o602, 0o666, 0o622])
def test_group_or_world_writable_file_refused(tmp_path: Path, mode: int) -> None:
    with pytest.raises(RoutingError, match="group- or world-writable"):
        load_routing(write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS, mode))


@pytest.mark.parametrize("mode", [0o400, 0o600, 0o644, 0o640])
def test_owner_only_writable_modes_accepted(tmp_path: Path, mode: int) -> None:
    config = load_routing(write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS, mode))
    assert config.route("planner") is not None


@pytest.mark.parametrize("mode", [0o770, 0o707, 0o777])
def test_writable_parent_folder_refused(tmp_path: Path, mode: int) -> None:
    folder = tmp_path / "handcuffs"
    folder.mkdir()
    path = write(folder, CLOUD_PLANNER_LOCAL_DECISIONS)
    folder.chmod(mode)
    try:
        with pytest.raises(RoutingError, match="folder must not be group- or world-writable"):
            load_routing(path)
    finally:
        folder.chmod(0o700)


def test_file_owned_by_someone_else_refused(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    with pytest.raises(RoutingError, match="must be owned by you"):
        load_routing(path, access=with_uid(os.getuid() + 1))


def test_uid_provider_is_used(tmp_path: Path) -> None:
    """The owner check compares against the injected uid, not os.getuid()."""
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    other = FileAccess(uid=lambda: os.getuid() + 7)
    with pytest.raises(RoutingError, match="must be owned by you"):
        load_routing(path, access=other)


def test_folder_stat_goes_through_the_provider_on_a_directory_descriptor(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    kinds: list[bool] = []

    def dir_fstat(fd: int) -> FakeStat:
        kinds.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        return FakeStat(stat.S_IFDIR | 0o777, os.getuid(), 0)

    with pytest.raises(RoutingError, match="folder"):
        load_routing(path, access=FileAccess(dir_fstat=dir_fstat))
    assert kinds == [True]


def test_folder_owned_by_someone_else_refused(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    with pytest.raises(RoutingError, match="folder must be owned by you"):
        load_routing(path, access=with_dir_uid(os.getuid() + 1))


def test_symlinked_folder_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    write(real, CLOUD_PLANNER_LOCAL_DECISIONS)
    link = tmp_path / "handcuffs"
    link.symlink_to(real)
    with pytest.raises(RoutingError, match="folder must not be a symlink"):
        load_routing(link / "routing.toml")


def test_missing_folder_is_no_config(tmp_path: Path) -> None:
    with pytest.raises(RoutingError, match="no routing config"):
        load_routing(tmp_path / "nope" / "routing.toml")


def _add_acl(path: Path) -> None:
    done = subprocess.run(["/bin/chmod", "+a", "everyone allow write", str(path)], capture_output=True)
    if done.returncode != 0:
        pytest.skip("chmod +a is unavailable here")


def test_file_with_extended_acl_refused(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    _add_acl(path)
    with pytest.raises(RoutingError, match="routing config must not have an access control list"):
        load_routing(path)


def test_folder_with_extended_acl_refused(tmp_path: Path) -> None:
    folder = tmp_path / "handcuffs"
    folder.mkdir(mode=0o700)
    path = write(folder, CLOUD_PLANNER_LOCAL_DECISIONS)
    _add_acl(folder)
    with pytest.raises(RoutingError, match="folder must not have an access control list"):
        load_routing(path)


def test_acl_check_uses_the_descriptors(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    seen: list[bool] = []

    def has_acl(fd: int) -> bool | None:
        seen.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        return False

    load_routing(path, access=FileAccess(has_acl=has_acl))
    assert seen == [True, False]  # folder first, then the file


def test_unverifiable_acl_refused(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    with pytest.raises(RoutingError, match="access control list could not be checked"):
        load_routing(path, access=FileAccess(has_acl=lambda fd: None))


def test_real_acl_check_on_plain_files(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    for target in (path, tmp_path):
        fd = os.open(target, os.O_RDONLY)
        try:
            assert has_extended_acl(fd) is False
        finally:
            os.close(fd)


def test_symlink_refused(tmp_path: Path) -> None:
    real = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS, name="real.toml")
    link = tmp_path / "routing.toml"
    link.symlink_to(real)
    with pytest.raises(RoutingError, match="symlink"):
        load_routing(link)


def test_fifo_refused_without_blocking(tmp_path: Path) -> None:
    fifo = tmp_path / "routing.toml"
    os.mkfifo(fifo, 0o600)
    with pytest.raises(RoutingError, match="regular file"):
        load_routing(fifo)


def test_directory_refused(tmp_path: Path) -> None:
    folder = tmp_path / "routing.toml"
    folder.mkdir(mode=0o700)
    with pytest.raises(RoutingError):
        load_routing(folder)


def test_over_64_kib_refused(tmp_path: Path) -> None:
    text = CLOUD_PLANNER_LOCAL_DECISIONS + "#" * (64 * 1024)
    with pytest.raises(RoutingError, match="64 KiB"):
        load(tmp_path, text)


def test_exactly_64_kib_accepted(tmp_path: Path) -> None:
    head = CLOUD_PLANNER_LOCAL_DECISIONS + "#"
    text = head + "x" * (64 * 1024 - len(head.encode()))
    assert len(text.encode()) == 64 * 1024
    assert load(tmp_path, text).route("planner") is not None


def test_size_checked_by_fstat(tmp_path: Path) -> None:
    def fstat(fd: int) -> FakeStat:
        real = os.fstat(fd)
        return FakeStat(real.st_mode, real.st_uid, 64 * 1024 + 1)

    with pytest.raises(RoutingError, match="64 KiB"):
        load(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS, FileAccess(fstat=fstat))


def test_not_utf8_refused(tmp_path: Path) -> None:
    with pytest.raises(RoutingError, match="UTF-8") as info:
        load(tmp_path, b'[planner]\nprovider = "\xff\xfe"\n')
    assert_no_values(info.value)


def test_bad_toml_never_echoes_content(tmp_path: Path) -> None:
    text = f'[planner]\nprovider = "anthropic"\nmodel = {FAKE_KEY}\n'
    with pytest.raises(RoutingError, match="not valid TOML") as info:
        load(tmp_path, text)
    assert_no_values(info.value, FAKE_KEY, "sk-")
    assert "line" not in str(info.value) and "column" not in str(info.value)


def test_read_once_later_edits_change_nothing(tmp_path: Path) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    config = load_routing(path)
    path.write_text('[planner]\nprovider = "openai"\nmodel = "other-model"\n', encoding="utf-8")
    planner = config.route("planner")
    assert planner is not None
    assert planner.provider_name == "anthropic" and planner.model == "fake-claude-model"
    path.unlink()
    decisions = config.route("decisions")
    assert decisions is not None and decisions.provider_name == "ollama"


def test_read_once_opens_folder_then_file_by_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    opened: list[tuple[object, int, object]] = []
    real_open = os.open

    def counting_open(p: object, flags: int, *args: int, dir_fd: int | None = None) -> int:
        opened.append((p, flags, dir_fd))
        return real_open(p, flags, *args, dir_fd=dir_fd)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", counting_open)
    load_routing(path)
    assert len(opened) == 2
    (folder, folder_flags, no_dir), (name, file_flags, dir_fd) = opened
    assert Path(str(folder)) == tmp_path and no_dir is None
    assert folder_flags & os.O_DIRECTORY and folder_flags & os.O_NOFOLLOW
    assert name == "routing.toml" and isinstance(dir_fd, int)
    assert file_flags & os.O_NOFOLLOW and not file_flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)

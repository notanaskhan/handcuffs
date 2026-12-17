"""F108 storage: checked reads, atomic 0600 writes in a 0700 folder, refusals, `load_all`, `delete`.
Only tmp folders are used; `DEFAULT_DIR` is never touched."""

import dataclasses
import os
import stat
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

import hc.agents.store as store_module
from hc.agents import ProfileError, ProfileStore, parse_profile, to_json
from hc.agents.store import DEFAULT_DIR, MAX_PROFILES
from hc.core import owned_file
from hc.core.owned_file import FileAccess
from unit.agents.support import AID, full

PROFILE = parse_profile(full(), file_id=AID)


def _store(tmp_path: Path, **access: Any) -> ProfileStore:
    return ProfileStore(tmp_path / "agents", FileAccess(**access) if access else None)


def _temps(folder: Path) -> list[str]:
    return [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]


def test_default_dir_is_app_support_agents() -> None:
    expected = Path.home() / "Library/Application Support/handcuffs/agents"
    assert expected == DEFAULT_DIR


def test_round_trip_with_private_modes_and_no_temp_left(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.save(PROFILE)
    folder = tmp_path / "agents"
    path = folder / f"{AID}.json"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_bytes() == to_json(PROFILE)
    assert store.load(AID) == PROFILE
    assert _temps(folder) == []


def test_missing_parent_is_created_private(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "handcuffs" / "agents")
    store.save(PROFILE)
    assert stat.S_IMODE((tmp_path / "handcuffs").stat().st_mode) == 0o700


def test_save_replaces_and_keeps_one_file(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.save(PROFILE)
    store.save(dataclasses.replace(PROFILE, name="Bea"))
    assert store.load(AID).name == "Bea"
    assert sorted(p.name for p in (tmp_path / "agents").iterdir()) == [f"{AID}.json"]


@pytest.mark.parametrize("fail", ["write", "fsync"])
def test_failure_mid_write_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail: str
) -> None:
    store = _store(tmp_path)
    store.save(PROFILE)
    path = tmp_path / "agents" / f"{AID}.json"
    old = path.read_bytes()
    real = getattr(os, fail)

    def boom(fd: int, *args: Any) -> Any:
        if stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(5, "boom")
        return real(fd, *args)

    monkeypatch.setattr(os, fail, boom)
    with pytest.raises(ProfileError) as info:
        store.save(dataclasses.replace(PROFILE, name="Bea"))
    assert str(info.value) == "agent profile could not be saved"
    assert info.value.__cause__ is None and info.value.__context__ is None
    monkeypatch.undo()
    assert path.read_bytes() == old and _temps(tmp_path / "agents") == []


def test_failure_at_rename_keeps_the_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(tmp_path)
    store.save(PROFILE)
    path = tmp_path / "agents" / f"{AID}.json"
    old = path.read_bytes()

    def boom(*args: Any, **kw: Any) -> None:
        raise OSError(18, "boom")

    monkeypatch.setattr(os, "rename", boom)
    with pytest.raises(ProfileError, match=r"^agent profile could not be saved$"):
        store.save(dataclasses.replace(PROFILE, name="Bea"))
    monkeypatch.undo()
    assert path.read_bytes() == old and _temps(tmp_path / "agents") == []


def test_folder_fsync_failure_after_rename_keeps_the_new_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    store.save(PROFILE)
    path = tmp_path / "agents" / f"{AID}.json"
    new = dataclasses.replace(PROFILE, name="Bea")
    real = os.fsync

    def folder_boom(fd: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(5, "boom")
        real(fd)

    monkeypatch.setattr(os, "fsync", folder_boom)
    with pytest.raises(ProfileError) as info:
        store.save(new)
    assert str(info.value) == "agent profile saved but not confirmed on disk"
    monkeypatch.undo()
    assert path.read_bytes() == to_json(new) and _temps(tmp_path / "agents") == []


def _saved(tmp_path: Path) -> tuple[ProfileStore, Path]:
    store = _store(tmp_path)
    store.save(PROFILE)
    return store, tmp_path / "agents" / f"{AID}.json"


def _load_refused(store: ProfileStore, message: str) -> None:
    with pytest.raises(ProfileError) as info:
        store.load(AID)
    assert str(info.value) == message
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_missing_profile(tmp_path: Path) -> None:
    store = _store(tmp_path)
    (tmp_path / "agents").mkdir(mode=0o700)
    _load_refused(store, "agent profile not found")


def test_symlinked_file_refused(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    real = tmp_path / "real.json"
    real.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(real)
    _load_refused(store, "agent profile must not be a symlink")


def test_symlinked_folder_refused(tmp_path: Path) -> None:
    _store(tmp_path).save(PROFILE)
    (tmp_path / "agents").rename(tmp_path / "elsewhere")
    (tmp_path / "agents").symlink_to(tmp_path / "elsewhere")
    _load_refused(_store(tmp_path), "agent profiles folder must not be a symlink")


def test_fifo_refused_without_hanging(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    path.unlink()
    os.mkfifo(path, 0o600)
    errors: list[str] = []
    worker = threading.Thread(target=lambda: errors.append(_message(store)), daemon=True)
    worker.start()
    worker.join(1.0)
    assert not worker.is_alive()
    assert errors == ["agent profile must be a regular file"]


def _message(store: ProfileStore) -> str:
    try:
        store.load(AID)
    except ProfileError as err:
        return str(err)
    return "loaded"


@pytest.mark.parametrize("mode", [0o620, 0o602, 0o666])
def test_group_or_world_writable_file_refused(tmp_path: Path, mode: int) -> None:
    store, path = _saved(tmp_path)
    os.chmod(path, mode)
    _load_refused(store, "agent profile must not be group- or world-writable")


@pytest.mark.parametrize("mode", [0o770, 0o707])
def test_writable_folder_refused(tmp_path: Path, mode: int) -> None:
    store, _ = _saved(tmp_path)
    os.chmod(tmp_path / "agents", mode)
    _load_refused(store, "agent profiles folder must not be group- or world-writable")
    with pytest.raises(ProfileError, match=r"^agent profiles folder must not be group- or world-writable$"):
        store.save(PROFILE)


def test_other_owner_refused(tmp_path: Path) -> None:
    _saved(tmp_path)
    real = os.fstat

    def other(fd: int) -> os.stat_result:
        info = real(fd)
        values = list(info)
        values[stat.ST_UID] = info.st_uid + 1
        return os.stat_result(values)

    _load_refused(_store(tmp_path, fstat=other), "agent profile must be owned by you")
    _load_refused(_store(tmp_path, dir_fstat=other), "agent profiles folder must be owned by you")


@pytest.mark.parametrize(
    ("acl", "message"),
    [(True, "must not have an access control list"), (None, "access control list could not be checked")],
)
def test_acl_present_or_unknown_refused(tmp_path: Path, acl: bool | None, message: str) -> None:
    _saved(tmp_path)
    _load_refused(_store(tmp_path, has_acl=lambda fd: acl), f"agent profiles folder {message}")


def test_real_acl_on_the_file_refused(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    subprocess.run(["/bin/chmod", "+a", "everyone allow write", str(path)], check=True)
    _load_refused(store, "agent profile must not have an access control list")


def test_over_64_kib_refused(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    path.write_bytes(b" " * (64 * 1024 + 1))
    _load_refused(store, "agent profile is larger than 64 KiB")


@pytest.mark.parametrize("planted", ["file", "symlink"])
def test_planted_temp_name_is_refused_and_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, planted: str
) -> None:
    """O_EXCL (evaluator, F108): a file already at the temp name is never opened, written, renamed or
    removed; save refuses with the fixed message."""
    store, path = _saved(tmp_path)
    old = path.read_bytes()
    monkeypatch.setattr(owned_file.secrets, "token_hex", lambda n: "00112233aabbccdd")
    temp = tmp_path / "agents" / f".{AID}.00112233aabbccdd.tmp"
    victim = tmp_path / "victim"
    victim.write_bytes(b"keep")
    if planted == "file":
        temp.write_bytes(b"planted")
        os.chmod(temp, 0o600)
    else:
        temp.symlink_to(victim)
    with pytest.raises(ProfileError) as info:
        store.save(dataclasses.replace(PROFILE, name="Bea"))
    assert str(info.value) == "agent profile could not be saved"
    assert info.value.__cause__ is None and info.value.__context__ is None
    if planted == "file":
        assert temp.read_bytes() == b"planted"
    else:
        assert temp.is_symlink()
    assert victim.read_bytes() == b"keep" and path.read_bytes() == old


def test_planted_symlink_at_destination_is_not_replaced(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.save(dataclasses.replace(PROFILE, id="agt_other"))
    target = tmp_path / "victim"
    target.write_bytes(b"keep")
    (tmp_path / "agents" / f"{AID}.json").symlink_to(target)
    with pytest.raises(ProfileError, match=r"^agent profile could not be saved$"):
        store.save(PROFILE)
    assert target.read_bytes() == b"keep"
    assert (tmp_path / "agents" / f"{AID}.json").is_symlink()
    assert _temps(tmp_path / "agents") == []


def test_invalid_content_is_a_schema_error(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    path.write_bytes(b'{"schema": 2, "id": "agt_ada", "name": "Ada", "extra": 1}')
    _load_refused(store, "agent profile: unknown field")


def test_id_mismatch_with_file_name(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    path.rename(path.with_name("agt_bob.json"))
    with pytest.raises(ProfileError, match=r"^agent profile id: does not match the file name$"):
        store.load("agt_bob")


# --- load_all and delete ---------------------------------------------------------------------------------


def test_load_all_of_a_missing_folder_is_empty(tmp_path: Path) -> None:
    assert _store(tmp_path).load_all() == ()


def test_load_all_ignores_temp_and_other_names(tmp_path: Path) -> None:
    store, _ = _saved(tmp_path)
    folder = tmp_path / "agents"
    for name in (".agt_ada.0011.tmp", "notes.txt", "agt_x.json.bak", "AGT_x.json"):
        (folder / name).write_bytes(b"junk")
    assert store.load_all() == (PROFILE,)


def test_load_all_sorted_by_id(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for aid in ("agt_c", "agt_a", "agt_b"):
        store.save(dataclasses.replace(PROFILE, id=aid))
    assert [p.id for p in store.load_all()] == ["agt_a", "agt_b", "agt_c"]


def test_load_all_refuses_too_many(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for i in range(MAX_PROFILES + 1):
        store.save(dataclasses.replace(PROFILE, id=f"agt_{i}"))
    with pytest.raises(ProfileError, match=r"^agent profiles: more than 16 profiles$"):
        store.load_all()


def test_load_all_refuses_ids_colliding_by_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """APFS is case-insensitive by default, so the two names are planted through the folder listing."""
    store, _ = _saved(tmp_path)
    monkeypatch.setattr(store_module, "list_names", lambda fd: [f"{AID}.json", "agt_ADA.json"])
    with pytest.raises(ProfileError, match=r"^agent profiles: two profile ids differ only by case$"):
        store.load_all()


def test_load_all_fails_whole_on_one_bad_file(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.save(PROFILE)
    store.save(dataclasses.replace(PROFILE, id="agt_bob"))
    (tmp_path / "agents" / "agt_bob.json").write_bytes(b"{")
    with pytest.raises(ProfileError, match=r"^agent profile: not valid JSON$"):
        store.load_all()


def test_delete(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    store.delete(AID)
    assert not path.exists()
    with pytest.raises(ProfileError, match=r"^agent profile not found$"):
        store.delete(AID)


@pytest.mark.parametrize("bad", ["../x", "agt_../x", "agt_a/b", "x", ""])
def test_ids_outside_the_pattern_are_refused(tmp_path: Path, bad: str) -> None:
    store, _ = _saved(tmp_path)
    for call in (store.delete, store.load):
        with pytest.raises(ProfileError, match=r"^agent profile id: bad format$"):
            call(bad)


def test_delete_refuses_a_symlink(tmp_path: Path) -> None:
    store, path = _saved(tmp_path)
    target = tmp_path / "victim"
    target.write_bytes(b"keep")
    path.unlink()
    path.symlink_to(target)
    with pytest.raises(ProfileError, match=r"^agent profile must be a regular file$"):
        store.delete(AID)
    assert target.read_bytes() == b"keep"

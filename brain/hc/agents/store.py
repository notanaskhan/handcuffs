"""Agent profiles on disk (F108): `~/Library/Application Support/handcuffs/agents/<id>.json`, one per agent.

Reads and writes go through `core.owned_file` with this module's wording: the folder is ours, 0700 when we
make it, never group- or world-writable and without an ACL; files are regular, ours, at most 64 KiB, opened
without following links or blocking, and replaced atomically (temp file, fsync, renameat, folder fsync).
`save` validates by serialising and re-parsing before anything is written, so an invalid or secret-bearing
profile never reaches disk. Loading never rewrites a file (schema 1 is migrated in memory only).

`load_all` reads only names `agt_….json` (temp files and anything else are ignored), refuses more than
`MAX_PROFILES` and ids that differ only by case (APFS is case-insensitive by default), and fails as a whole
on any bad file: a profile is never skipped silently. Concurrent writers: the last rename wins (one editor
process, F109). Nothing here is wired into `hc run` (F108 scope).
"""

import contextlib
import os
import re
import stat
from pathlib import Path

from hc.agents import errors as e
from hc.agents import limits as lim
from hc.agents.jsonio import loads
from hc.agents.profile import Profile
from hc.agents.schema import parse_profile, to_json
from hc.core.owned_file import (
    FileAccess,
    Wording,
    ensure_folder,
    list_names,
    open_folder,
    read_in,
    write_atomic,
)

__all__ = ["DEFAULT_DIR", "MAX_BYTES", "MAX_PROFILES", "ProfileStore"]

DEFAULT_DIR = Path.home() / "Library/Application Support/handcuffs/agents"
MAX_BYTES = 64 * 1024
MAX_PROFILES = 16
FILE_NAME = re.compile(r"(agt_[A-Za-z0-9_-]{1,64})\.json")
NOT_FOUND = "agent profile not found"
NOT_REGULAR = "agent profile must be a regular file"
TOO_MANY = f"agent profiles: more than {MAX_PROFILES} profiles"
CASE_CLASH = "agent profiles: two profile ids differ only by case"
WORDING = Wording(
    file="agent profile",
    folder="agent profiles folder",
    missing=NOT_FOUND,
    symlink="agent profile must not be a symlink",
    folder_symlink="agent profiles folder must not be a symlink",
    unreadable="agent profile could not be read",
    not_regular=NOT_REGULAR,
    too_large="agent profile is larger than 64 KiB",
    unwritable="agent profile could not be saved",
    unsynced="agent profile saved but not confirmed on disk",
)


def _check_id(profile_id: object) -> str:
    if type(profile_id) is not str or not lim.ID.fullmatch(profile_id):
        raise e.fail("id", e.FORMAT)
    return profile_id


class ProfileStore:
    def __init__(self, folder: Path = DEFAULT_DIR, access: FileAccess | None = None) -> None:
        self.folder = folder
        self.access = access or FileAccess()

    def load(self, profile_id: str) -> Profile:
        name = _check_id(profile_id) + ".json"
        folder = open_folder(self.folder, self.access, WORDING, e.ProfileError)
        try:
            return self._read(folder, name, profile_id)
        finally:
            os.close(folder)

    def load_all(self) -> tuple[Profile, ...]:
        if not os.path.lexists(self.folder):
            return ()
        folder = open_folder(self.folder, self.access, WORDING, e.ProfileError)
        try:
            names = list_names(folder)
            if names is None:
                raise e.ProfileError(WORDING.unreadable)
            ids = sorted(m.group(1) for m in map(FILE_NAME.fullmatch, names) if m)
            if len(ids) > MAX_PROFILES:
                raise e.ProfileError(TOO_MANY)
            if len({i.casefold() for i in ids}) != len(ids):
                raise e.ProfileError(CASE_CLASH)
            return tuple(self._read(folder, f"{i}.json", i) for i in ids)
        finally:
            os.close(folder)

    def save(self, profile: Profile) -> None:
        _check_id(str(profile.id))
        data = to_json(profile)
        parse_profile(loads(data), file_id=str(profile.id))  # validate before anything is written
        folder = ensure_folder(self.folder, self.access, WORDING, e.ProfileError)
        try:
            write_atomic(folder, f"{profile.id}.json", data, self.access, WORDING, e.ProfileError)
        finally:
            os.close(folder)

    def delete(self, profile_id: str) -> None:
        name = _check_id(profile_id) + ".json"
        folder = open_folder(self.folder, self.access, WORDING, e.ProfileError)
        try:
            problem = self._unlink(folder, name)
        finally:
            os.close(folder)
        if problem:
            raise e.ProfileError(problem)

    def _read(self, folder: int, name: str, profile_id: str) -> Profile:
        raw = read_in(folder, name, self.access, WORDING, e.ProfileError, MAX_BYTES)
        return parse_profile(loads(raw), file_id=profile_id)

    def _unlink(self, folder: int, name: str) -> str:
        try:
            info = os.stat(name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return NOT_FOUND
        except OSError:
            return WORDING.unreadable
        if not stat.S_ISREG(info.st_mode) or info.st_uid != self.access.uid():
            return NOT_REGULAR
        removed = False
        with contextlib.suppress(OSError):
            os.unlink(name, dir_fd=folder)
            removed = True
        if not removed:
            return "agent profile could not be deleted"
        with contextlib.suppress(OSError):
            os.fsync(folder)
        return ""

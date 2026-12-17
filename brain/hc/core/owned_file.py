"""Small config files only we can write: checked reads and atomic writes (F088 rev 2, F108 Rev 2 item 5).

Reads: the folder is opened with `O_DIRECTORY | O_NOFOLLOW` and checked through that descriptor (owned by
our uid, not group- or world-writable, no extended ACL). Each file is opened by name relative to the folder
descriptor (`dir_fd`) with `O_NOFOLLOW` (a symlink is refused) and `O_NONBLOCK` (a FIFO can't stall), and
checked with `fstat` on that same descriptor: a regular file of at most `max_bytes`, owned by our uid, not
group- or world-writable, no ACL (`core.fs_acl`; "can't tell" is refused). Bytes come from the descriptor;
nothing reads the path again. Ancestors above the folder are not checked.

Writes (`write_atomic`): a temp file `.<stem>.<hex>.tmp` made with `O_CREAT | O_EXCL | O_NOFOLLOW`, mode
0600, written in full and fsynced; a destination that exists but isn't a regular file we own (a planted
symlink, say) is refused; then `os.rename` with `src_dir_fd`/`dst_dir_fd` (renameat(2): an atomic replace
on one volume) and an fsync of the folder. Any failure before the rename removes the temp file and leaves
the old file as it was. If only the folder fsync fails, the new file stays in place and `wording.unsynced`
is raised (F108 Rev 2 item 6).

Every message comes from the caller's `Wording`, raised as the caller's exception class, so the routing
file keeps its exact `routing config …` strings and agent profiles say `agent profile …`. Each is raised
outside any `except` block, so no `__cause__`/`__context__` carries an OS or library error. Docs checked
2026-12-17: https://docs.python.org/3.14/library/os.html (#os.open, #os.fstat, #os.rename,
#os.fsync, #os.supports_dir_fd; `os.rename in os.supports_dir_fd` is True on macOS 27.2).
"""

import contextlib
import errno
import os
import secrets
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from hc.core.fs_acl import has_extended_acl

__all__ = [
    "FileAccess",
    "StatLike",
    "Wording",
    "ensure_folder",
    "list_names",
    "open_folder",
    "read_in",
    "write_atomic",
]

READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
TEMP_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
OTHERS_WRITE = stat.S_IWGRP | stat.S_IWOTH
PRIVATE_FILE = 0o600
PRIVATE_DIR = 0o700


class StatLike(Protocol):
    @property
    def st_mode(self) -> int: ...

    @property
    def st_uid(self) -> int: ...

    @property
    def st_size(self) -> int: ...


@dataclass(frozen=True, slots=True)
class FileAccess:
    """The stat, uid and ACL calls the checks use, each on an open descriptor; tests inject fakes."""

    fstat: Callable[[int], StatLike] = os.fstat  # the file's descriptor
    dir_fstat: Callable[[int], StatLike] = os.fstat  # the folder's descriptor
    uid: Callable[[], int] = os.getuid
    has_acl: Callable[[int], bool | None] = has_extended_acl  # None: couldn't tell, so refused


@dataclass(frozen=True, slots=True, kw_only=True)
class Wording:
    """The caller's fixed messages. `file` and `folder` prefix the owner, mode and ACL messages."""

    file: str
    folder: str
    missing: str
    symlink: str
    folder_symlink: str
    unreadable: str
    not_regular: str
    too_large: str
    unwritable: str = ""
    unsynced: str = ""


type Raise = Callable[[str], Exception]


def open_folder(
    path: Path | str, access: FileAccess, wording: Wording, error: Raise, *, dir_fd: int | None = None
) -> int:
    """An open, checked descriptor of the folder `path` (relative to `dir_fd` when given); the caller
    closes it."""
    fd = _open(path, DIR_FLAGS, dir_fd, wording.folder_symlink, wording, error)
    try:
        _check(fd, access.dir_fstat, access, wording.folder, wording, error, regular=False)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_in(
    folder: int, name: str, access: FileAccess, wording: Wording, error: Raise, max_bytes: int
) -> bytes:
    """The bytes of `name` in the open `folder`, after every file check passes."""
    fd = _open(name, READ_FLAGS, folder, wording.symlink, wording, error)
    try:
        info = _check(fd, access.fstat, access, wording.file, wording, error, regular=True)
        if info.st_size > max_bytes:
            raise error(wording.too_large)
        raw = _read_all(fd, max_bytes)
    finally:
        os.close(fd)
    if raw is None:
        raise error(wording.unreadable)
    if len(raw) > max_bytes:  # grew after fstat
        raise error(wording.too_large)
    return raw


def list_names(folder: int) -> list[str] | None:
    """The entry names of the open folder, or None when it can't be listed."""
    try:
        return os.listdir(folder)
    except OSError:
        return None


def ensure_folder(path: Path, access: FileAccess, wording: Wording, error: Raise) -> int:
    """Open `path` as `open_folder` does, creating it (and a missing parent) with mode 0700 first. Any
    mkdir or fchmod failure other than "exists" is `wording.unwritable` (F108 security review)."""
    made = failed = False
    try:
        os.mkdir(path.parent, PRIVATE_DIR)
    except FileExistsError, FileNotFoundError:
        pass
    except OSError:
        failed = True
    try:
        os.mkdir(path, PRIVATE_DIR)
        made = True
    except FileExistsError:
        pass
    except OSError:
        failed = True
    if failed:
        raise error(wording.unwritable)  # outside the except blocks: no OSError (or path) is chained
    fd = open_folder(path, access, wording, error)
    if made:
        try:
            os.fchmod(fd, PRIVATE_DIR)
        except OSError:
            failed = True
    if failed:
        os.close(fd)
        raise error(wording.unwritable)
    return fd


def write_atomic(
    folder: int, name: str, data: bytes, access: FileAccess, wording: Wording, error: Raise
) -> None:
    """Replace `name` in the open, checked `folder` with `data`, all or nothing."""
    temp = f".{name.rsplit('.', 1)[0]}.{secrets.token_hex(8)}.tmp"
    if not _destination_ok(folder, name, access):
        raise error(wording.unwritable)
    written = _write_temp(folder, temp, data)
    if written is None:  # the name was taken (O_EXCL): never ours to write or remove
        raise error(wording.unwritable)
    if not written:
        _unlink(folder, temp)
        raise error(wording.unwritable)
    renamed = False
    with contextlib.suppress(OSError):
        os.rename(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
        renamed = True
    if not renamed:
        _unlink(folder, temp)
        raise error(wording.unwritable)
    synced = False
    with contextlib.suppress(OSError):
        os.fsync(folder)
        synced = True
    if not synced:
        raise error(wording.unsynced)


def _destination_ok(folder: int, name: str, access: FileAccess) -> bool:
    try:
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_uid == access.uid()


def _write_temp(folder: int, temp: str, data: bytes) -> bool | None:
    """True when written and fsynced; False when we created it but writing failed (the caller removes it);
    None when it couldn't be created, e.g. the name already exists: then it isn't ours and stays as it is."""
    try:
        fd = os.open(temp, TEMP_FLAGS, PRIVATE_FILE, dir_fd=folder)
    except OSError:
        return None
    try:
        os.fchmod(fd, PRIVATE_FILE)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view) :]
        os.fsync(fd)
    except OSError:
        return False
    finally:
        os.close(fd)
    return True


def _unlink(folder: int, name: str) -> None:
    with contextlib.suppress(OSError):
        os.unlink(name, dir_fd=folder)


def _open(
    path: Path | str, flags: int, dir_fd: int | None, symlink: str, wording: Wording, error: Raise
) -> int:
    fd: int | None = None
    code = 0
    try:
        fd = os.open(path, flags, dir_fd=dir_fd)
    except OSError as err:
        code = err.errno or -1
    if fd is None:
        problem = {errno.ENOENT: wording.missing, errno.ELOOP: symlink, errno.ENOTDIR: symlink}.get(
            code, wording.unreadable
        )
        raise error(problem)
    return fd


def _check(fd: int, fstat: Callable[[int], StatLike], access: FileAccess, what: str, wording: Wording,
           error: Raise, *, regular: bool) -> StatLike:  # fmt: skip
    """Owner, mode and ACL checks shared by the folder and the file."""
    info = fstat(fd)
    if regular and not stat.S_ISREG(info.st_mode):
        raise error(wording.not_regular)
    if info.st_uid != access.uid():
        raise error(f"{what} must be owned by you")
    if info.st_mode & OTHERS_WRITE:
        raise error(f"{what} must not be group- or world-writable")
    acl = access.has_acl(fd)
    if acl is None:
        raise error(f"{what} access control list could not be checked")
    if acl:
        raise error(f"{what} must not have an access control list")
    return info


def _read_all(fd: int, max_bytes: int) -> bytes | None:
    """At most max_bytes + 1 bytes, so a file that grew past the limit is still caught."""
    data = bytearray()
    try:
        while len(data) <= max_bytes:
            piece = os.read(fd, max_bytes + 1 - len(data))
            if not piece:
                break
            data += piece
    except OSError:
        return None
    return bytes(data)

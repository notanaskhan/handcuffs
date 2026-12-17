"""Read the routing file once, safely (F088 rev 2 items 2-4).

The file decides where prompts and keys go, so a file someone else could have written is refused. Its
folder is opened first with `O_DIRECTORY | O_NOFOLLOW` and checked through that descriptor: owned by our
uid, not group- or world-writable, no extended ACL. The file is then opened once by name relative to the
folder descriptor (`dir_fd`), with `O_NOFOLLOW` (a symlink is refused) and `O_NONBLOCK` (a FIFO can't stall
start-up), and checked with `fstat` on that same descriptor: a regular file of at most 64 KiB, owned by our
uid, not group- or world-writable, no extended ACL (`fs_acl`). The bytes are read from the descriptor and
parsed with stdlib `tomllib`; nothing reads the path again. Ancestors above the folder are not checked.

Errors are fixed strings that never echo file content. Each is raised outside any `except` block, so no
`__cause__`/`__context__` carries a library error: in Python 3.14 `TOMLDecodeError.doc` holds the whole
document. Docs checked 2026-12-16: https://docs.python.org/3.14/library/tomllib.html (stdlib, no new
dependency), https://docs.python.org/3.14/library/os.html#os.open and #os.fstat.
"""

import contextlib
import errno
import os
import stat
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from hc.providers.fs_acl import has_extended_acl

__all__ = ["DEFAULT_PATH", "MAX_BYTES", "NO_CONFIG", "FileAccess", "RoutingError", "StatLike", "read_config"]

DEFAULT_PATH = Path.home() / "Library/Application Support/handcuffs/routing.toml"
MAX_BYTES = 64 * 1024
NO_CONFIG = (
    "no routing config: create ~/Library/Application Support/handcuffs/routing.toml with a [planner] job"
)
SYMLINK = "routing config must not be a symlink"
UNREADABLE = "routing config could not be read"
NOT_REGULAR = "routing config must be a regular file"
TOO_LARGE = "routing config is larger than 64 KiB"
FILE = "routing config"
FOLDER = "routing config folder"
FOLDER_SYMLINK = "routing config folder must not be a symlink"
NOT_UTF8 = "routing config is not UTF-8"
NOT_TOML = "routing config is not valid TOML"
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_OTHERS_WRITE = stat.S_IWGRP | stat.S_IWOTH


class RoutingError(Exception):
    """The routing config is missing or invalid. Raised only at load; the message never holds a value."""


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


def read_config(path: Path, access: FileAccess) -> dict[str, Any]:
    """The parsed TOML of `path`, after every folder and file check passes."""
    folder = _open(path.parent, _DIR_FLAGS, None, FOLDER_SYMLINK)
    try:
        _check(folder, access.dir_fstat, access, FOLDER)
        fd = _open(path.name, _FLAGS, folder, SYMLINK)
    finally:
        os.close(folder)
    try:
        raw = _read_checked(fd, access)
    finally:
        os.close(fd)
    return _parse(raw)


def _open(path: Path | str, flags: int, dir_fd: int | None, symlink: str) -> int:
    fd: int | None = None
    code = 0
    try:
        fd = os.open(path, flags, dir_fd=dir_fd)
    except OSError as err:
        code = err.errno or -1
    if fd is None:
        problem = {errno.ENOENT: NO_CONFIG, errno.ELOOP: symlink, errno.ENOTDIR: symlink}.get(
            code, UNREADABLE
        )
        raise RoutingError(problem)
    return fd


def _check(fd: int, fstat: Callable[[int], StatLike], access: FileAccess, what: str) -> StatLike:
    """Owner, mode and ACL checks shared by the folder and the file."""
    info = fstat(fd)
    if what == FILE and not stat.S_ISREG(info.st_mode):
        raise RoutingError(NOT_REGULAR)
    if info.st_uid != access.uid():
        raise RoutingError(f"{what} must be owned by you")
    if info.st_mode & _OTHERS_WRITE:
        raise RoutingError(f"{what} must not be group- or world-writable")
    acl = access.has_acl(fd)
    if acl is None:
        raise RoutingError(f"{what} access control list could not be checked")
    if acl:
        raise RoutingError(f"{what} must not have an access control list")
    return info


def _read_checked(fd: int, access: FileAccess) -> bytes:
    info = _check(fd, access.fstat, access, FILE)
    if info.st_size > MAX_BYTES:
        raise RoutingError(TOO_LARGE)
    raw = _read_all(fd)
    if raw is None:
        raise RoutingError(UNREADABLE)
    if len(raw) > MAX_BYTES:  # grew after fstat
        raise RoutingError(TOO_LARGE)
    return raw


def _read_all(fd: int) -> bytes | None:
    """At most MAX_BYTES + 1 bytes, so a file that grew past the limit is still caught."""
    data = bytearray()
    try:
        while len(data) <= MAX_BYTES:
            piece = os.read(fd, MAX_BYTES + 1 - len(data))
            if not piece:
                break
            data += piece
    except OSError:
        return None
    return bytes(data)


def _parse(raw: bytes) -> dict[str, Any]:
    text: str | None = None
    with contextlib.suppress(UnicodeDecodeError):
        text = raw.decode("utf-8")
    if text is None:
        raise RoutingError(NOT_UTF8)
    data: dict[str, Any] | None = None
    with contextlib.suppress(tomllib.TOMLDecodeError, RecursionError):
        data = tomllib.loads(text)
    if data is None:
        raise RoutingError(NOT_TOML)
    return data

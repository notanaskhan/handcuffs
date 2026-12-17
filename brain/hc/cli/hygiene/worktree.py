"""The working tree as it is on disk, for `make hygiene` (F174, contract §1.1): tracked files plus
untracked, not-ignored ones. Symlinks are never followed, not even as a parent directory (a symlink's
target string is scanned); anything that isn't a regular file is skipped and counted; reads are capped at
MAX_BLOB + 1 bytes."""

import errno
import os
import stat
from dataclasses import dataclass

from hc.cli.hygiene.gitproc import MAX_BLOB, Git
from hc.cli.hygiene.report import Collector

_OPEN_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


@dataclass
class TreeStats:
    files: int = 0
    not_regular: int = 0
    missing: int = 0


def list_files(git: Git) -> list[str]:
    out = git.run(["ls-files", "-z", "-co", "--exclude-standard"])[1]
    return list(dict.fromkeys(os.fsdecode(p) for p in out.split(b"\0") if p))


def _open_parent(top: str, path: str) -> tuple[int, str] | int:
    """An fd for the file's directory, reached one real directory at a time (`O_NOFOLLOW`, never through a
    symlinked parent), and the file's own name; else the errno (ENOENT: gone; anything else: a parent is a
    symlink or not a directory)."""
    *dirs, name = path.split("/")
    try:
        fd = os.open(top, _DIR_FLAGS)
    except OSError as err:
        return err.errno or errno.EIO
    for part in dirs:
        try:
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
        except OSError as err:
            os.close(fd)
            return err.errno or errno.EIO
        os.close(fd)
        fd = child
    return fd, name


def _read(name: str, dir_fd: int) -> bytes | None:
    """The file's bytes (at most MAX_BLOB + 1), or None if it isn't a regular file once opened."""
    try:
        fd = os.open(name, _OPEN_FLAGS, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        parts, left = [], MAX_BLOB + 1
        while left:
            chunk = os.read(fd, min(left, 1 << 20))
            if not chunk:
                break
            parts.append(chunk)
            left -= len(chunk)
        return b"".join(parts)
    finally:
        os.close(fd)


def _one(top: str, path: str, coll: Collector, order: int, stats: TreeStats) -> None:
    parent = _open_parent(top, path)
    if isinstance(parent, int):
        if parent == errno.ENOENT:
            stats.missing += 1
        else:
            stats.not_regular += 1  # a parent is a symlink or a file: never followed
        return
    dir_fd, name = parent
    try:
        try:
            mode = os.lstat(name, dir_fd=dir_fd).st_mode
        except OSError:
            stats.missing += 1
            return
        if stat.S_ISLNK(mode):
            try:
                target = os.readlink(name, dir_fd=dir_fd)
            except OSError:
                stats.missing += 1
                return
            stats.files += 1
            coll.text("worktree", path, target, order)
            return
        data = _read(name, dir_fd) if stat.S_ISREG(mode) else None
    finally:
        os.close(dir_fd)
    if data is None:
        stats.not_regular += 1
        return
    stats.files += 1
    if len(data) > MAX_BLOB:
        coll.large("worktree", path, order)
    else:
        coll.blob("worktree", path, data, order)


def scan_worktree(top: str, paths: list[str], coll: Collector, order: int) -> TreeStats:
    stats = TreeStats()
    for path in paths:
        coll.path("worktree", path, order)
        _one(top, path, coll, order, stats)
    return stats

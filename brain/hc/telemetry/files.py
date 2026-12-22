"""Hardened local log files: a 0700 directory we own, regular 0600 files opened without following links.

Everything goes through a directory file descriptor, so swapping the directory for a symlink after the
check can't redirect writes. Opens never block (a FIFO at the log path fails instead of hanging).
"""

import contextlib
import datetime
import errno
import os
import re
import stat
from pathlib import Path

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
_DATED = re.compile(r"timing-(\d{8})\.jsonl")


def open_dir(path: Path, tighten_names: frozenset[str]) -> int:
    """Open (creating if needed) a log directory we own; return its fd.

    A directory we just created, or one named in `tighten_names` (e.g. "handcuffs"), is tightened to 0700.
    Any other existing directory must already be 0700: we never chmod a folder we didn't make for logs.
    """
    created = False
    try:
        path.mkdir(mode=0o700, parents=True)
        created = True
    except FileExistsError:
        pass
    fd = os.open(path, DIR_FLAGS)
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            raise OSError(errno.EPERM, "log directory is not a directory we own", str(path))
        if created or path.name in tighten_names:
            os.fchmod(fd, 0o700)
        elif stat.S_IMODE(st.st_mode) & 0o077:
            raise OSError(
                errno.EPERM, "log directory is readable by others; refusing to change it", str(path)
            )
        return fd
    except BaseException:
        os.close(fd)
        raise


def open_file(dir_fd: int, name: str) -> tuple[int, int]:
    """Open `name` for appending inside dir_fd; return (fd, current size). Refuses non-regular files,
    hard-linked files and files owned by someone else."""
    fd = os.open(name, FILE_FLAGS, 0o600, dir_fd=dir_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid():
            raise OSError(errno.EPERM, "log path is not a private regular file", name)
        os.fchmod(fd, 0o600)
        os.set_blocking(fd, True)  # regular file: writes are complete; only the open had to be non-blocking
        return fd, st.st_size
    except BaseException:
        os.close(fd)
        raise


def prune(dir_fd: int, today: datetime.date, keep_days: int, pattern: re.Pattern[str] = _DATED) -> list[str]:
    """Delete <prefix>-YYYYMMDD.jsonl files (timing by default; `pattern` captures the date) older than
    keep_days (regular files only). Returns their names."""
    removed: list[str] = []
    for name in os.listdir(dir_fd):
        m = pattern.fullmatch(name)
        if not m:
            continue
        try:
            day = datetime.datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            continue
        if (today - day).days <= keep_days:
            continue
        with contextlib.suppress(OSError):
            if stat.S_ISREG(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode):
                os.unlink(name, dir_fd=dir_fd)
                removed.append(name)
    return removed


def close_quietly(fd: int | None) -> None:
    if fd is not None:
        with contextlib.suppress(OSError):
            os.close(fd)

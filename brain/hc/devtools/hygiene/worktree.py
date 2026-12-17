"""The working tree as it is on disk, for `make hygiene` (F174, contract §1.1): tracked files plus
untracked, not-ignored ones. Symlinks are never followed (their target string is scanned); anything that
isn't a regular file is skipped and counted; reads are capped at MAX_BLOB + 1 bytes."""

import os
import stat
from dataclasses import dataclass

from hc.devtools.hygiene.gitproc import MAX_BLOB, Git
from hc.devtools.hygiene.report import Collector

_OPEN_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


@dataclass
class TreeStats:
    files: int = 0
    not_regular: int = 0
    missing: int = 0


def list_files(git: Git) -> list[str]:
    out = git.run(["ls-files", "-z", "-co", "--exclude-standard"])[1]
    return list(dict.fromkeys(os.fsdecode(p) for p in out.split(b"\0") if p))


def _read(full: str) -> bytes | None:
    """The file's bytes (at most MAX_BLOB + 1), or None if it isn't a regular file once opened."""
    try:
        fd = os.open(full, _OPEN_FLAGS)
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


def scan_worktree(top: str, paths: list[str], coll: Collector, order: int) -> TreeStats:
    stats = TreeStats()
    for path in paths:
        full = os.path.join(top, path)
        coll.path("worktree", path, order)
        try:
            mode = os.lstat(full).st_mode
        except OSError:
            stats.missing += 1
            continue
        if stat.S_ISLNK(mode):
            try:
                target = os.readlink(full)
            except OSError:
                stats.missing += 1
                continue
            stats.files += 1
            coll.text("worktree", path, target, order)
            continue
        data = _read(full) if stat.S_ISREG(mode) else None
        if data is None:
            stats.not_regular += 1
            continue
        stats.files += 1
        if len(data) > MAX_BLOB:
            coll.large("worktree", path, order)
        else:
            coll.blob("worktree", path, data, order)
    return stats

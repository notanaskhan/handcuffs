"""Run directory and socket path (plan.md section 3): a 0700 directory we own, a 0600 socket, no symlinks.

One brain per run directory (batch A fix): the server holds an exclusive `flock` on the directory itself
(`lock_run_dir`) from before its stale-socket check until after its socket and the directory are removed, so
two brains started at the same moment can't both pass the check and then race to bind. The loser gets
RunDirError at once (exit 7 in the CLI). The lock goes with the descriptor: a crashed brain never leaves it
held. Docs checked 2026-12-17: flock(2) on macOS locks the open file description, any file type, and
`fcntl.flock` (Python 3.14) raises BlockingIOError for LOCK_NB on a held lock.
https://docs.python.org/3.14/library/fcntl.html#fcntl.flock
"""

import contextlib
import errno
import fcntl
import os
import socket
import stat
from pathlib import Path

SOCKET_NAME = "brain.sock"
SUN_PATH_MAX = 104  # macOS sockaddr_un.sun_path, including the terminating NUL


class RunDirError(Exception):
    """The run directory or socket path is unsafe or in use. Nothing was removed."""


def prepare_run_dir(path: Path) -> Path:
    """Create (0700) or tighten the run directory. Checks use fstat on an O_NOFOLLOW descriptor, so a
    symlink swapped in between check and use is refused rather than followed."""
    path = Path(path)
    os.makedirs(path.parent, mode=0o700, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.mkdir(path, 0o700)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise RunDirError("run directory must be a real directory, not a symlink or file") from None
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid():
            raise RunDirError("run directory is not owned by this user")
        if stat.S_IMODE(info.st_mode) != 0o700:
            os.fchmod(fd, 0o700)
            if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
                raise RunDirError("run directory mode could not be set to 0700")
    finally:
        os.close(fd)
    return path


LOCK_TRIES = 3
BRAIN_RUNNING = "another brain is already running on this socket"


def lock_run_dir(path: Path) -> int:
    """Prepare the run directory and take its lock; returns the locked descriptor (keep it open). Another
    holder is RunDirError at once. A directory removed and recreated between our open and our lock (the
    previous brain's close) is retried, so the lock is always on the directory now at `path`."""
    for _ in range(LOCK_TRIES):
        prepare_run_dir(path)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            continue  # removed again since prepare: try once more
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            raise RunDirError(BRAIN_RUNNING) from None
        except OSError:
            os.close(fd)
            raise RunDirError("could not lock the run directory") from None
        held = os.fstat(fd)
        try:
            now = os.lstat(path)
        except OSError:
            now = None
        if now is not None and (now.st_dev, now.st_ino) == (held.st_dev, held.st_ino):
            return fd
        os.close(fd)  # we locked a directory that is gone: drop it and lock the one there now
    raise RunDirError("the run directory kept changing; not starting")


def unlock_run_dir(fd: int) -> None:
    """Release the lock (closing the descriptor releases it). Never raises."""
    with contextlib.suppress(OSError):
        os.close(fd)


def bind_socket(path: Path) -> socket.socket:
    """Bind a new listening-ready socket at `path` without ever removing what is there (asyncio's
    `start_unix_server(path=...)` unlinks any socket at the path first, which could be a live brain's).
    Something already there, or the directory gone, is RunDirError."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.bind(os.fspath(path))
    except OSError as err:
        sock.close()
        if err.errno in (errno.EADDRINUSE, errno.EEXIST):
            raise RunDirError(BRAIN_RUNNING) from None
        raise RunDirError("could not bind the socket in the run directory") from None
    return sock


def socket_path(run_dir: Path) -> Path:
    path = Path(run_dir) / SOCKET_NAME
    if len(os.fsencode(path)) >= SUN_PATH_MAX:
        raise RunDirError(f"socket path is too long for AF_UNIX (limit {SUN_PATH_MAX - 1} bytes)")
    return path


def clear_stale(path: Path) -> None:
    """Remove a leftover socket of ours. Anything else there, or a socket that answers, is left alone."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise RunDirError("something other than our socket is at the socket path; not removing it")
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.2)
        probe.connect(os.fspath(path))
    except ConnectionRefusedError:
        pass  # refused: nobody is listening, so it is stale
    except OSError:
        raise RunDirError(
            "could not tell whether a brain is listening on the socket; not removing it"
        ) from None
    else:
        raise RunDirError(BRAIN_RUNNING)
    finally:
        probe.close()
    os.unlink(path)

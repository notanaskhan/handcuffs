"""Run directory and socket path (plan.md section 3): a 0700 directory we own, a 0600 socket, no symlinks."""

import contextlib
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
        raise RunDirError("another brain is already running on this socket")
    finally:
        probe.close()
    os.unlink(path)
